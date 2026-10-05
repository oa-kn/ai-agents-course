"""Правила застосунку (policy) для виходу моделі. Порушення -> invalid_semantics."""

from datetime import date

from .models import TaskCreate
from .parser import ModelProposal, ParseFailure

ALLOWED_PRIORITIES = {"low", "medium", "high"}
MAX_TAGS = 5


def normalize_tags(raw_tags: list[str]) -> list[str]:
    """Нижній регістр, без '#', без порожніх і повторів, порядок першої появи, до 5."""
    result: list[str] = []
    for tag in raw_tags:
        clean = tag.strip().lstrip("#").strip().lower()
        if clean and clean not in result:
            result.append(clean)
    return result[:MAX_TAGS]


def validate_proposal(proposal: ModelProposal, today: date) -> TaskCreate:
    title = proposal.title.strip()
    if not 1 <= len(title) <= 200:
        raise ParseFailure("invalid_semantics", "title")

    due_date = None
    if proposal.due_date is not None:
        try:
            due_date = date.fromisoformat(proposal.due_date)
        except ValueError as error:
            raise ParseFailure("invalid_semantics", "due_date format") from error
        if due_date < today:
            raise ParseFailure("invalid_semantics", "due_date in the past")

    priority = proposal.priority or "medium"
    if priority not in ALLOWED_PRIORITIES:
        raise ParseFailure("invalid_semantics", "priority")

    return TaskCreate(title=title, due_date=due_date, priority=priority, tags=normalize_tags(proposal.tags))
