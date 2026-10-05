"""Fallback на правилах: лише однозначне з тексту, без вигаданого «AI-результату»."""

import re
from datetime import date

from .models import TaskCreate

HASHTAG = re.compile(r"#(\w+)")
ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def rules_fallback(text: str, today: date) -> TaskCreate:
    tags: list[str] = []
    for tag in HASHTAG.findall(text):
        tag = tag.lower()
        if tag not in tags:
            tags.append(tag)

    due_date = None
    for candidate in ISO_DATE.findall(text):
        try:
            parsed = date.fromisoformat(candidate)
        except ValueError:
            continue
        if parsed >= today:
            due_date = parsed
            break

    return TaskCreate(title=text.strip()[:200], due_date=due_date, priority="medium", tags=tags[:5])
