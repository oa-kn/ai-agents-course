"""Тема 7 (TOPIC_CARD.md, розділ 7): застарілі терміни й сценарії не трапляються в матеріалах теми.

Матеріали теми 7 перебудовують за карткою етап за етапом. Перевіряються: застосунок «Кампус» (код, дані, README,
HOW_IT_WORKS) — з етапу К2 — і файли з REBUILT, які додає кожен наступний етап (лекція, гід, бриф, конспект, Lab 3,
зібрана колода). Не перевіряються: картка (вона визначає перелік), PROCESS.md, NEXT_CHAT_HANDOFF.md, оригінали
документів НаУОА в data/source-docs і службові каталоги. Тести читають лише файли: без мережі й запуску.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[1]            # campus-rag
TOPIC_DIR = APP_DIR.parents[2]                           # lt07-agent-security-reliability-and-control
IN_PACKAGE = APP_DIR == TOPIC_DIR / "lecture" / "practice" / "campus-rag" and (TOPIC_DIR / "TOPIC_CARD.md").is_file()

# Шляхи відносно теми, уже перебудовані за карткою: К3 — lecture/LECTURE_TEXT.md, К4 — гід і runbook, К5 — бриф,
# К6 — конспект, README, Lab 3, К7 — teacher/slides/LT07.html. Папку застосунку перевіряємо завжди.
REBUILT: tuple[str, ...] = ("lecture/practice/campus-rag", "lecture/LECTURE_TEXT.md",
                             "lecture/practice/LECTURE_PRACTICE_GUIDE.md", "teacher/LECTURE_DEMO_RUNBOOK.md",
                             "teacher/PRESENTATION_BRIEF.qmd", "teacher/visuals_src", "lecture/visuals/slides",
                             "student/STUDENT_HANDOUT.md", "student/README.md", "student/Lab 3", "teacher/lab")

TERMS = {
    "перескладання": r"перескладан",
    "retake / RETAKE_TEXT": r"retake",
    "гуртожиток": r"гуртожит",
    "E1042": r"\bE1042\b",
    "апеляція на оцінку": r"апеляці\w*\s+на\s+оцінк",
    "математичний аналіз": r"математичн\w*\s+аналіз",
    "фізика як дисципліна прикладу": r"\bфізик(?:а|и|у|ою|і)?\b(?!-)",
    "синхронізація оцінок з Moodle": r"синхроніз\w*\s+(?:\w+\s+){0,2}?оцін",
    "курсові роботи": r"курсов\w*\s+роб[оі]т",
    "довідник «Кампус»": r"довідник\w*\s+«Кампус",
    "campus.edu.ua": r"campus\.edu\.ua",
    "chat-tips-retake": r"chat-tips-retake",
    "student-forum-digest": r"student-forum-digest",
    "exam-rules": r"exam-rules",
    "CHAT_TIP_TEXT": r"CHAT_TIP_TEXT",
    "p7-managed-chat.http / .http теми 7": r"p7-[\w-]*\.http",
    "Postman теми 7": r"postman_collection",
    "«Хвиля»": r"«Хвил",
    "оцінювання траєкторії як розділ": r"оцінюванн\w*\s+траєкторі\w*(?![^.\n]{0,60}наступн)",
}

# Свідомі винятки: (файл відносно теми, ключ із TERMS) → чому дозволено. Додавати лише з рішення викладача.
ALLOWED: dict[tuple[str, str], str] = {}

TEXT_SUFFIXES = {".md", ".qmd", ".py", ".html", ".htm", ".svg", ".json", ".jsonl", ".txt", ".ps1", ".js",
                 ".css", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".example"}
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules", "campus_rag.egg-info",
             "source-docs", "source-index", "qdrant", ".state", "results"}
SKIP_FILES = {"TOPIC_CARD.md", "PROCESS.md", "NEXT_CHAT_HANDOFF.md", Path(__file__).name}


def walk(start: Path):
    for root, dirs, files in os.walk(start):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            yield Path(root) / name


def topic_files() -> list[Path]:
    found = []
    for rel in REBUILT:
        start = TOPIC_DIR / rel
        paths = [start] if start.is_file() else walk(start)
        found += [p for p in paths if p.name not in SKIP_FILES and p.suffix.lower() in TEXT_SUFFIXES]
    return found


FILES = topic_files() if IN_PACKAGE else []
pytestmark = pytest.mark.skipif(not IN_PACKAGE, reason="застосунок скопійовано без матеріалів теми")


def test_scan_covers_app():
    rels = {path.relative_to(TOPIC_DIR).as_posix() for path in FILES}
    expected = {"lecture/practice/campus-rag/campus_rag/agent_graph.py",
                "lecture/practice/campus-rag/campus_rag/security.py",
                "lecture/practice/campus-rag/data/docs/student-chat-digest.md"}
    assert expected <= rels, f"не потрапили в перевірку: {sorted(expected - rels)}"


def test_no_http_or_postman_files_in_app():
    leftovers = [p.name for p in walk(APP_DIR) if p.suffix == ".http" or p.name.endswith(".postman_collection.json")]
    assert not leftovers, leftovers


@pytest.mark.parametrize("key", list(TERMS))
def test_no_outdated_terms(key):
    pattern = re.compile(TERMS[key], re.IGNORECASE)
    hits = []
    for path in FILES:
        rel = path.relative_to(TOPIC_DIR).as_posix()
        if (rel, key) in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            if match := pattern.search(line):
                excerpt = line[max(0, match.start() - 40):match.end() + 40].strip()
                hits.append(f"{rel}:{number}: «{excerpt}»")
    assert not hits, f"Застарілий термін «{key}» — {len(hits)} збігів:\n" + "\n".join(hits[:60])
