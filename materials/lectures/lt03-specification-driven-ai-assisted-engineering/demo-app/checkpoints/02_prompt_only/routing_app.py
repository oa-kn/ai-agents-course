"""Checkpoint 2: слабка пропозиція — правило додано лише в prompt."""

APP_INSTRUCTIONS = """
Route the request. Appeals and academic-integrity cases must require human review.
""".strip()


def finalize_route(text: str, category: str, requires_human: bool, validation_status: str) -> str:
    # Код усе ще безумовно довіряє schema-valid model decision.
    del text
    if validation_status != "accepted" or requires_human:
        return "human_review"
    return category
