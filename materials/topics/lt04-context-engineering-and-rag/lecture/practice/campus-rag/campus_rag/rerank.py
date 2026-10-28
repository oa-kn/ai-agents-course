"""Розділ 3.8: повторне ранжування моделлю спільного кодування (cross-encoder)."""

from __future__ import annotations

import numpy as np

from .config import RERANKER_MODEL


class Reranker:
    """Багатомовна модель, яка читає запит і фрагмент разом і повертає оцінку від 0 до 1.

    Сигмоїду задаємо явно: bge-reranker-v2-m3 і так повертає 0…1, а легша
    mmarco-mMiniLMv2 без неї повертає сирі логіти (від −8 до +11), і поріг відмови
    перестав би мати сенс. Порядок кандидатів сигмоїда не змінює.
    """

    def __init__(self, model_name: str = RERANKER_MODEL):
        import torch
        from sentence_transformers import CrossEncoder      # важкий імпорт — лише тут

        self.model = CrossEncoder(model_name, activation_fn=torch.nn.Sigmoid())
        self.name = model_name

    def scores(self, query: str, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.predict([(query, t) for t in texts]))


class KeywordOverlapReranker:
    """Заглушка для тестів: оцінка — частка слів запиту, що є у фрагменті."""

    name = "test-keyword-overlap"

    def scores(self, query: str, texts: list[str]) -> np.ndarray:
        from .text import words

        q = set(words(query))
        return np.array([len(q & set(words(t))) / max(len(q), 1) for t in texts])


def rerank(reranker, query: str, candidate_ids: list[str], chunk_by_id: dict,
           top: int = 3) -> list[tuple[str, float]]:
    if not candidate_ids:
        return []
    scores = reranker.scores(query, [chunk_by_id[cid].text for cid in candidate_ids])
    order = np.argsort(scores)[::-1][:top]
    return [(candidate_ids[i], float(scores[i])) for i in order]
