"""Шляхи, назви моделей і дата, від якої залежать фільтри чинності."""

from __future__ import annotations

from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DOCS_DIR = DATA_DIR / "docs"
EVAL_DIR = DATA_DIR / "eval"
QDRANT_PATH = DATA_DIR / "qdrant"
MEMORY_PATH = DATA_DIR / "memory.sqlite"
RESULTS_DIR = DATA_DIR / "results"

COLLECTION = "campus"
EMBEDDING_MODEL = "intfloat/multilingual-e5-small"
# Легша модель повторного ранжування для ноутбуків з 8 ГБ (≈ 470 МБ, LECTURE_PRACTICE_GUIDE.md, «Додатково»).
LIGHT_RERANKER_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"          # ≈ 2,3 ГБ; легший варіант: RERANKER_MODEL = LIGHT_RERANKER_MODEL

# Еталонний набір рахуємо на фіксовану дату, щоб результати не змінювалися з календарем.
EVAL_TODAY = date(2025, 10, 15)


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
    """Підхоплює змінні з найближчого .env (див. find_env_file), якщо встановлено python-dotenv.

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
