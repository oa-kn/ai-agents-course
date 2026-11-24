"""Діагностика середовища: `python -m campus_rag.check` (LECTURE_PRACTICE_GUIDE.md, крок 8).

Перевіряє по черзі: Python і бібліотеки → дані курсу → моделі в кеші → індекс → ключ моделі
генерації. Нічого не завантажує й не викликає платних API. Ключ ніколи не друкується.
  --live    додатково один мінімальний запит до моделі генерації (витрачає один виклик ліміту)
Код виходу 0 — усе готово; 1 — є помилки, які треба виправити до запуску практики.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from pathlib import Path

from .config import (DATA_DIR, EMBEDDING_MODEL, LIGHT_RERANKER_MODEL, QDRANT_PATH,
                     RERANKER_MODEL, find_env_file, load_env)

OK, WARN, FAIL = "OK ", "!  ", "ПОМИЛКА"
COURSE_PYTHON = (3, 14, 7)              # єдина версія Python курсу (.python-version)
PACKAGES = [  # (імпорт, назва пакета pip, для чого)
    ("numpy", "numpy", "вектори"),
    ("sentence_transformers", "sentence-transformers", "моделі векторів і повторного ранжування"),
    ("torch", "torch", "обчислення моделей"),
    ("rank_bm25", "rank-bm25", "ключовий пошук BM25"),
    ("qdrant_client", "qdrant-client", "сховище векторів Qdrant"),
    ("openai", "openai", "модель генерації"),
    ("pydantic", "pydantic", "схема відповіді"),
    ("dotenv", "python-dotenv", "файл .env"),
    ("tiktoken", "tiktoken", "підрахунок token"),
    ("fastapi", "fastapi", "сервіс /ask"),
    ("uvicorn", "uvicorn", "запуск сервісу"),
    ("pytest", "pytest", "тести"),
    ("jupyterlab", "jupyterlab", "додаткове інтерактивне середовище"),
    ("matplotlib", "matplotlib", "графіки"),
]


class Report:
    def __init__(self) -> None:
        self.failures = 0
        self.warnings = 0

    def line(self, status: str, what: str, hint: str = "") -> None:
        if status == FAIL:
            self.failures += 1
        elif status == WARN:
            self.warnings += 1
        print(f"  [{status}] {what}" + (f"\n            → {hint}" if hint else ""))


def section(title: str) -> None:
    print(f"\n{title}")


def check_python(r: Report) -> None:
    section("1. Python і бібліотеки")
    v = sys.version_info
    found = f"Python {v.major}.{v.minor}.{v.micro} ({sys.executable})"
    if (v.major, v.minor, v.micro) == COURSE_PYTHON:
        r.line(OK, found)
    elif (v.major, v.minor) == COURSE_PYTHON[:2]:
        r.line(WARN, f"{found} — версія курсу 3.14.7",
               "Видаліть .venv і створіть знову: uv venv --python 3.14.7 .venv (LECTURE_PRACTICE_GUIDE.md, кроки 3–4)")
    else:
        r.line(FAIL, f"{found} — версія курсу 3.14.7",
               "Видаліть .venv і створіть знову: uv venv --python 3.14.7 .venv (LECTURE_PRACTICE_GUIDE.md, кроки 2–4)")
    if sys.prefix == sys.base_prefix:
        r.line(WARN, "запущено не з віртуального середовища .venv",
               "Запускайте .venv\\Scripts\\python -m campus_rag.check (Windows) або .venv/bin/python -m campus_rag.check")
    from importlib.metadata import PackageNotFoundError, version
    for module, dist, purpose in PACKAGES:
        try:
            importlib.import_module(module)
            try:
                ver = version(dist)
            except PackageNotFoundError:
                ver = "?"
            r.line(OK, f"{dist} {ver} — {purpose}")
        except Exception as err:                       # ImportError або збій під час імпорту
            r.line(FAIL, f"{dist} — {purpose}: {type(err).__name__}",
                   "uv pip install -r requirements.txt -c constraints.txt (LECTURE_PRACTICE_GUIDE.md, крок 4)")


def check_data(r: Report) -> None:
    section("2. Дані курсу")
    from .corpus import load_chunks, load_documents, load_questions
    try:
        docs, chunks, questions = load_documents(), load_chunks("headings"), load_questions()
        scored = sum(bool(q.relevant) for q in questions)
        r.line(OK, f"{len(docs)} документів, {len(chunks)} фрагментів, {len(questions)} питань "
                   f"(для пошукових метрик — {scored})")
    except Exception as err:
        r.line(FAIL, f"корпус не читається: {err}", "Перевірте, що папка data/ скопійована повністю")


def _cached(repo_id: str) -> Path | None:
    """Шукає модель у кеші Hugging Face (HF_HOME) і, для старих копій курсу, у data/models."""
    folder = "models--" + repo_id.replace("/", "--")
    hf_home = Path(os.getenv("HF_HOME") or Path.home() / ".cache" / "huggingface")
    bases = [DATA_DIR / "models", hf_home / "hub"]
    if os.getenv("HF_HUB_CACHE"):
        bases.append(Path(os.environ["HF_HUB_CACHE"]))
    for base in bases:
        snapshots = base / folder / "snapshots"
        if snapshots.is_dir() and any(snapshots.iterdir()):
            return base / folder
    return None


def check_models(r: Report) -> None:
    section("3. Моделі (без завантаження)")
    found = _cached(EMBEDDING_MODEL)
    if found:
        r.line(OK, f"{EMBEDDING_MODEL} — {found}")
    else:
        r.line(FAIL, f"{EMBEDDING_MODEL} не завантажена", "python -m campus_rag.download (LECTURE_PRACTICE_GUIDE.md, крок 6)")
    r.line(OK, f"HF_TOKEN {'задано (значення не показується)' if os.getenv('HF_TOKEN') else 'не задано — необов’язково, лише вищі ліміти Hugging Face (LECTURE_PRACTICE_GUIDE.md, крок 6)'}")
    rerank = _cached(RERANKER_MODEL) or _cached(LIGHT_RERANKER_MODEL)
    if rerank:
        r.line(OK, f"модель повторного ранжування — {rerank}")
    elif os.getenv("CAMPUS_NO_RERANK") == "1":
        r.line(OK, "повторне ранжування вимкнено (CAMPUS_NO_RERANK=1): полегшений режим, без v4")
    else:
        r.line(WARN, "модель повторного ранжування не завантажена",
               "python -m campus_rag.download (LECTURE_PRACTICE_GUIDE.md, крок 6) або CAMPUS_NO_RERANK=1 у .env (розділ 0.6)")


def check_index(r: Report) -> None:
    section("4. Індекс")
    meta = QDRANT_PATH / "campus_meta.json"
    if not meta.exists():
        r.line(FAIL, f"індекс не побудовано ({QDRANT_PATH})", "python -m campus_rag.index")
        return
    info = json.loads(meta.read_text(encoding="utf-8"))
    if not str(info.get("embedding_model", "")).startswith(EMBEDDING_MODEL):
        r.line(FAIL, f"індекс побудовано моделлю {info.get('embedding_model')}",
               "Потрібна переіндексація: python -m campus_rag.index")
    else:
        r.line(OK, f"{info['chunks']} фрагментів, {info['dim']} вимірів, модель {info['embedding_model']}")
    try:
        from qdrant_client import QdrantClient
        client = QdrantClient(path=str(QDRANT_PATH))
        n = client.count("campus", exact=True).count
        client.close()
        status = OK if n == info["chunks"] else FAIL
        r.line(status, f"у колекції {n} точок",
               "" if status == OK else "Кількість не збігається з метаданими: python -m campus_rag.index")
    except Exception as err:
        r.line(WARN, f"колекцію не вдалося відкрити: {type(err).__name__}",
               "Папку data/qdrant може тримати інший процес (інша команда або сервіс): закрийте його й повторіть")


def check_llm(r: Report, live: bool) -> None:
    section("5. Модель генерації")
    from . import llm
    env_file = find_env_file()
    r.line(OK if env_file else WARN, f".env: {env_file or 'не знайдено'}",
           "" if env_file else "Скопіюйте .env.example у .env і вставте ключ (LECTURE_PRACTICE_GUIDE.md, крок 5)")
    try:
        route = llm.route()
    except ValueError as err:
        r.line(FAIL, str(err), "У .env: LLM_PROVIDER=openrouter або LLM_PROVIDER=openai")
        return
    r.line(OK, f"маршрут: {route.describe()}")
    if llm.has_key():
        r.line(OK, f"{route.key_name} задано (значення не показується)")
    else:
        r.line(WARN, f"{route.key_name} не задано",
               "Без ключа працюють пошук, метрики пошуку й тести; кроки П1, П3, П4 з моделлю генерації та /ask потребують ключа")
        return
    if live:
        try:
            result = llm.chat([{"role": "user", "content": "Відповідай одним словом: так"}], retries=0)
            r.line(OK, f"живий запит: відповідь отримано за {result.seconds:.1f} с ({result.model or route.model}; "
                       f"token: {result.prompt_tokens} вхід / {result.completion_tokens} вихід)")
        except Exception as err:
            r.line(FAIL, f"живий запит не вдався: {type(err).__name__}: {str(err)[:160]}",
                   "Перевірте ключ і чи доступна безкоштовна модель (LECTURE_PRACTICE_GUIDE.md, крок 5; «Типові помилки»)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Діагностика середовища лекційного коду «Кампус»")
    parser.add_argument("--live", action="store_true", help="один мінімальний запит до моделі генерації")
    args = parser.parse_args()
    load_env()
    r = Report()
    print("Діагностика «Кампус»")
    check_python(r)
    if r.failures:
        print("\nСпершу встановіть бібліотеки; решту перевірок пропущено.")
        return 1
    check_data(r)
    check_models(r)
    check_index(r)
    check_llm(r, args.live)
    print(f"\nПідсумок: помилок {r.failures}, попереджень {r.warnings}.")
    if not r.failures:
        print("Можна запускати офлайн-тести (pytest), сервіс і запити лекційної практики.")
    return 1 if r.failures else 0


if __name__ == "__main__":
    sys.exit(main())
