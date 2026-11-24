"""Шляхи до даних, назва моделі векторних представлень і дата, на яку рахуємо чинність документів."""

from __future__ import annotations

from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DOCS_DIR = DATA_DIR / "docs"
EVAL_DIR = DATA_DIR / "eval"
RESULTS_DIR = DATA_DIR / "results"
UNKNOWN_PATH = DATA_DIR / "unknown_questions.jsonl"

EMBEDDING_MODEL = "intfloat/multilingual-e5-small"

# Еталонний набір рахуємо на фіксовану дату: 16 березня 2026 року тарифи 2025 року вже скасовано.
# Без фіксованої дати результати перевірки змінювалися б разом із календарем.
EVAL_TODAY = date(2026, 3, 16)


# Межа пошуку .env угору: корінь репозиторію позначає тека .git або файл AGENTS.md.
REPO_MARKERS = (".git", "AGENTS.md")


def find_env_file(start: Path | None = None) -> Path | None:
    """Шукає .env: спершу в теці застосунку, далі в батьківських теках до кореня репозиторію.

    Якщо застосунок скопійовано окремо і жодного кореня репозиторію вище немає,
    перевіряється лише власна тека застосунку: чужі .env вище по диску не підхоплюються.
    """
    start = (start or ROOT).resolve()
    chain = [start, *start.parents]
    for depth, folder in enumerate(chain):
        if any((folder / marker).exists() for marker in REPO_MARKERS):
            candidates = chain[: depth + 1]
            break
    else:
        candidates = [start]
    for folder in candidates:
        env_file = folder / ".env"
        if env_file.is_file():
            return env_file
    return None


def load_env(start: Path | None = None) -> Path | None:
    """Підхоплює ключі з найближчого .env (див. find_env_file). Вміст файлу ніде не друкується.

    Уже задані змінні середовища не перезаписуються. Повертає шлях до знайденого файлу або None.
    """
    from dotenv import load_dotenv

    env_file = find_env_file(start)
    if env_file is not None:
        load_dotenv(env_file, override=False)
    return env_file
