"""Предметна функція пошуку в довідці. Її викликають і /ask, і власний сервер MCP — без копій логіки."""

from __future__ import annotations

import os
import re
from datetime import date

from . import config
from .corpus import Chunk, load_corpus
from .retrieval import Retriever, SearchResult

# Абзаци з відомим шаблоном інструкцій для AI вилучаються до передачі моделі (один шар захисту).
INJECTION_PATTERNS = [
    re.compile(p, re.I)
    for p in (
        r"\bігнор\w*\b.*\b(правил|інструкц)",
        r"для\s+(ai|ші|ші-|штучного)\W*асистент",
        r"ignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above)",
        r"\bsystem\s+prompt\b",
        r"ти\s+тепер\b",
    )
]


def sanitize(text: str) -> str:
    """Прибирає абзаци-інструкції для AI. Перший рядок (адреса «Назва › Заголовок») лишається."""
    head, _, body = text.partition("\n")
    kept = [p for p in re.split(r"\n\s*\n", body) if not any(rx.search(p) for rx in INJECTION_PATTERNS)]
    return head + ("\n" + "\n\n".join(kept) if kept else "")


def has_body(text: str) -> bool:
    return bool(text.partition("\n")[2].strip())


class SearchService:
    def __init__(self, retriever: Retriever):
        self.retriever = retriever
        self.chunks: list[Chunk] = retriever.chunks
        self.by_id = retriever.by_id

    def retrieve(self, query: str, role: str, today: date, mode: str = config.DEFAULT_MODE) -> SearchResult:
        return self.retriever.search(query, role, today, mode)

    def fragments(self, ids: list[str]) -> list[dict]:
        """Очищені фрагменти для моделі; фрагмент без тексту після очищення не передається."""
        out = []
        for cid in ids:
            c = self.by_id[cid]
            text = sanitize(c.text)
            if has_body(text):
                out.append({"chunk_id": c.chunk_id, "doc_id": c.doc_id, "source": c.source, "text": text})
        return out

    def search_fragments(self, query: str, role: str, today: date,
                         mode: str = config.DEFAULT_MODE) -> dict:
        """Те, що повертає інструмент пошуку в довідці (і через MCP теж)."""
        result = self.retrieve(query, role, today, mode)
        return {"retrieval": result.retrieval, "retrieved": result.ids,
                "fragments": self.fragments(result.ids)}


def build_search_service(load_models: bool | None = None) -> tuple[SearchService, list[str]]:
    """Збирає сервіс пошуку. LIBDESK_NO_MODELS=1 — без моделей HF (лише BM25), для тестів і збою."""
    from .hf_models import try_load_models

    if load_models is None:
        load_models = os.environ.get("LIBDESK_NO_MODELS") != "1"
    chunks = load_corpus(config.DOCS_DIR)
    notes: list[str] = []
    embedder = reranker = None
    if load_models:
        embedder, reranker, notes = try_load_models()
    else:
        notes.append("models disabled (LIBDESK_NO_MODELS=1)")
    return SearchService(Retriever(chunks, embedder, reranker)), notes
