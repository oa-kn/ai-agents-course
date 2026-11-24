"""Розділи 3.9 і 4.7: метрики пошуку на еталонному наборі."""

from __future__ import annotations


def hit_at_k(retrieved: list[str], relevant: set[str], k: int = 3) -> float:
    """1, якщо хоча б один потрібний фрагмент є серед k перших, інакше 0."""
    return float(any(cid in relevant for cid in retrieved[:k]))


def reciprocal_rank(retrieved: list[str], relevant: set[str], k: int | None = None) -> float:
    """1 / місце першого потрібного фрагмента; 0, якщо його немає серед k перших."""
    for rank, cid in enumerate(retrieved[:k], start=1):
        if cid in relevant:
            return 1 / rank
    return 0.0


def precision_at_k(retrieved: list[str], relevant: set[str], k: int = 3) -> float:
    top = retrieved[:k]
    return sum(cid in relevant for cid in top) / len(top) if top else 0.0


def recall_at_k(retrieved: list[str], relevant: set[str], k: int = 3) -> float:
    return sum(cid in relevant for cid in retrieved[:k]) / len(relevant) if relevant else 0.0


def average_precision(retrieved: list[str], relevant: set[str], k: int | None = None) -> float:
    """Середнє точностей на позиціях, де трапився релевантний фрагмент (основа MAP)."""
    hits, total = 0, 0.0
    for rank, cid in enumerate(retrieved[:k], start=1):
        if cid in relevant:
            hits += 1
            total += hits / rank
    return total / len(relevant) if relevant else 0.0


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0
