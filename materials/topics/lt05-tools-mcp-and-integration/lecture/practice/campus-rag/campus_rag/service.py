"""Розділ 6: усі кроки лекції в одному об'єкті — пошук, відповідь із перевіркою, пам'ять."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .index import CampusIndex
from .memory import SQLiteMemory, build_history, rewrite_query, update_summary
from .rag import NO_ANSWER_THRESHOLD, Chat, RAGResult, default_chat, grounded_answer, naive_rag
from .rerank import rerank


@dataclass
class Turn:
    """Один крок розмови v9: що пішло в пошук і що повернула система."""

    question: str
    query: str
    result: RAGResult


class CampusRAG:
    """Довідка «Кампусу».

    reranker=None вмикає полегшений режим без повторного ранжування (пошук v3):
    тоді поріг відмови не застосовується, бо оцінки RRF не мають сенсу «впевненості».
    """

    def __init__(self, index: CampusIndex, reranker=None, chat: Chat | None = None,
                 memory: SQLiteMemory | None = None, threshold: float = NO_ANSWER_THRESHOLD,
                 window: int = 6):
        self.index = index
        self.reranker = reranker
        self.chat = chat or default_chat
        self.memory = memory
        self.threshold = threshold if reranker is not None else None
        self.window = window

    def retrieve(self, query: str, role: str, today: date, top: int = 3) -> list[tuple[str, float]]:
        candidates = self.index.hybrid_search(query, role, today, k=20)
        if self.reranker is None:
            return candidates[:top]
        return rerank(self.reranker, query, [cid for cid, _ in candidates],
                      self.index.chunk_by_id, top=top)

    def answer(self, question: str, role: str, today: date, version: str = "v7",
               history: list[dict] = ()) -> RAGResult | str:
        """v5 повертає вільний текст; v6 і v7 — перевірену структуровану відповідь."""
        top = self.retrieve(question, role, today)
        if version == "v5":
            return naive_rag(question, [cid for cid, _ in top], self.index.chunk_by_id, self.chat)
        threshold = self.threshold if version == "v7" else None
        return grounded_answer(question, top, self.index.chunk_by_id, self.chat,
                               history=history, threshold=threshold)

    def ask(self, session_id: str, question: str, role: str, today: date) -> Turn:
        """v9: розмова з пам'яттю. Без memory поводиться як v8 (кожне повідомлення окремо)."""
        if self.memory is None:
            return Turn(question, question, self.answer(question, role, today))
        self.memory.add(session_id, "user", question)
        query = rewrite_query(self.memory, session_id, question, self.chat, self.window)
        top = self.retrieve(query, role, today)
        history = build_history(self.memory, session_id, self.window)[:-1]  # без поточного питання
        result = grounded_answer(question, top, self.index.chunk_by_id, self.chat,
                                 history=history, threshold=self.threshold)
        self.memory.add(session_id, "assistant", result.answer.answer)
        update_summary(self.memory, session_id, self.chat, self.window)
        return Turn(question, query, result)
