"""Вибір шляху: модель -> правила застосунку -> повна картка, питання або fallback."""

from __future__ import annotations

from typing import Protocol

from .fallback import rules_fallback
from .models import MAX_TEXT_LENGTH, ClarifyFailure, ClarifyOutcome, FailureState, ModelProposal
from .policy import review_proposal
from .questions import questions_for

RETRYABLE = {"timeout", "rate_limited"}
MAX_ATTEMPTS = 2  # перша спроба + один retry


class Proposer(Protocol):
    def propose(self, text: str, components: tuple[str, ...]) -> ModelProposal: ...


def check_text(text: str) -> str:
    """Межа входу: 1–2000 символів, не з самих пробілів. Інакше модель не викликається."""
    if not text.strip() or len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"Звіт має містити від 1 до {MAX_TEXT_LENGTH} символів тексту")
    return text


def clarify(text: str, proposer: Proposer, components: tuple[str, ...]) -> ClarifyOutcome:
    check_text(text)
    state: FailureState = "provider_unavailable"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            proposal = proposer.propose(text, components)
        except ClarifyFailure as failure:
            state = failure.state
        except Exception:  # непередбачена помилка клієнта не виходить за межі застосунку
            state = "provider_unavailable"
        else:
            try:
                card, missing = review_proposal(proposal, components)
            except ClarifyFailure as failure:
                state = failure.state
            else:
                if missing:
                    return ClarifyOutcome(
                        status="needs_clarification",
                        card=card,
                        missing=missing,
                        questions=questions_for(missing, components),
                        path="llm",
                    )
                return ClarifyOutcome(status="complete", card=card, path="llm")
        if state in RETRYABLE and attempt < MAX_ATTEMPTS:
            continue
        return rules_fallback(text, components, state)
    raise AssertionError("недосяжно")
