"""Правила застосунку після моделі: що з пропозиції можна зберегти в картку.

Модель лише пропонує поля. Цей модуль вирішує, яке значення допустиме, якого бракує
(тоді автору звіту поставлять питання) і яке порушує правила (тоді — fallback).
"""

from __future__ import annotations

import re

from .models import BugCard, ClarifyFailure, ModelProposal

ALLOWED_SEVERITIES = {"low", "medium", "high", "critical"}
MAX_SUMMARY_LENGTH = 120
MAX_STEPS = 8
MAX_STEP_LENGTH = 200

# Поля, без яких картка не вважається повною. Порядок збігається з questions.QUESTION_TEMPLATES.
REQUIRED_FIELDS = ("component", "severity", "steps", "expected", "actual")

_LIST_MARKER = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s*")


def normalize_steps(raw_steps: list[str]) -> list[str]:
    """Прибирає нумерацію й маркери списку, зайві пробіли та порожні кроки."""
    result = []
    for step in raw_steps:
        clean = " ".join(_LIST_MARKER.sub("", step).split())
        if clean:
            result.append(clean)
    return result


def review_proposal(proposal: ModelProposal, components: tuple[str, ...]) -> tuple[BugCard, list[str]]:
    """Перевіряє пропозицію моделі й повертає (картка, назви відсутніх полів).

    TODO(студент): реалізуйте правила зі свого CHANGE-SPEC.md.

    - Значення, яке порушує правило, НЕ виправляється «на льоту»:
      raise ClarifyFailure("invalid_semantics", "<яке правило>").
    - Поле, якого немає у звіті, не є помилкою: воно потрапляє в список відсутніх,
      і застосунок поставить автору звіту питання (questions.questions_for).
    - Картка містить лише значення, що пройшли правила; відсутні поля — None або [].
    - Рішення, що робити з компонентом поза переліком components, кількістю кроків
      понад MAX_STEPS та однаковими expected і actual, ухвалюєте ви й записуєте в CHANGE-SPEC.md.
    """
    raise NotImplementedError("TODO: реалізуйте review_proposal за своєю специфікацією")
