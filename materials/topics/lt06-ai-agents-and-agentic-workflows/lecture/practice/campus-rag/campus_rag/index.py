"""Розділи 3.4–3.7, 3.11–3.12: BM25, векторний пошук, сховище Qdrant, фільтри, RRF
і життєвий цикл індексу (стабільні ідентифікатори, оновлення, видалення, переіндексація).

Запуск `python -m campus_rag.index` будує індекс у data/qdrant і друкує, що вийшло;
`python -m campus_rag.index --source kn-3-demo` — індекс набору для вебчату в data/source-index.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, FieldCondition, Filter, MatchAny, MatchValue, PayloadSchemaType, PointStruct,
    Range, VectorParams,
)
from rank_bm25 import BM25Okapi

from .config import COLLECTION, QDRANT_PATH, load_env
from .corpus import Chunk
from .text import words

ROLE_ACCESS = {"student": ["public"], "staff": ["public", "staff"]}

# --- стабільні ідентифікатори й відбитки (розділ 3.12) ----------------------------------

NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "campus-rag")
PAYLOAD_INDEXES = {                                   # поля фільтрів → тип payload-індексу
    "access": PayloadSchemaType.KEYWORD,
    "valid_from_ord": PayloadSchemaType.INTEGER,
    "valid_to_ord": PayloadSchemaType.INTEGER,
    "doc_id": PayloadSchemaType.KEYWORD,
}
META_FILE = "campus_meta.json"


def point_id(chunk_id: str) -> str:
    """Той самий chunk_id → той самий UUID у будь-якому запуску й за будь-якого порядку."""
    return str(uuid.uuid5(NAMESPACE, chunk_id))


def content_hash(c: Chunk) -> str:
    """Відбиток тексту й метаданих: зміна доступу чи дати — така сама зміна, як зміна тексту."""
    fields = (c.text, c.title, c.heading, c.version, c.valid_from, c.valid_to, c.access)
    return hashlib.sha256("\x1f".join(fields).encode("utf-8")).hexdigest()


@dataclass
class SyncReport:
    """Що зробила sync_document: які фрагменти записано заново, які видалено, скільки не змінено."""

    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0


def check_index_model(meta_path: Path, embedder) -> None:
    """Зупиняє пошук у колекції, побудованій іншою моделлю векторних представлень."""
    meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    if meta["embedding_model"] != embedder.name:
        raise RuntimeError(
            f"Індекс побудовано моделлю {meta['embedding_model']}, а запит рахує {embedder.name}. "
            "Потрібна переіндексація: python -m campus_rag.index")


def is_allowed(chunk: Chunk, role: str, today: date) -> bool:
    """Те саме правило, що й фільтр Qdrant, але для пошуку без сховища (BM25)."""
    t = today.isoformat()                         # ISO-дати порівнюються як рядки
    return chunk.access in ROLE_ACCESS[role] and chunk.valid_from <= t <= chunk.valid_to


def allowed(role: str, today: date) -> Filter:
    t = today.toordinal()                         # номер дня: зручно порівнювати як число
    return Filter(must=[
        FieldCondition(key="access", match=MatchAny(any=ROLE_ACCESS[role])),
        FieldCondition(key="valid_from_ord", range=Range(lte=t)),
        FieldCondition(key="valid_to_ord", range=Range(gte=t)),
    ])


def build_inverted_index(chunks: list[Chunk]) -> dict[str, set[str]]:
    index = defaultdict(set)
    for c in chunks:
        for w in words(c.text):
            index[w].add(c.chunk_id)
    return index


def rrf(*rankings: list[str], k: int = 60) -> list[tuple[str, float]]:
    scores = defaultdict(float)
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] += 1 / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


class CampusIndex:
    """Обидва індекси «Кампусу» і функції пошуку над ними.

    path=None тримає Qdrant у пам'яті (тести); шлях до папки — локальний режим на диску;
    змінна QDRANT_URL у .env — сервер Qdrant. rebuild=False не перераховує вектори, а відкриває
    вже збудовану колекцію, спершу перевіривши, що її побудовано тією самою моделлю.
    """

    def __init__(self, chunks: list[Chunk], embedder, path: str | Path | None = QDRANT_PATH,
                 collection: str = COLLECTION, rebuild: bool = True):
        self.chunks = list(chunks)
        self.chunk_by_id = {c.chunk_id: c for c in self.chunks}
        self.embedder = embedder
        self.collection = collection
        self.path = Path(path) if path else None
        load_env()
        url = os.getenv("QDRANT_URL")       # напр. http://localhost:6333; див. LECTURE_PRACTICE_GUIDE.md, «Додатково»
        self.server = bool(path and url)
        if self.server:
            self.client = QdrantClient(url=url)          # сервер у Docker або в хмарі
        elif path:
            self.client = QdrantClient(path=str(path))          # локальний режим: папка на диску
        else:
            self.client = QdrantClient(":memory:")              # у пам'яті: тести й зошити
        self.bm25 = BM25Okapi([words(c.text) for c in self.chunks])   # k1=1.5, b=0.75
        if not rebuild and self._can_reuse():
            self.P = self._load_vectors()                       # вектори з колекції, без моделі
        else:
            self.P = np.asarray(embedder.embed_passages([c.text for c in self.chunks]))
            self._build_collection()
        if self.path:
            self.path.mkdir(parents=True, exist_ok=True)
            self._write_meta()

    # --- індексування -------------------------------------------------------------

    def _point(self, c: Chunk, vector) -> PointStruct:
        return PointStruct(id=point_id(c.chunk_id), vector=np.asarray(vector).tolist(), payload={
            **vars(c),
            "valid_from_ord": date.fromisoformat(c.valid_from).toordinal(),
            "valid_to_ord": date.fromisoformat(c.valid_to).toordinal(),
            "content_hash": content_hash(c),
            "embedding_model": self.embedder.name,
        })

    def _build_collection(self) -> None:
        """Повна перебудова: для першого запуску й переіндексації (розділ 3.12, проблема 4)."""
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection,
            vectors_config=VectorParams(size=self.P.shape[1], distance=Distance.COSINE),
        )
        if self.server:          # локальний режим payload-індекси ігнорує, сервер ними прискорює фільтри
            for name, schema in PAYLOAD_INDEXES.items():
                self.client.create_payload_index(self.collection, name, schema)
        self.client.upsert(self.collection,
                           points=[self._point(c, self.P[i]) for i, c in enumerate(self.chunks)])

    def _can_reuse(self) -> bool:
        if not self.client.collection_exists(self.collection):
            return False
        if self.path and (self.path / META_FILE).exists():
            check_index_model(self.path / META_FILE, self.embedder)
        return True

    def _load_vectors(self) -> np.ndarray:
        points = self.client.retrieve(self.collection, [point_id(c.chunk_id) for c in self.chunks],
                                      with_vectors=True, with_payload=False)
        by_id = {str(p.id): p.vector for p in points}
        missing = [c.chunk_id for c in self.chunks if point_id(c.chunk_id) not in by_id]
        if missing:
            raise RuntimeError(f"У колекції бракує {len(missing)} фрагментів (напр. {missing[0]}). "
                               "Потрібна переіндексація: python -m campus_rag.index")
        return np.asarray([by_id[point_id(c.chunk_id)] for c in self.chunks])

    def _write_meta(self) -> None:
        """Назва моделі зберігається поруч з індексом: зміна моделі вимагає переіндексації."""
        meta = {"embedding_model": self.embedder.name, "dim": int(self.P.shape[1]),
                "chunks": len(self.chunks)}
        (self.path / META_FILE).write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                           encoding="utf-8")

    # --- життєвий цикл: оновлення й видалення документа (розділ 3.12) ----------------

    def _stored_hashes(self, doc_id: str) -> dict[str, str]:
        """{chunk_id: content_hash} усіх точок документа, що зараз лежать у Qdrant."""
        doc_filter = Filter(must=[FieldCondition(key="doc_id", match=MatchValue(value=doc_id))])
        stored, offset = {}, None
        while True:
            points, offset = self.client.scroll(
                self.collection, scroll_filter=doc_filter, limit=256, offset=offset,
                with_payload=["chunk_id", "content_hash"], with_vectors=False,
            )
            stored.update({p.payload["chunk_id"]: p.payload.get("content_hash") for p in points})
            if offset is None:
                return stored

    def sync_document(self, doc_id: str, new_chunks: list[Chunk]) -> SyncReport:
        """Приводить обидва індекси до нового поділу документа doc_id.

        Видаляє зниклі фрагменти, перераховує вектори лише для нових і змінених (текст або
        метадані), решту не чіпає. Порожній new_chunks видаляє документ повністю.
        """
        old = self._stored_hashes(doc_id)
        new = {c.chunk_id: c for c in new_chunks}
        removed = sorted(old.keys() - new.keys())
        changed = [c for cid, c in new.items() if old.get(cid) != content_hash(c)]
        if removed:
            self.client.delete(self.collection, points_selector=[point_id(cid) for cid in removed])
        vectors = {}
        if changed:
            fresh = self.embedder.embed_passages([c.text for c in changed])   # лише змінені
            self.client.upsert(self.collection,
                               points=[self._point(c, v) for c, v in zip(changed, fresh)])
            vectors = {c.chunk_id: v for c, v in zip(changed, fresh)}
        self._replace_document(doc_id, new_chunks, vectors)
        return SyncReport(changed=[c.chunk_id for c in changed], removed=removed,
                          unchanged=len(new) - len(changed))

    def delete_document(self, doc_id: str) -> SyncReport:
        return self.sync_document(doc_id, [])

    def _replace_document(self, doc_id: str, new_chunks: list[Chunk], vectors: dict) -> None:
        """Список фрагментів, матриця P і BM25 оновлюються разом із Qdrant — інакше
        ключовий пошук повертатиме те, чого у векторному вже немає (розділ 3.12, проблема 3)."""
        old_vectors = {c.chunk_id: self.P[i] for i, c in enumerate(self.chunks)}
        positions = [i for i, c in enumerate(self.chunks) if c.doc_id == doc_id]
        insert_at = positions[0] if positions else len(self.chunks)
        kept = [c for c in self.chunks if c.doc_id != doc_id]
        insert_at = min(insert_at, len(kept))
        self.chunks = kept[:insert_at] + list(new_chunks) + kept[insert_at:]
        self.chunk_by_id = {c.chunk_id: c for c in self.chunks}
        lost = [c for c in new_chunks if c.chunk_id not in vectors and c.chunk_id not in old_vectors]
        if lost:                                    # незмінений у Qdrant, але відсутній у списку
            vectors = {**vectors, **dict(zip([c.chunk_id for c in lost],
                                             self.embedder.embed_passages([c.text for c in lost])))}
        rows = [vectors[c.chunk_id] if c.chunk_id in vectors else old_vectors[c.chunk_id]
                for c in self.chunks]
        self.P = np.asarray(rows) if rows else np.zeros((0, self.P.shape[1]))
        self.bm25 = BM25Okapi([words(c.text) for c in self.chunks])
        if self.path:
            self._write_meta()

    def count(self) -> int:
        """Кількість точок у колекції Qdrant (для перевірки «немає дублікатів»)."""
        return self.client.count(self.collection, exact=True).count

    def close(self) -> None:
        """Звільняє папку data/qdrant для іншого процесу (локальний режим дозволяє лише один)."""
        self.client.close()

    # --- v0: точний перебір NumPy, без фільтрів ---------------------------------------

    def numpy_search(self, query: str, k: int = 20) -> list[tuple[str, float]]:
        scores = self.P @ self.embedder.embed_query(query)       # N скалярних добутків
        best = np.argsort(scores)[::-1][:k]
        return [(self.chunks[i].chunk_id, float(scores[i])) for i in best]

    # --- v1: BM25, без фільтрів ---------------------------------------------------------

    def bm25_search(self, query: str, k: int = 20) -> list[tuple[str, float]]:
        scores = self.bm25.get_scores(words(query))
        best = np.argsort(scores)[::-1][:k]
        return [(self.chunks[i].chunk_id, float(scores[i])) for i in best]

    def bm25_search_filtered(self, query: str, role: str, today: date,
                             k: int = 20) -> list[tuple[str, float]]:
        """BM25 з фільтром до вибору top-k: недозволені фрагменти не беруть участі взагалі."""
        scores = self.bm25.get_scores(words(query))
        ok = np.array([is_allowed(c, role, today) for c in self.chunks])
        scores = np.where(ok, scores, -np.inf)                  # «обнуляємо» недозволені
        best = [i for i in np.argsort(scores)[::-1] if ok[i]][:k]
        return [(self.chunks[i].chunk_id, float(scores[i])) for i in best]

    # --- v2: Qdrant з фільтрами доступу й чинності ----------------------------------------

    def vector_search(self, query: str, role: str, today: date,
                      k: int = 20) -> list[tuple[str, float]]:
        hits = self.client.query_points(
            self.collection, query=np.asarray(self.embedder.embed_query(query)).tolist(),
            query_filter=allowed(role, today), limit=k,
        ).points
        return [(h.payload["chunk_id"], h.score) for h in hits]

    # --- v3: гібрид RRF ---------------------------------------------------------------------

    def hybrid_search(self, query: str, role: str, today: date,
                      k: int = 20) -> list[tuple[str, float]]:
        bm = [cid for cid, _ in self.bm25_search_filtered(query, role, today, k)]
        vec = [cid for cid, _ in self.vector_search(query, role, today, k)]
        return rrf(bm, vec)[:k]


def main() -> None:
    import argparse

    from .config import load_env
    from .corpus import load_chunks
    from .embeddings import get_embedder

    parser = argparse.ArgumentParser(description="Побудова локального індексу «Кампусу».")
    parser.add_argument("--university", type=Path, metavar="ROOT",
                        help="Папка для нового індексу загальноуніверситетських матеріалів.")
    parser.add_argument("--source", choices=("kn-3-demo", "mup-2", "university"),
                        help="Набір для вебчату: індекс у data/source-index/<набір> або в CAMPUS_SOURCE_INDEX_ROOT.")
    args = parser.parse_args()
    load_env()
    if args.source:
        from .source_chat import index_root, source_documents

        if os.getenv("QDRANT_URL"):
            parser.error("Індекс набору будується лише локально: приберіть QDRANT_URL з .env.")
        target = index_root() / args.source
        chunks = load_chunks("headings", docs_dir=source_documents(args.source))
        if not chunks:
            parser.error(f"Немає текстів набору в {source_documents(args.source)}.")
        index = CampusIndex(chunks, get_embedder("e5"), path=target)
        index.close()
        print(f"Індекс набору «{args.source}» у {target}: {len(chunks)} фрагментів.")
        return
    if args.university:
        from .source_chat import source_documents

        target = args.university / "university"
        if target.exists() or os.getenv("QDRANT_URL"):
            parser.error("Потрібна нова локальна папка без налаштування QDRANT_URL.")
        chunks = load_chunks("headings", docs_dir=source_documents("university"))
        index = CampusIndex(chunks, get_embedder("e5"), path=target)
        index.close()
        print(f"Індекс у {target}: {len(chunks)} фрагментів.")
        return
    chunks = load_chunks("headings")
    print(f"Фрагментів: {len(chunks)}. Рахую вектори моделлю…")
    index = CampusIndex(chunks, get_embedder("e5"))
    print(f"Індекс у {QDRANT_PATH}: {len(chunks)} фрагментів, вектор {index.P.shape[1]} вимірів.")
    for cid, score in index.vector_search("Коли подати остаточний примірник роботи на кафедру?", "student", date.today(), k=3):
        print(f"  {score:.3f}  {cid}")
    index.close()


if __name__ == "__main__":
    main()
