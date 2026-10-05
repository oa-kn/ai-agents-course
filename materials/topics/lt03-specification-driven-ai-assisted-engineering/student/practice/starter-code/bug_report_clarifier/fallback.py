"""Fallback на правилах: з тексту береться лише однозначне, решта полів — питання до автора."""

from __future__ import annotations

from .models import BugCard, ClarifyOutcome, FailureState
from .questions import QUESTION_TEMPLATES, questions_for


def rules_fallback(text: str, components: tuple[str, ...], reason: FailureState) -> ClarifyOutcome:
    """Картка лише з короткою суттю — першим рядком звіту, обрізаним до 120 символів.

    Компонент, серйозність, кроки й очікування не вгадуються: для кожного поля є питання.
    """
    first_line = text.strip().splitlines()[0].strip()
    card = BugCard(summary=first_line[:120])
    return ClarifyOutcome(
        status="rules_fallback",
        card=card,
        missing=list(QUESTION_TEMPLATES),
        questions=questions_for(list(QUESTION_TEMPLATES), components),
        path="rules_fallback",
        reason=reason,
    )
