"""Корпус: документи з метаданими → фрагменти, правила доступу й чинності."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

HEADING = re.compile(r"^## (.+?)\s*\{#([a-z0-9-]+)\}\s*$", re.M)
FOREVER = date(9999, 12, 31)

# Хто що бачить. Ширша роль бачить і документи вужчої. Невідома роль — нічого.
ROLE_AUDIENCES: dict[str, frozenset[str]] = {
    "reader": frozenset({"reader"}),
    "librarian": frozenset({"reader", "librarian"}),
}


@dataclass(frozen=True)
class Chunk:
    chunk_id: str      # "loan-rules-2026#fiction-science"
    doc_id: str
    title: str
    heading: str
    text: str          # "Назва › Заголовок\nтекст" — назва й заголовок дають адресу фрагменту
    audience: str
    valid_from: date
    valid_to: date
    source: str        # official | forum


def _parse_meta(block: str) -> dict[str, str]:
    meta = {}
    for line in block.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta


def load_corpus(docs_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(docs_dir.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        _, meta_block, body = raw.split("---", 2)
        meta = _parse_meta(meta_block)
        sections = HEADING.split(body)
        for i in range(1, len(sections), 3):
            heading, anchor, text = sections[i].strip(), sections[i + 1], sections[i + 2].strip()
            chunks.append(Chunk(
                chunk_id=f"{meta['doc_id']}#{anchor}",
                doc_id=meta["doc_id"],
                title=meta["title"],
                heading=heading,
                text=f"{meta['title']} › {heading}\n{text}",
                audience=meta["audience"],
                valid_from=date.fromisoformat(meta["valid_from"]),
                valid_to=date.fromisoformat(meta["valid_to"]) if meta.get("valid_to") else FOREVER,
                source=meta.get("source", "official"),
            ))
    return chunks


def is_allowed(chunk: Chunk, role: str, today: date) -> bool:
    """Доступ і чинність. Перевіряється ДО ранжування в кожному режимі пошуку."""
    audiences = ROLE_AUDIENCES.get(role, frozenset())
    return chunk.audience in audiences and chunk.valid_from <= today <= chunk.valid_to
