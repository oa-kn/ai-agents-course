"""Детермінована product policy поверх пропозиції LLM."""

from .domain import FinalRoute, ModelDecision, ValidationStatus


HUMAN_REVIEW_SIGNALS: dict[str, tuple[str, ...]] = {
    "appeal": ("апеляц", "оскарж"),
    "academic_integrity": ("академічн", "доброчесн", "плагіат"),
}


def _matched_policy(text: str) -> str | None:
    normalized = text.casefold()
    for policy_name, signals in HUMAN_REVIEW_SIGNALS.items():
        if any(signal in normalized for signal in signals):
            return policy_name
    return None


def finalize_route(
    text: str,
    model_decision: ModelDecision,
    validation_status: ValidationStatus = "accepted",
) -> FinalRoute:
    """Застосувати правила продукту, не делегуючи остаточне рішення prompt-у."""

    if validation_status != "accepted":
        return FinalRoute(
            category="human_review",
            requires_human=True,
            decision_source="validation_fallback",
            reason=f"Результат моделі не прийнято: {validation_status}.",
        )

    policy_name = _matched_policy(text)
    if policy_name is not None:
        return FinalRoute(
            category="human_review",
            requires_human=True,
            decision_source="application_policy",
            reason=f"Спрацювало обов'язкове правило: {policy_name}.",
        )

    if model_decision.requires_human or model_decision.category == "human_review":
        return FinalRoute(
            category="human_review",
            requires_human=True,
            decision_source="model",
            reason=model_decision.short_reason,
        )

    return FinalRoute(
        category=model_decision.category,
        requires_human=False,
        decision_source="model",
        reason=model_decision.short_reason,
    )
