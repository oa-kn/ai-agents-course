"""Векторні представлення: один контракт і три способи його виконати.

Усі класи повертають нормалізовані вектори (довжина 1), тому косинусна схожість дорівнює скалярному добутку.
Вектори різних моделей між собою порівнювати не можна: запит і фрагменти кодуються однією моделлю.
"""

from __future__ import annotations

import hashlib
import os
import re

import numpy as np

from .config import EMBEDDING_MODEL, load_env


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


class E5Embedder:
    """Основний шлях: multilingual-e5-small (384 виміри) локально, безкоштовно й без мережі після завантаження.

    Модель навчено з префіксами: "query: " для запиту і "passage: " для фрагмента.
    Без префіксів вона не падає, але шукає гірше — це тихий збій.
    """

    def __init__(self, model_name: str = EMBEDDING_MODEL):
        from sentence_transformers import SentenceTransformer   # важкий імпорт — лише тут

        self.model = SentenceTransformer(model_name)
        self.name = model_name
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode([f"passage: {t}" for t in texts], normalize_embeddings=True))

    def embed_query(self, text: str) -> np.ndarray:
        return np.asarray(self.model.encode(f"query: {text}", normalize_embeddings=True))


class OpenAIEmbedder:
    """Необов'язковий шлях через API OpenAI: тексти надсилаються провайдеру, оплата за token.

    OpenRouter моделей векторних представлень не надає, тому тут потрібен OPENAI_API_KEY.
    """

    def __init__(self, model_name: str = "text-embedding-3-small"):
        from openai import OpenAI

        load_env()
        key = os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("Немає OPENAI_API_KEY у файлі .env")
        self.client = OpenAI(base_url="https://api.openai.com/v1", api_key=key)
        self.name = model_name
        self.dim = 1536

    def _embed(self, texts: list[str]) -> np.ndarray:
        response = self.client.embeddings.create(model=self.name, input=texts)
        return _normalize(np.array([d.embedding for d in response.data]))

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return self._embed(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([text])[0]


class HashEmbedder:
    """Заглушка для тестів: «мішок слів», захешований у 384 виміри.

    Не потребує моделі й мережі та дає однакові вектори на будь-якому комп'ютері.
    Змісту не розуміє, тому придатна лише для перевірки правил (фільтри, доступ), а не якості пошуку.
    """

    name = "test-hash-bag-of-words"
    dim = 384

    def _vector(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim)
        for word in re.findall(r"\w+", text.lower()):
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dim] += 1
        return v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return _normalize(np.array([self._vector(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(self._vector(text))


def get_embedder(kind: str = "e5"):
    """kind: "e5" (основний), "openai" або "hash" (тести й швидка перевірка правил)."""
    return {"e5": E5Embedder, "openai": OpenAIEmbedder, "hash": HashEmbedder}[kind]()
