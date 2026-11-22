"""Адаптери локальних моделей Hugging Face (sentence-transformers).

Контракти прості й не залежать від бібліотеки:
  Embedder.embed_passages(texts) -> np.ndarray (N × d, нормалізовані)
  Embedder.embed_query(text)     -> np.ndarray (d,)
  Reranker.score(query, texts)   -> list[float]
Тести підставляють власні реалізації тих самих контрактів.
"""

from __future__ import annotations

import logging
import sys

import numpy as np

from . import config

log = logging.getLogger(__name__)


class E5Embedder:
    """multilingual-e5-small: модель навчали з префіксами `query: ` і `passage: `."""

    def __init__(self, model_name: str = config.EMBED_MODEL, use_prefixes: bool = True):
        from sentence_transformers import SentenceTransformer  # важкий імпорт — лише тут

        self.name = model_name + ("" if use_prefixes else " (no-prefix)")
        self.use_prefixes = use_prefixes
        self.model = SentenceTransformer(model_name)

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        prefix = "passage: " if self.use_prefixes else ""
        return self.model.encode([prefix + t for t in texts], normalize_embeddings=True)

    def embed_query(self, text: str) -> np.ndarray:
        prefix = "query: " if self.use_prefixes else ""
        return self.model.encode(prefix + text, normalize_embeddings=True)


class CrossEncoderReranker:
    """Модель спільного кодування: оцінює пару «запит — фрагмент» разом."""

    def __init__(self, model_name: str = config.RERANK_MODEL):
        from sentence_transformers import CrossEncoder

        self.name = model_name
        self.model = CrossEncoder(model_name)

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [float(s) for s in self.model.predict([(query, t) for t in texts])]


def try_load_models(with_embedder: bool = True, with_reranker: bool = True):
    """Повертає (embedder|None, reranker|None, notes). Збій завантаження не зупиняє сервіс."""
    embedder = reranker = None
    notes: list[str] = []
    if with_embedder:
        try:
            embedder = E5Embedder()
        except Exception as e:  # немає мережі, немає пакета, пошкоджений кеш
            notes.append(f"embedding model unavailable: {type(e).__name__}")
            print(f"[libdesk] модель векторних представлень не завантажилась: {e}", file=sys.stderr)
    if with_reranker:
        try:
            reranker = CrossEncoderReranker()
        except Exception as e:
            notes.append(f"rerank model unavailable: {type(e).__name__}")
            print(f"[libdesk] модель повторного ранжування не завантажилась: {e}", file=sys.stderr)
    return embedder, reranker, notes
