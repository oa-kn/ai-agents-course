"""Метрики пошуку на еталонному наборі."""

from __future__ import annotations


def hit_at_k(retrieved: list[str], relevant: set[str], k: int = 3) -> float:
    """1, якщо хоча б один потрібний фрагмент є серед k перших, інакше 0."""
    return float(any(cid in relevant for cid in retrieved[:k]))


def reciprocal_rank(retrieved: list[str], relevant: set[str]) -> float:
    """1 / місце першого потрібного фрагмента; 0, якщо його немає у видачі."""
    for rank, cid in enumerate(retrieved, start=1):
        if cid in relevant:
            return 1 / rank
    return 0.0


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0
