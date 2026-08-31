"""Типи даних навчального застосунку маршрутизації звернень."""

from dataclasses import dataclass
from typing import Literal


Category = Literal[
    "schedule_access",
    "assignment_deadline",
    "technical_problem",
    "grading",
    "administrative",
    "human_review",
]

ValidationStatus = Literal[
    "accepted",
    "invalid_structure",
    "invalid_semantics",
    "refusal",
    "timeout",
    "provider_unavailable",
]


@dataclass(frozen=True)
class ModelDecision:
    """Уже валідований за структурою результат LLM-компонента з LT02."""

    category: Category
    requires_human: bool
    short_reason: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class FinalRoute:
    """Рішення застосунку після перевірки product policy."""

    category: Category
    requires_human: bool
    decision_source: Literal["model", "application_policy", "validation_fallback"]
    reason: str


@dataclass(frozen=True)
class RoutingCase:
    """Один фіксований сценарій для демонстрації та regression checks."""

    case_id: str
    text: str
    model_decision: ModelDecision
    validation_status: ValidationStatus
    expected_category: Category
    expected_source: Literal["model", "application_policy", "validation_fallback"]
