"""Спільна форма результату інструмента й сесія власника — те, що застосунок знає сам."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from .clinic_api import OWNERS
from .config import TODAY

Outcome = Literal["ok", "failed", "unknown", "pending"]


class ToolResult(BaseModel):
    """ok — дані є; failed — дію точно не виконано; unknown — дію могли виконати або ні;
    pending — дію сформовано, але вона чекає підтвердження власника в інтерфейсі."""

    outcome: Outcome
    data: Any = None
    error: str | None = None
    message: str | None = None
    retry_after_s: int | None = None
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
                   message="Запис НЕ створено: він чекає підтвердження власника в інтерфейсі")

    def for_model(self) -> str:
        """Рядок, який отримує модель: без порожніх полів."""
        return json.dumps(self.model_dump(exclude_none=True), ensure_ascii=False)


@dataclass(frozen=True)
class Session:
    """Хто увійшов: власник і його тварини. Ці дані дає вхід у застосунок, а не аргументи моделі."""

    owner_id: str
    pets: dict[str, str] = field(default_factory=dict)       # pet_id → «кіт Мурчик»
    today: date = TODAY


def login(owner_id: str) -> Session:
    """Навчальний «вхід»: профіль власника з довідника клініки."""
    profile = OWNERS[owner_id]
    return Session(owner_id=owner_id, pets=dict(profile["pets"]))
