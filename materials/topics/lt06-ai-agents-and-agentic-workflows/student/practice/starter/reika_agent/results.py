"""Спільна форма результату інструмента й сесія пасажира — те, що застосунок знає сам."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from .config import TODAY

Outcome = Literal["ok", "failed", "unknown", "pending"]


class ToolResult(BaseModel):
    """ok — дані є; failed — дію точно не виконано; unknown — сервіс не відповів, результат невідомий;
    pending — дію сформовано, але вона чекає підтвердження пасажира в інтерфейсі."""

    outcome: Outcome
    data: Any = None
    error: str | None = None
    message: str | None = None
    details: list[dict] | None = None

    @classmethod
    def ok(cls, data: Any) -> ToolResult:
        return cls(outcome="ok", data=data)

    @classmethod
    def failed(cls, error: str, message: str = "", **extra) -> ToolResult:
        return cls(outcome="failed", error=error, message=message or None, **extra)

    @classmethod
    def unknown(cls, error: str, message: str) -> ToolResult:
        return cls(outcome="unknown", error=error, message=message)

    @classmethod
    def pending(cls, data: dict) -> ToolResult:
        return cls(outcome="pending", data=data,
                   message="Обмін НЕ виконано: він чекає підтвердження пасажира в інтерфейсі")

    def for_model(self) -> str:
        """Рядок, який отримує модель: без порожніх полів."""
        return json.dumps(self.model_dump(exclude_none=True), ensure_ascii=False)


@dataclass(frozen=True)
class Session:
    """Хто увійшов: пасажир. Ці дані дає вхід у застосунок, а не аргументи моделі."""

    passenger_id: str
    today: date = TODAY
