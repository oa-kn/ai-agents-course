"""Результат 1. Векторний індекс фрагментів: матриця векторів N × dim і метадані кожного рядка.

Для корпусу з кількох десятків фрагментів точний перебір NumPy швидший і простіший за окреме сховище векторів.
Індекс живе в пам'яті і будується заново під час кожного запуску.
"""

from __future__ import annotations

import numpy as np

from .corpus import Chunk


class SkryniaIndex:
    def __init__(self, chunks: list[Chunk], embedder):
        self.chunks = list(chunks)
        self.chunk_by_id = {c.chunk_id: c for c in self.chunks}
        self.embedder = embedder
        self.vectors = self._embed_chunks()        # рядок i — вектор фрагмента self.chunks[i]

    def _embed_chunks(self) -> np.ndarray:
        """Вектори всіх фрагментів одним викликом embed_passages: масив форми (N, dim)."""
        # TODO: закодуйте тексти фрагментів (chunk.text) у тому ж порядку, що й self.chunks.
        raise NotImplementedError("Реалізуйте _embed_chunks (результат 1)")

    def vector_search(self, query: str, k: int = 3,
                      allowed: np.ndarray | None = None) -> list[tuple[str, float]]:
        """До k пар (chunk_id, косинусна схожість), найкращі першими.

        allowed — необов'язкова булева маска довжини N. Якщо її передано, фрагменти з False
        не беруть участі в ранжуванні взагалі: результат містить k дозволених фрагментів,
        якщо стільки дозволених є в корпусі (фільтр до ранжування, а не після нього).
        """
        # TODO: закодуйте запит (embed_query), порахуйте схожість з усіма рядками self.vectors,
        #       виключіть недозволені рядки й поверніть k найкращих.
        raise NotImplementedError("Реалізуйте vector_search (результат 1)")
