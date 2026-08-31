"""Checkpoint 3: accepted proposal — обов'язкова policy належить application."""

HUMAN_REVIEW_SIGNALS = ("апеляц", "оскарж", "академічн", "доброчесн", "плагіат")


def finalize_route(text: str, category: str, requires_human: bool, validation_status: str) -> str:
    normalized = text.casefold()
    if validation_status != "accepted":
        return "human_review"
    if any(signal in normalized for signal in HUMAN_REVIEW_SIGNALS):
        return "human_review"
    if requires_human or category == "human_review":
        return "human_review"
    return category
