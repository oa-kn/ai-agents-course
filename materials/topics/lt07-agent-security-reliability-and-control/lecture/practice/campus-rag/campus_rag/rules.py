"""Тема 5, розділ 5.2: предметна функція пошуку правил — одна для всіх входів.

Прямий інструмент (tools.py), сервер MCP (mcp_server.py) і практика викликають `RulesSearch.search`.
Фільтри доступу й чинності живуть у CampusIndex теми 4; тут їх не повторюємо.
Роль ніколи не приходить від моделі: її передає адаптер із сесії або з налаштувань запуску.
"""

from __future__ import annotations

import os
from datetime import date

from pydantic import BaseModel

from .config import EVAL_TODAY
from .index import CampusIndex
from .rerank import rerank

ROLES = ("student", "staff")
QUERY_MIN, QUERY_MAX = 3, 300
TOP_K_MAX = 5


class Fragment(BaseModel):
    """Фрагмент документа, який бачить модель: без службових полів індексу."""

    chunk_id: str
    doc_id: str
    section: str
    text: str
    valid_from: str
    source: str = ""            # тема 7: official | forum; порожнє — недовірене (позначку ставить код, security.py)


class RulesSearch:
    """Пошук правил «Кампусу»: гібрид RRF із фільтрами, далі — повторне ранжування, якщо є модель."""

    def __init__(self, index: CampusIndex, reranker=None, today: date = EVAL_TODAY):
        self.index = index
        self.reranker = reranker
        self.today = today                     # фіксована дата еталону: результати не залежать від календаря

    def search(self, query: str, top_k: int = 3, role: str = "student") -> list[Fragment]:
        """Межі аргументів, які мають сенс для пошуку, перевіряє сама функція — для будь-якого входу."""
        query = query.strip()
        if not QUERY_MIN <= len(query) <= QUERY_MAX:
            raise ValueError(f"Запит має містити від {QUERY_MIN} до {QUERY_MAX} символів")
        if not 1 <= top_k <= TOP_K_MAX:
            raise ValueError(f"top_k має бути від 1 до {TOP_K_MAX}")
        if role not in ROLES:
            raise ValueError(f"Невідома роль: {role}")
        candidates = self.index.hybrid_search(query, role, self.today, k=20)
        if self.reranker is None:
            top = candidates[:top_k]
        else:
            top = rerank(self.reranker, query, [cid for cid, _ in candidates],
                         self.index.chunk_by_id, top=top_k)
        return [to_fragment(self.index.chunk_by_id[cid]) for cid, _ in top]

    def document(self, doc_id: str, role: str = "student") -> str:
        """Повний текст чинного документа, якщо роль має до нього доступ (ресурс MCP, розділ 4.4)."""
        from .index import is_allowed

        parts = [c for c in self.index.chunks if c.doc_id == doc_id and is_allowed(c, role, self.today)]
        if not parts:
            raise LookupError(f"Документ {doc_id} не знайдено")      # недоступний = неіснуючий
        return f"# {parts[0].title}\n\n" + "\n\n".join(f"## {c.heading}\n{c.text}" for c in parts)


def to_fragment(chunk) -> Fragment:
    return Fragment(chunk_id=chunk.chunk_id, doc_id=chunk.doc_id, section=chunk.heading,
                    text=chunk.text, valid_from=chunk.valid_from, source=getattr(chunk, "source", ""))


# --- налаштування запуску окремого процесу (сервер MCP) ----------------------------------

def role_from_server_config() -> str:
    """Роль, з якою host запустив сервер (змінна CAMPUS_ROLE у параметрах запуску), а не з запиту."""
    role = os.getenv("CAMPUS_ROLE", "student")
    if role not in ROLES:
        raise SystemExit(f"CAMPUS_ROLE={role!r}: дозволено лише {', '.join(ROLES)}")
    return role


def searcher_from_config() -> RulesSearch:
    """Індекс і моделі для окремого процесу: CAMPUS_EMBEDDER=hash — заглушки, CAMPUS_NO_RERANK=1 — без reranker."""
    from .corpus import load_chunks
    from .embeddings import get_embedder

    stub = os.getenv("CAMPUS_EMBEDDER") == "hash"
    index = CampusIndex(load_chunks("headings"), get_embedder("hash" if stub else "e5"), path=None)
    reranker = None
    if os.getenv("CAMPUS_NO_RERANK") != "1":
        from .rerank import KeywordOverlapReranker, Reranker
        reranker = KeywordOverlapReranker() if stub else Reranker()
    return RulesSearch(index, reranker)
