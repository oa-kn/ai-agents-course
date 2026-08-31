"""Checkpoint 1: застосунок без нового safety requirement."""


def finalize_route(text: str, category: str, requires_human: bool, validation_status: str) -> str:
    del text
    if validation_status != "accepted" or requires_human:
        return "human_review"
    return category
