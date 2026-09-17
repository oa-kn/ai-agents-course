"""Перший малий приріст: апеляція має пріоритет над model category."""

APPEAL_SIGNALS = ("апеляц", "оскарж")


def finalize_route(text: str, category: str, requires_human: bool, validation_status: str) -> str:
    if validation_status != "accepted":
        return "human_review"
    if any(signal in text.casefold() for signal in APPEAL_SIGNALS):
        return "human_review"
    if requires_human or category == "human_review":
        return "human_review"
    return category
