"""Розділи 3.3, 3.9, 3.14: документи НаУОА в корпусі «Кампусу», фрагменти документів і способи поділу."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import DOCS_DIR, EVAL_DIR

FOREVER = "9999-12-31"                       # valid_to для документів, які чинні досі
HEADING = re.compile(r"^## (.+?)\s*\{#([a-z0-9-]+)\}\s*$", re.M)


class Heading(str):
    """Заголовок розділу, що пам'ятає свою стабільну адресу з розмітки `{#submission}`."""

    anchor: str

    def __new__(cls, text: str, anchor: str) -> "Heading":
        obj = super().__new__(cls, text)
        obj.anchor = anchor
        return obj


def slug(heading: str) -> str:
    """Адреса розділу для chunk_id: явна з розмітки або утворена із самого заголовка."""
    anchor = getattr(heading, "anchor", None)
    if anchor:
        return anchor
    return re.sub(r"\W+", "-", heading.lower()).strip("-")


@dataclass
class Document:
    doc_id: str
    title: str
    version: str
    valid_from: str
    valid_to: str | None
    access: str
    body: str
    source: str = ""        # тема 7: official | forum; порожнє — недовірене джерело

    def sections(self) -> list[tuple[Heading, str]]:
        """Розділи під заголовками `##`: пари (заголовок, текст розділу)."""
        parts = HEADING.split(self.body)
        # split повертає: [текст до першого заголовка, заголовок, адреса, текст, заголовок, ...]
        return [
            (Heading(parts[i].strip(), parts[i + 1]), parts[i + 2])
            for i in range(1, len(parts), 3)
        ]

    def plain_text(self) -> str:
        """Увесь текст документа без службової розмітки адрес."""
        return HEADING.sub(lambda m: f"## {m.group(1)}", self.body).strip()


@dataclass
class Chunk:
    chunk_id: str      # "thesis-regulation-v2#submission"
    doc_id: str
    title: str
    heading: str
    text: str
    version: str
    valid_from: str    # ISO-дата
    valid_to: str      # ISO-дата; для чинних — "9999-12-31"
    access: str        # "public" або "staff"
    parent_id: str = ""  # для поділу «батько — дитина»: chunk_id розділу, з якого взято абзац
    source: str = ""     # тема 7: official | forum з заголовка документа; за ним код ставить позначку недовіреного

    def __post_init__(self) -> None:
        self.heading = str(self.heading)            # звичайний рядок, щоб payload легко серіалізувався


def parse_document(path: Path) -> Document:
    """Читає Markdown із метаданими між рядками `---`."""
    raw = path.read_text(encoding="utf-8")
    _, header, body = raw.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return Document(
        doc_id=meta["doc_id"], title=meta["title"], version=meta["version"],
        valid_from=meta["valid_from"], valid_to=meta.get("valid_to") or None,
        access=meta["access"], body=body, source=meta.get("source", ""),
    )


def load_documents(docs_dir: Path = DOCS_DIR) -> list[Document]:
    return [parse_document(p) for p in sorted(docs_dir.glob("*.md"))]


def split_by_headings(doc: Document) -> list[Chunk]:
    chunks = []
    for heading, body in doc.sections():           # розділи під заголовками ##
        chunks.append(Chunk(
            chunk_id=f"{doc.doc_id}#{slug(heading)}",
            doc_id=doc.doc_id, title=doc.title, heading=heading,
            text=f"{doc.title} › {heading}\n{body.strip()}",
            version=doc.version, valid_from=doc.valid_from,
            valid_to=doc.valid_to or FOREVER, access=doc.access, source=doc.source,
        ))
    return chunks


def _heading_at(text: str, position: int) -> str:
    """Заголовок розділу, у якому починається символ `position` (для збагачення фрагмента)."""
    found = [m.group(1) for m in re.finditer(r"^## (.+)$", text, re.M) if m.start() <= position]
    return found[-1].strip() if found else ""


def split_fixed(doc: Document, size: int = 400, overlap: int = 0,
                enrich: bool = False) -> list[Chunk]:
    """Наївний поділ: кожні `size` символів, без огляду на речення й заголовки.

    enrich=True додає до тексту назву документа й заголовок розділу, у якому починається
    фрагмент, — так само, як поділ за заголовками. Це конфігурація B контрольованого досліду
    з розділу 3.9: межі фіксовані, збагачення однакове з поділом за заголовками.
    """
    text = doc.plain_text()
    step = size - overlap
    chunks = []
    for n, start in enumerate(range(0, len(text), step), start=1):
        piece = text[start:start + size]
        chunks.append(Chunk(
            chunk_id=f"{doc.doc_id}#fixed-{n:02d}",
            doc_id=doc.doc_id, title=doc.title, heading=f"символи {start}–{start + len(piece)}",
            text=(f"{doc.title} › {_heading_at(text, start)}\n{piece}" if enrich
                  else piece),                       # без збагачення: так зазвичай роблять «з коробки»
            version=doc.version, valid_from=doc.valid_from,
            valid_to=doc.valid_to or FOREVER, access=doc.access, source=doc.source,
        ))
        if start + size >= len(text):
            break
    return chunks


def split_paragraphs(doc: Document) -> list[Chunk]:
    """Діти для поділу «батько — дитина» (розділ 3.14): кожен абзац розділу — окремий фрагмент.

    Дитина успадковує метадані документа й пам'ятає батька: chunk_id розділу з split_by_headings.
    """
    chunks = []
    for heading, body in doc.sections():
        parent = f"{doc.doc_id}#{slug(heading)}"
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        for n, para in enumerate(paragraphs, start=1):
            chunks.append(Chunk(
                chunk_id=f"{parent}-p{n}",
                doc_id=doc.doc_id, title=doc.title, heading=heading,
                text=f"{doc.title} › {heading}\n{para}",
                version=doc.version, valid_from=doc.valid_from,
                valid_to=doc.valid_to or FOREVER, access=doc.access, parent_id=parent, source=doc.source,
            ))
    return chunks


def split_fixed_enriched(doc: Document) -> list[Chunk]:
    return split_fixed(doc, enrich=True)


SPLITTERS = {
    "headings": split_by_headings,          # основний поділ (конфігурація C)
    "fixed": split_fixed,                   # конфігурація A: фіксовані межі, без збагачення
    "fixed-enriched": split_fixed_enriched, # конфігурація B: фіксовані межі + назва й заголовок
    "paragraphs": split_paragraphs,         # діти для «батько — дитина»
}


def load_chunks(strategy: str = "headings", docs_dir: Path = DOCS_DIR) -> list[Chunk]:
    """Усі фрагменти корпусу; strategy — ключ SPLITTERS."""
    splitter = SPLITTERS[strategy]
    return [c for doc in load_documents(docs_dir) for c in splitter(doc)]


@dataclass
class Question:
    id: str
    question: str
    role: str
    relevant: list[str]
    expected_status: str
    type: str
    evidence: list[str] = field(default_factory=list)   # дослівні фрази відповіді (для поділу fixed)

    @property
    def text(self) -> str:
        return self.question


def load_questions(path: Path = EVAL_DIR / "questions.jsonl") -> list[Question]:
    with path.open(encoding="utf-8") as f:
        return [Question(**json.loads(line)) for line in f if line.strip()]


def load_dialogues(path: Path = EVAL_DIR / "dialogues.jsonl") -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
