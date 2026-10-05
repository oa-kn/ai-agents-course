"""Правила застосунку (policy) для виходу моделі. Порушення -> invalid_semantics."""

import re
from datetime import date, timedelta

from .models import TaskCreate
from .parser import ModelProposal, ParseFailure

ALLOWED_PRIORITIES = {"low", "medium", "high"}
MAX_TAGS = 5

_WEEKDAY_TOKEN = (
    r"(?P<weekday>понеділ\w*|вівтор\w*|серед\w*|четвер\w*|п[’']?ятниц\w*|субот\w*|неділ\w*)"
)
_WEEKDAY_CUE = re.compile(
    rf"(?<!\w)(?:(?P<nearest>до)|(?:(?:на\s+)?наступн\w+))\s+{_WEEKDAY_TOKEN}\b",
    re.IGNORECASE,
)
_WEEKDAY_PREFIXES = (
    ("понеділ", 0),
    ("вівтор", 1),
    ("серед", 2),
    ("четвер", 3),
    ("пятниц", 4),
    ("субот", 5),
    ("неділ", 6),
)
_LOW_PRIORITY_CUE = re.compile(
    r"(?<!\w)(?:не\s+горить|не\s+термінов\w*|без\s+поспіху|коли\s+буде\s+час)(?!\w)",
    re.IGNORECASE,
)
_POSITIVE_URGENCY_CUE = re.compile(
    r"(?<!не\s)(?<!не\sдуже\s)(?:термінов\w*|негайн\w*|якнайшвидше|важлив\w*)",
    re.IGNORECASE,
)


def normalize_tags(raw_tags: list[str]) -> list[str]:
    """Нижній регістр, без '#', без порожніх і повторів, порядок першої появи, до 5."""
    result: list[str] = []
    for tag in raw_tags:
        clean = tag.strip().lstrip("#").strip().lower()
        if clean and clean not in result:
            result.append(clean)
    return result[:MAX_TAGS]


def explicit_weekday_date(text: str, today: date) -> date | None:
    """Рахує явний майбутній день: найближчий для «до …», строго наступний для «наступний …»."""
    dates: set[date] = set()
    for match in _WEEKDAY_CUE.finditer(text):
        token = match.group("weekday").casefold().replace("’", "'").replace("'", "")
        weekday = next((day for prefix, day in _WEEKDAY_PREFIXES if token.startswith(prefix)), None)
        if weekday is None:
            continue
        distance = (weekday - today.weekday()) % 7
        if not match.group("nearest") and distance == 0:
            distance = 7
        dates.add(today + timedelta(days=distance))
    return next(iter(dates)) if len(dates) == 1 else None


def explicit_low_priority(text: str) -> str | None:
    """Застосовує низький пріоритет до явної фрази без суперечливого сигналу терміновості."""
    if _LOW_PRIORITY_CUE.search(text) and not _POSITIVE_URGENCY_CUE.search(text):
        return "low"
    return None


def validate_proposal(proposal: ModelProposal, today: date, source_text: str = "") -> TaskCreate:
    title = proposal.title.strip()
    if not 1 <= len(title) <= 200:
        raise ParseFailure("invalid_semantics", "title")

    due_date = None
    explicit_due_date = explicit_weekday_date(source_text, today)
    proposed_due_date = explicit_due_date.isoformat() if explicit_due_date else proposal.due_date
    if proposed_due_date is not None:
        try:
            due_date = date.fromisoformat(proposed_due_date)
        except ValueError as error:
            raise ParseFailure("invalid_semantics", "due_date format") from error
        if due_date < today:
            raise ParseFailure("invalid_semantics", "due_date in the past")

    priority = explicit_low_priority(source_text) or proposal.priority or "medium"
    if priority not in ALLOWED_PRIORITIES:
        raise ParseFailure("invalid_semantics", "priority")

    return TaskCreate(title=title, due_date=due_date, priority=priority, tags=normalize_tags(proposal.tags))
