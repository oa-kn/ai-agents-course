"""Розділи 2.6 і 2.9: один контракт embed(тексти) → вектори і кілька способів його виконати.

Усі класи повертають нормалізовані вектори (довжина 1), тому схожість —
це скалярний добуток. Назва моделі (`name`) зберігається разом з індексом:
вектори різних моделей порівнювати не можна.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request

import numpy as np

from .config import EMBEDDING_MODEL
from .text import words


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


class E5Embedder:
    """Основний шлях курсу: multilingual-e5-small у процесі Python, безкоштовно й офлайн."""

    def __init__(self, model_name: str = EMBEDDING_MODEL, use_prefixes: bool = True,
                 revision: str | None = None):
        from sentence_transformers import SentenceTransformer   # важкий імпорт — лише тут

        # Кеш Hugging Face (HF_HOME): та сама копія моделі для зошитів, сервісу й LECTURE_PRACTICE_GUIDE.md, крок 6.
        self.model = SentenceTransformer(model_name, revision=revision)
        self.use_prefixes = use_prefixes                       # False — щоб показати тихий збій
        self.name = model_name + (f"@{revision}" if revision else "") + (
            "" if use_prefixes else " (без префіксів)")
        # sentence-transformers ≥ 6.2 перейменувала метод; старі версії мають лише стару назву
        get_dim = getattr(self.model, "get_embedding_dimension", None) or self.model.get_sentence_embedding_dimension
        self.dim = get_dim()

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        prefix = "passage: " if self.use_prefixes else ""
        return self.model.encode([f"{prefix}{t}" for t in texts], normalize_embeddings=True)

    def embed_query(self, text: str) -> np.ndarray:
        prefix = "query: " if self.use_prefixes else ""
        return self.model.encode(f"{prefix}{text}", normalize_embeddings=True)


class OpenAIEmbedder:
    """Зовнішній API: тексти документів надсилаються провайдеру, оплата за token.

    Ключ береться зі змінної EMBEDDING_API_KEY або OPENAI_API_KEY.
    OpenRouter не надає моделей векторних представлень, тому тут потрібен ключ OpenAI.
    """

    def __init__(self, model_name: str = "text-embedding-3-small"):
        from openai import OpenAI

        key = os.getenv("EMBEDDING_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("Немає ключа: задайте EMBEDDING_API_KEY або OPENAI_API_KEY у файлі .env")
        self.client = OpenAI(api_key=key)
        self.name = model_name
        self.dim = 1536 if model_name == "text-embedding-3-small" else None

    def _embed(self, texts: list[str]) -> np.ndarray:
        response = self.client.embeddings.create(model=self.name, input=texts)
        return _normalize(np.array([d.embedding for d in response.data]))

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return self._embed(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([text])[0]


class OllamaEmbedder:
    """Окремий локальний сервіс: Ollama на http://localhost:11434 з моделлю embeddinggemma."""

    def __init__(self, model_name: str = "embeddinggemma", host: str | None = None):
        self.name = model_name
        self.host = host or os.getenv("OLLAMA_HOST", "http://localhost:11434")
        self.dim = None

    def _embed(self, texts: list[str]) -> np.ndarray:
        payload = json.dumps({"model": self.name, "input": texts}).encode()
        request = urllib.request.Request(
            f"{self.host}/api/embed", data=payload, headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            vectors = np.array(json.load(response)["embeddings"])
        self.dim = vectors.shape[1]
        return _normalize(vectors)

    # EmbeddingGemma теж розрізняє ролі текстів, але власними префіксами.
    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return self._embed([f"title: none | text: {t}" for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([f"task: search result | query: {text}"])[0]


class HashEmbedder:
    """Заглушка для тестів: «мішок слів», захешований у 384 виміри.

    Не потребує моделі й мережі, дає однакові вектори на будь-якому комп'ютері.
    Змісту не розуміє; потрібна лише для перевірки правил (фільтри, доступ), а не якості.
    """

    name = "test-hash-bag-of-words"
    dim = 384

    def _vector(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim)
        for w in words(text):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1
        return v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return _normalize(np.array([self._vector(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(self._vector(text))


def get_embedder(kind: str = "e5", **kwargs):
    """kind: "e5" (основний), "openai", "ollama" або "hash" (для тестів)."""
    return {
        "e5": E5Embedder, "openai": OpenAIEmbedder,
        "ollama": OllamaEmbedder, "hash": HashEmbedder,
    }[kind](**kwargs)
