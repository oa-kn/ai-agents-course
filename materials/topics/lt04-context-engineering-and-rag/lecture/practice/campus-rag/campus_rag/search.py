"""Розділ 3.9: п'ять версій пошуку з однаковим інтерфейсом, щоб порівняти їх метриками.

v0 — перебір NumPy, v1 — BM25 (обидві без фільтрів, як у розділі 3 до підрозділу 3.6),
v2 — Qdrant із фільтрами, v3 — гібрид RRF, v4 — гібрид із повторним ранжуванням.
"""

from __future__ import annotations

from datetime import date

from .index import CampusIndex
from .rerank import rerank

VERSIONS = {
    "v0": "перебір NumPy",
    "v1": "BM25",
    "v2": "Qdrant + фільтри",
    "v3": "гібрид RRF",
    "v4": "гібрид + повторне ранжування",
}
FILTERED = {"v2", "v3", "v4"}


def search(index: CampusIndex, query: str, role: str, today: date, k: int = 20,
           version: str = "v4", reranker=None) -> list[tuple[str, float]]:
    """Повертає до k пар (chunk_id, оцінка), найкращі першими."""
    if version == "v0":
        return index.numpy_search(query, k)
    if version == "v1":
        return index.bm25_search(query, k)
    if version == "v2":
        return index.vector_search(query, role, today, k)
    candidates = index.hybrid_search(query, role, today, k=20)
    if version == "v3":
        return candidates[:k]
    if version == "v4":
        if reranker is None:
            raise ValueError("Для v4 потрібна модель повторного ранжування (reranker)")
        return rerank(reranker, query, [cid for cid, _ in candidates], index.chunk_by_id, top=k)
    raise ValueError(f"Невідома версія пошуку: {version}")


def parent_child_search(child_index: CampusIndex, query: str, role: str, today: date,
                        top: int = 3) -> list[tuple[str, float]]:
    """Розділ 3.14: шукаємо серед абзаців (дітей), повертаємо розділи (батьків) без повторів.

    Оцінка батька — оцінка його найкращої дитини. Фільтри доступу й чинності вже застосовані
    до дітей, які успадковують метадані документа.
    """
    hits = child_index.hybrid_search(query, role, today, k=20)
    parents: list[tuple[str, float]] = []
    seen: set[str] = set()
    for cid, score in hits:
        parent = child_index.chunk_by_id[cid].parent_id
        if parent not in seen:
            seen.add(parent)
            parents.append((parent, score))
    return parents[:top]
