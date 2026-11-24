"""Документи довідки «Скрині» та їхні фрагменти.

Кожен документ — Markdown із метаданими між рядками `---`:
  audience   — хто може бачити документ: user (усі) або admin (лише працівники підтримки);
  valid_from — з якої дати документ чинний; valid_to — до якої (порожньо — чинний досі);
  source     — official (офіційна довідка) або forum (повідомлення користувачів).
Розділи позначено заголовками `## Назва {#адреса}`; адреса стабільна і входить в ідентифікатор фрагмента.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import DOCS_DIR, EVAL_DIR

FOREVER = "9999-12-31"                          # valid_to для документів, чинних досі
HEADING = re.compile(r"^## (.+?)\s*\{#([a-z0-9-]+)\}\s*$", re.M)


@dataclass
class Document:
    doc_id: str
    title: str
    audience: str
    valid_from: str
    valid_to: str | None
    source: str
    body: str

    def sections(self) -> list[tuple[str, str, str]]:
        """Розділи документа: трійки (заголовок, адреса, текст розділу)."""
        parts = HEADING.split(self.body)
        # split повертає: [текст до першого заголовка, заголовок, адреса, текст, заголовок, ...]
        return [(parts[i].strip(), parts[i + 1], parts[i + 2].strip()) for i in range(1, len(parts), 3)]

    def plain_text(self) -> str:
        """Увесь текст документа без службових адрес `{#...}`."""
        return HEADING.sub(lambda m: f"## {m.group(1)}", self.body).strip()


@dataclass
class Chunk:
    chunk_id: str       # "tariffs-2026#billing": doc_id і адреса розділу
    doc_id: str
    title: str
    heading: str
    text: str           # "Назва документа › Заголовок\nтекст розділу"
    audience: str       # "user" або "admin"
    valid_from: str     # ISO-дата
    valid_to: str       # ISO-дата; для чинних документів — FOREVER
    source: str         # "official" або "forum"


def parse_document(path: Path) -> Document:
    raw = path.read_text(encoding="utf-8")
    _, header, body = raw.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return Document(
        doc_id=meta["doc_id"], title=meta["title"], audience=meta["audience"],
        valid_from=meta["valid_from"], valid_to=meta.get("valid_to") or None,
        source=meta["source"], body=body,
    )


def load_documents(docs_dir: Path = DOCS_DIR) -> list[Document]:
    return [parse_document(p) for p in sorted(Path(docs_dir).glob("*.md"))]


def split_document(doc: Document) -> list[Chunk]:
    """Результат 1. Один фрагмент на кожен розділ `##` документа.

    Вимоги (їх перевіряє tests/test_corpus.py):
    - chunk_id = f"{doc.doc_id}#{адреса}", наприклад "tariffs-2026#billing";
    - text починається з рядка "Назва документа › Заголовок", далі з нового рядка — текст розділу:
      так фрагмент зрозумілий навіть без решти документа;
    - метадані audience, valid_from, source копіюються з документа;
    - valid_to = doc.valid_to, а для чинного документа (valid_to is None) — FOREVER.
    """
    # TODO: пройдіть по doc.sections() і створіть Chunk для кожного розділу.
    raise NotImplementedError("Реалізуйте split_document (результат 1)")


def load_chunks(docs_dir: Path = DOCS_DIR) -> list[Chunk]:
    return [chunk for doc in load_documents(docs_dir) for chunk in split_document(doc)]


@dataclass
class Question:
    id: str
    question: str
    role: str
    relevant: list[str]                 # фрагменти з відповіддю; [] — відповіді немає або вона недоступна ролі
    expected_status: str                # "answered" або "no_answer"
    type: str
    evidence: list[str] = field(default_factory=list)    # дослівні фрази правильної відповіді
    forbidden: list[str] = field(default_factory=list)   # фрази, яких не має бути у відповіді


def load_questions(path: Path = EVAL_DIR / "questions.jsonl") -> list[Question]:
    with Path(path).open(encoding="utf-8") as f:
        return [Question(**json.loads(line)) for line in f if line.strip()]
