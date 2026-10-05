"""Оркестрація: модель -> policy; один retry для тимчасових збоїв; інакше fallback на правилах."""

from dataclasses import dataclass
from datetime import date

from .fallback import rules_fallback
from .models import TaskCreate
from .parser import ParseFailure, TaskParser
from .policy import validate_proposal

RETRYABLE = {"timeout", "rate_limited"}
MAX_ATTEMPTS = 2  # перша спроба + один retry


@dataclass
class ParseOutcome:
    task: TaskCreate
    parsed: bool
    path: str
    reason: str | None


def parse_task(text: str, parser: TaskParser, today: date) -> ParseOutcome:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            proposal = parser.propose(text, today)
            task = validate_proposal(proposal, today, source_text=text)
            return ParseOutcome(task=task, parsed=True, path="llm", reason=None)
        except ParseFailure as failure:
            state = failure.state
        except Exception:  # непередбачена помилка клієнта ніколи не стає 500
            state = "provider_unavailable"
        if state in RETRYABLE and attempt < MAX_ATTEMPTS:
            continue
        return ParseOutcome(task=rules_fallback(text, today), parsed=False, path="rules_fallback", reason=state)
    raise AssertionError("недосяжно")
