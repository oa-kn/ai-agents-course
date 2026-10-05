"""Моделі даних уточнювача.

ModelProposal — те, що пропонує модель: лише структура, значення ще не перевірені.
BugCard — картка, яку застосунок погодився зберегти після власних правил.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FailureState = Literal[
    "timeout",
    "rate_limited",
    "provider_unavailable",
    "invalid_structure",
    "incomplete",
    "refused",
    "invalid_semantics",
]

Severity = Literal["low", "medium", "high", "critical"]
Status = Literal["complete", "needs_clarification", "rules_fallback"]

# Компоненти знає застосунок, а не модель: перелік передається моделі як контекст.
DEFAULT_COMPONENTS: tuple[str, ...] = ("login", "search", "cart", "checkout", "profile")

MAX_TEXT_LENGTH = 2000


class ClarifyFailure(Exception):
    """Названий збій. state визначає, чи буде retry, і потрапляє в результат як reason."""

    def __init__(self, state: FailureState, detail: str = "") -> None:
        super().__init__(f"{state}: {detail}" if detail else state)
        self.state = state


class ModelProposal(BaseModel):
    """Структура виходу моделі. Будь-яке поле може бути відсутнім або неправильним."""

    summary: str | None = None
    component: str | None = None
    severity: str | None = None
    steps: list[str] = []
    expected: str | None = None
    actual: str | None = None


class BugCard(BaseModel):
    """Картка для розробника. Значення тут уже пройшли правила застосунку."""

    summary: str = Field(min_length=1, max_length=120)
    component: str | None = None
    severity: Severity | None = None
    steps: list[str] = Field(default_factory=list, max_length=8)
    expected: str | None = None
    actual: str | None = None


class ClarifyOutcome(BaseModel):
    """Результат уточнення: картка, відсутні поля й питання до автора звіту, шлях і причина."""

    status: Status
    card: BugCard
    missing: list[str] = []
    questions: list[str] = []
    path: Literal["llm", "rules_fallback"]
    reason: str | None = None
