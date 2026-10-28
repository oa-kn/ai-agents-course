"""Журнал питань без відповіді: що треба дописати в довідку.

Ідею адаптовано з ed-donner/agents, 1_foundations/twin/tools.py, функція record_unknown_question,
commit da893370 (MIT License, Copyright (c) 2025 Ed Donner). Там модель сама вирішує викликати інструмент,
а запис надсилається сповіщенням через Pushover. Тут рішення ухвалює код: щойно результат — no_answer,
питання дописується в локальний файл JSON Lines. Модель цей журнал не бачить і не викликає.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .config import UNKNOWN_PATH


def record_unknown_question(question: str, role: str, reason: str, path: Path = UNKNOWN_PATH) -> None:
    """Дописує один рядок: час (UTC), питання, роль і причину відмови.

    Питання користувача може містити особисті дані, тому файл лишається локальним і не потрапляє в git.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "question": question,
        "role": role,
        "reason": reason,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_unknown_questions(path: Path = UNKNOWN_PATH) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
