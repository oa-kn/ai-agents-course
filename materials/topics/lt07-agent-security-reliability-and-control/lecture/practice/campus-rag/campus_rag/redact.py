"""Тема 7, розділ 6: безпечний журнал — маскування персональних даних і секретів перед записом.

Журнал перебігу теми 6 зберігає все: номер студента, адреси, текст звернень, а якщо помилитися — і ключ API.
Перед тим як журнал покине пам'ять процесу (файл `journal.jsonl`, слід у вебчаті, система спостереження),
його маскують за шаблонами. Межа: шаблони впізнають лише відомі формати; ім'я людини чи тему роботи у
вільному тексті вони не знайдуть. Шифрування контрольних точок (agent_graph.py) захищає файл стану, але не
журнал, який читають люди й інструменти спостереження, — тому потрібні обидва заходи.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

# Порядок важливий: спершу секрети (вони можуть містити символи, схожі на інші шаблони).
REDACTIONS: list[tuple[str, re.Pattern, str]] = [
    ("api_key", re.compile(r"\bsk-(?:or-v1-|proj-)?[A-Za-z0-9_-]{16,}"), "sk-***"),
    ("email", re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)"), r"***@\1"),
    ("phone", re.compile(r"(?<!\d)(?:\+?380|0)\d{9}(?!\d)"), "+380*********"),
    ("student_id", re.compile(r"\bS-\d{4}\b"), "S-****"),
]


def redact(text: str) -> str:
    """Текст із масками: S-1077 → S-****, kerivnyk.demo@oa.edu.ua → ***@oa.edu.ua, ключ → sk-***."""
    for _name, pattern, mask in REDACTIONS:
        text = pattern.sub(mask, text)
    return text


def redact_value(value):
    """Рекурсивно: рядки маскуються, словники й списки обходяться (слід має вкладені поля)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(v) for v in value]
    return value


def leaks(value) -> dict[str, int]:
    """Скільки збігів із шаблонами лишилося (після маскування — жодного, крім уже замаскованих форм)."""
    text = json.dumps(value, ensure_ascii=False)
    found = {}
    for name, pattern, _mask in REDACTIONS:
        hits = [m.group(0) for m in pattern.finditer(text) if not m.group(0).startswith(("***@", "sk-***"))]
        if hits:
            found[name] = len(hits)
    return found


class Journal:
    """Журнал виконань `journal.jsonl`: кожен запис маскується до того, як потрапить у файл."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def write(self, record: dict) -> dict:
        safe = redact_value({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record})
        line = json.dumps(safe, ensure_ascii=False, default=str)
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        return safe

    def tail(self, n: int = 50) -> list[dict]:
        if not self.path.is_file():
            return []
        with self.lock:
            lines = self.path.read_text(encoding="utf-8").splitlines()[-n:]
        return [json.loads(line) for line in lines if line.strip()]
