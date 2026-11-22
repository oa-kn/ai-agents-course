"""Пошук фрагментів у чотирьох режимах. Фільтр доступу й чинності — ДО ранжування в кожному."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

import numpy as np
from rank_bm25 import BM25Okapi

from . import config
from .corpus import Chunk, is_allowed


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower().replace("'", "").replace("’", "").replace("ʼ", ""))


@dataclass
class SearchResult:
    ids: list[str]                 # top-k ідентифікаторів, по порядку
    retrieval: str                 # фактичний режим, напр. "hybrid (rerank_failed)"
    scores: dict[str, float] = field(default_factory=dict)


class Retriever:
    def __init__(self, chunks: list[Chunk], embedder=None, reranker=None):
        self.chunks = chunks
        self.by_id = {c.chunk_id: c for c in chunks}
        self.bm25 = BM25Okapi([words(c.text) for c in chunks])
        self.embedder = embedder
        self.reranker = reranker
        self.P = embedder.embed_passages([c.text for c in chunks]) if embedder else None

    # --- базові списки кандидатів (уже відфільтровані) -------------------------------------

    def _allowed_mask(self, role: str, today: date) -> np.ndarray:
        return np.array([is_allowed(c, role, today) for c in self.chunks], dtype=bool)

    def keyword(self, query: str, role: str, today: date, k: int) -> list[tuple[str, float]]:
        scores = np.asarray(self.bm25.get_scores(words(query)), dtype=float)
        mask = self._allowed_mask(role, today)
        scores[~mask] = -np.inf                       # недозволене не займає місця в top-k
        order = [i for i in np.argsort(-scores, kind="stable") if mask[i] and scores[i] > 0]
        return [(self.chunks[i].chunk_id, float(scores[i])) for i in order[:k]]

    def vector(self, query: str, role: str, today: date, k: int) -> list[tuple[str, float]]:
        scores = self.P @ self.embedder.embed_query(query)
        mask = self._allowed_mask(role, today)
        scores = np.where(mask, scores, -np.inf)
        order = [i for i in np.argsort(-scores, kind="stable") if mask[i]]
        return [(self.chunks[i].chunk_id, float(scores[i])) for i in order[:k]]

    @staticmethod
    def rrf(*rankings: list[str], k: int = config.RRF_K) -> list[tuple[str, float]]:
        fused: dict[str, float] = defaultdict(float)
        for ranking in rankings:
            for rank, cid in enumerate(ranking, start=1):
                fused[cid] += 1 / (k + rank)
        return sorted(fused.items(), key=lambda x: x[1], reverse=True)

    # --- публічний вхід ---------------------------------------------------------------------

    def search(self, query: str, role: str, today: date, mode: str = config.DEFAULT_MODE,
               top_k: int = config.TOP_K) -> SearchResult:
        if mode not in config.MODES:
            raise ValueError(f"unknown mode {mode}")
        n = config.CANDIDATES

        if mode == "keyword":
            hits = self.keyword(query, role, today, top_k)
            return SearchResult([c for c, _ in hits], "keyword", dict(hits))

        if self.embedder is None:                     # модель векторів не завантажилась
            hits = self.keyword(query, role, today, top_k)
            base = "keyword" if mode == "vector" else "hybrid"
            return SearchResult([c for c, _ in hits], f"{base} (vector_unavailable)", dict(hits))

        if mode == "vector":
            hits = self.vector(query, role, today, top_k)
            return SearchResult([c for c, _ in hits], "vector", dict(hits))

        bm = [c for c, _ in self.keyword(query, role, today, n)]
        vec = [c for c, _ in self.vector(query, role, today, n)]
        fused = self.rrf(bm, vec)[:n]
        if mode == "hybrid":
            return SearchResult([c for c, _ in fused[:top_k]], "hybrid", dict(fused[:top_k]))

        # hybrid+rerank: до 20 кандидатів упорядковує модель спільного кодування
        if self.reranker is None:
            return SearchResult([c for c, _ in fused[:top_k]], "hybrid (rerank_unavailable)",
                                dict(fused[:top_k]))
        candidates = [c for c, _ in fused]
        try:
            scores = self.reranker.score(query, [self.by_id[c].text for c in candidates])
        except Exception:
            return SearchResult(candidates[:top_k], "hybrid (rerank_failed)", dict(fused[:top_k]))
        order = sorted(zip(candidates, scores), key=lambda x: x[1], reverse=True)[:top_k]
        return SearchResult([c for c, _ in order], "hybrid+rerank", dict(order))
