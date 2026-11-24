"""Розділ 2.2: наївне порівняння текстів «мішком слів»."""

import re

import numpy as np


def words(text: str) -> list[str]:
    """Ділить текст на слова: нижній регістр, лише букви й цифри (E-1042 → «e», «1042»)."""
    return re.findall(r"\w+", text.lower())


def bag_of_words(texts: list[str]) -> np.ndarray:
    vocab = sorted({w for t in texts for w in words(t)})
    index = {w: i for i, w in enumerate(vocab)}
    vectors = np.zeros((len(texts), len(vocab)))
    for row, t in enumerate(texts):
        for w in words(t):
            vectors[row, index[w]] += 1
    return vectors


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    if norm == 0:
        return 0.0                      # порожній текст ні на що не схожий
    return float(a @ b / norm)
