"""Шляхи, фіксована дата перевірки, адреса API клініки й пошук файлу .env."""

from __future__ import annotations

from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SERVICES_PATH = DATA_DIR / "services.json"
RESULTS_DIR = DATA_DIR / "results"

# Перевірки рахуємо на фіксовану дату, щоб розклад і «дата в минулому» не залежали від календаря.
TODAY = date(2026, 11, 2)          # понеділок
BOOKING_HORIZON_DAYS = 30          # онлайн-запис відкрито на 30 днів наперед

# Вигадана адреса: домен .example не існує, запити обслуговує навчальна імітація clinic_api.py.
CLINIC_BASE_URL = "https://clinic.lapka.example/v1"

# Межа пошуку .env угору: корінь репозиторію позначає тека .git або файл AGENTS.md.
REPO_MARKERS = (".git", "AGENTS.md")


def find_env_file(start: Path | None = None) -> Path | None:
    """Шукає .env: спершу в теці проєкту, далі в батьківських теках до кореня репозиторію.

    Якщо проєкт скопійовано окремо і жодного кореня репозиторію вище немає,
    перевіряється лише власна тека проєкту: чужі .env вище по диску не підхоплюються.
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
    """Підхоплює змінні з найближчого .env (див. find_env_file).

    Уже задані змінні середовища не перезаписуються. Повертає шлях до знайденого файлу
    або None; вміст ключів ніде не друкується.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return None
    env_file = find_env_file(start)
    if env_file is not None:
        load_dotenv(env_file, override=False)
    return env_file
