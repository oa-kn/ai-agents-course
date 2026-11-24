"""Діагностика середовища: `python -m campus_rag.check` (LECTURE_PRACTICE_GUIDE.md, розділ 0.2).

Перевіряє по черзі: Python і бібліотеки → дані курсу → моделі в кеші → індекс → ключ моделі
генерації → сервер MCP на заглушках (тема 5) → цикл агента на записаній відповіді (тема 6). Нічого не завантажує й не викликає платних API.
Ключ ніколи не друкується.
  --live    додатково два мінімальні запити: до моделі генерації і до моделі з tools (тема 5)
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
    ("mcp", "mcp", "протокол MCP: сервер і клієнт (тема 5)"),
    ("anyio", "anyio", "асинхронний клієнт MCP (тема 5)"),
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
               "Видаліть .venv і створіть знову: uv venv --python 3.14.7 .venv (LECTURE_PRACTICE_GUIDE.md, розділ 0.1)")
    else:
        r.line(FAIL, f"{found} — версія курсу 3.14.7",
               "Видаліть .venv і створіть знову: uv venv --python 3.14.7 .venv (LECTURE_PRACTICE_GUIDE.md, розділ 0.1)")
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
                   "uv pip install -r requirements.txt -c constraints.txt (LECTURE_PRACTICE_GUIDE.md, розділ 0.1)")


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
    if os.getenv("SENTENCE_TRANSFORMERS_HOME"):
        bases.append(Path(os.environ["SENTENCE_TRANSFORMERS_HOME"]))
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
        r.line(FAIL, f"{EMBEDDING_MODEL} не завантажена", "python -m campus_rag.download (LECTURE_PRACTICE_GUIDE.md, розділ 0.1)")
    r.line(OK, f"HF_TOKEN {'задано (значення не показується)' if os.getenv('HF_TOKEN') else 'не задано — необов’язково, лише вищі ліміти Hugging Face (LECTURE_PRACTICE_GUIDE.md, розділ 0.1)'}")
    rerank = _cached(RERANKER_MODEL) or _cached(LIGHT_RERANKER_MODEL)
    if rerank:
        r.line(OK, f"модель повторного ранжування — {rerank}")
    elif os.getenv("CAMPUS_NO_RERANK") == "1":
        r.line(OK, "повторне ранжування вимкнено (CAMPUS_NO_RERANK=1): полегшений режим, без v4")
    else:
        r.line(WARN, "модель повторного ранжування не завантажена",
               "python -m campus_rag.download (LECTURE_PRACTICE_GUIDE.md, розділ 0.1) або CAMPUS_NO_RERANK=1 у .env (LECTURE_PRACTICE_GUIDE.md, розділ 0.4)")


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
               "Папку data/qdrant може тримати інший процес (зошит або сервіс): закрийте його й повторіть")
    from .source_chat import index_root
    kn3 = index_root() / "kn-3-demo" / "campus_meta.json"
    if kn3.exists():
        r.line(OK, f"індекс практики КН-3 для вебчату — {kn3.parent}")
    else:
        r.line(WARN, "індекс практики КН-3 для вебчату ще не побудовано",
               "python -m campus_rag.index --source kn-3-demo (LECTURE_PRACTICE_GUIDE.md, розділ 1)")


def check_llm(r: Report, live: bool) -> None:
    section("5. Модель генерації")
    from . import llm
    env_file = find_env_file()
    r.line(OK if env_file else WARN, f".env: {env_file or 'не знайдено'}",
           "" if env_file else "Скопіюйте .env.example у .env і вставте ключ (LECTURE_PRACTICE_GUIDE.md, розділ 0.1)")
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
               "Без ключа працюють пошук, тести й запити без моделі; /ask, технічний чат, /tools/chat і /mcp/chat потребують ключа")
        return
    if live:
        try:
            result = llm.chat([{"role": "user", "content": "Відповідай одним словом: так"}], retries=0)
            r.line(OK, f"живий запит: відповідь отримано за {result.seconds:.1f} с ({result.model or route.model}; "
                       f"token: {result.prompt_tokens} вхід / {result.completion_tokens} вихід)")
        except Exception as err:
            r.line(FAIL, f"живий запит не вдався: {type(err).__name__}: {str(err)[:160]}",
                   "Перевірте ключ і чи доступна безкоштовна модель (LECTURE_PRACTICE_GUIDE.md, розділ 0.3; «Типові помилки»)")
            return
        check_tools_model(r)


def check_tools_model(r: Report) -> None:
    """Тема 5: модель має повернути пропозицію виклику (function_call), а не лише текст."""
    from . import llm
    from .tools import tool_descriptions
    try:
        turn = llm.chat_tools([{"role": "user", "content": "Коли подати остаточний примірник роботи на кафедру? Скористайся пошуком."}],
                              tool_descriptions(["search_rules"]), retries=0)
    except Exception as err:
        r.line(FAIL, f"запит з tools ({llm.model_name()}): {type(err).__name__}: {str(err)[:160]}",
               "Модель має підтримувати tools у Responses API (LECTURE_PRACTICE_GUIDE.md, розділ 0.3)")
        return
    if turn.tool_calls:
        c = turn.tool_calls[0]
        r.line(OK, f"запит з tools: пропозиція {c.name}({c.arguments}) за {turn.seconds:.1f} с")
    else:
        r.line(WARN, f"модель {llm.model_name()} відповіла текстом без пропозиції виклику",
               "Для практики теми 5 оберіть модель із підтримкою tools (LECTURE_PRACTICE_GUIDE.md, розділ 0.3)")


def check_mcp(r: Report) -> None:
    section("6. Сервер MCP (тема 5): підпроцес stdio на заглушках")
    import anyio

    from .mcp_client import describe, server_params
    try:
        info = anyio.run(describe, server_params(stub=True, rerank=False))
        r.line(OK, f"сервер {info['server']}, протокол {info['protocol']}, tools: {[t['name'] for t in info['tools']]}")
    except Exception as err:
        r.line(FAIL, f"сервер MCP не запустився: {type(err).__name__}: {str(err)[:160]}",
               "Перевірте встановлення mcp і запуск: python -m campus_rag.mcp_server (LECTURE_PRACTICE_GUIDE.md, «Збої і що робити»)")


def check_agent_loop(r: Report) -> None:
    section("7. Власний цикл агента (тема 6): записана відповідь моделі, без мережі")
    from .agent import ScriptedLLM, run_agent
    from .tools import Session
    try:
        state = run_agent("Привіт!", Session("S-1077"), {}, [], ScriptedLLM([], final_text="Привіт!"))
        if state.status != "answered" or state.steps != 1:
            r.line(FAIL, f"неочікуваний результат циклу: {state.status}; кроків: {state.steps}")
            return
        r.line(OK, f"цикл виконано: кінцевий стан {state.status}; кроків: {state.steps}")
    except Exception as err:
        r.line(FAIL, f"цикл агента не виконався: {type(err).__name__}: {str(err)[:160]}",
               "uv pip install -r requirements.txt -c constraints.txt (LECTURE_PRACTICE_GUIDE.md, розділ 0.1)")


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
    check_mcp(r)
    check_agent_loop(r)
    print(f"\nПідсумок: помилок {r.failures}, попереджень {r.warnings}.")
    if not r.failures:
        print("Можна запускати офлайн-тести (pytest) і кроки практики: python -m campus_rag.practice --list")
    return 1 if r.failures else 0


if __name__ == "__main__":
    sys.exit(main())
