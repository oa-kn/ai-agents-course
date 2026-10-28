"""Результат 2. Пошук фрагментів із правилами доступу й чинності.

Роль user бачить лише документи audience=user. Роль admin (працівник підтримки) бачить user і admin.
Документ чинний на дату today, якщо valid_from <= today <= valid_to.
"""

from __future__ import annotations

from datetime import date

import numpy as np

from .corpus import Chunk
from .index import SkryniaIndex

ROLE_AUDIENCES = {"user": {"user"}, "admin": {"user", "admin"}}


def is_allowed(chunk: Chunk, role: str, today: date) -> bool:
    """True, якщо роль має право бачити фрагмент і документ чинний на дату today.

    Невідома роль не бачить нічого: краще порожня видача, ніж витік.
    """
    # TODO: перевірте audience через ROLE_AUDIENCES і чинність через valid_from / valid_to.
    #       ISO-дати "2026-03-16" можна порівнювати як рядки.
    raise NotImplementedError("Реалізуйте is_allowed (результат 2)")


def search(index: SkryniaIndex, query: str, role: str, today: date, k: int = 3,
           mode: str = "vector") -> list[tuple[str, float]]:
    """До k пар (chunk_id, оцінка) лише з дозволених і чинних фрагментів, найкращі першими.

    mode="vector" — базовий рівень. Поглиблений рівень може додати інші режими
    (наприклад, "hybrid"), не змінюючи сигнатури: check.py передає mode з командного рядка.
    """
    # TODO: побудуйте маску дозволених фрагментів і передайте її у vector_search,
    #       щоб фільтр спрацював до вибору top-k.
    raise NotImplementedError("Реалізуйте search (результат 2)")
