# Implementation Plan: Створення задачі з вільного тексту

**Branch**: `001-parse-task-from-text` | **Date**: 2026-09-23 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/001-parse-task-from-text/spec.md`

## Summary

Новий ендпоінт `POST /tasks/parse` передає фразу й поточну дату мовній моделі, перевіряє її пропозицію правилами застосунку й зберігає задачу. Тимчасові збої (`timeout`, `rate_limited`) повторюються один раз; усі інші збої та вичерпаний повтор ведуть до детермінованого `rules_fallback`. Модель і дата — залежності FastAPI, тому тести підміняють їх через `app.dependency_overrides` і не звертаються до мережі.

## Technical Context

**Language/Version**: Python 3.14.7
**Primary Dependencies**: FastAPI, Pydantic v2, `openai` SDK (OpenAI напряму або OpenRouter через OpenAI-сумісний клієнт), `tzdata` (часовий пояс на Windows)
**Storage**: наявне in-memory сховище з JSON-файлом (`app/storage.py`), без змін
**Testing**: `pytest` + `fastapi.testclient.TestClient`, заглушка моделі через `app.dependency_overrides`
**Target Platform**: локальний сервіс `uvicorn`
**Project Type**: single project (web service)
**Performance Goals**: один запит — не більше двох викликів моделі; `timeout` клієнта 20 с
**Constraints**: без мережі й ключа в тестах; ключі лише в `.env`; наявні ендпоінти не змінюються
**Scale/Scope**: один ендпоінт, 8 eval-фраз

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип | Як план його виконує | Статус |
|---|---|---|
| I. Тести без мережі й ключів | `get_parser` — залежність; тести ставлять заглушку через `dependency_overrides`; тест `LLMParser` отримує підставний клієнт | PASS |
| II. Модель пропонує, застосунок вирішує | `ModelProposal` (структура) → `validate_proposal` (правила полів) → лише потім `store.add` | PASS |
| III. Дату дає застосунок | залежність `get_today` (`Europe/Kyiv`); дата передається в `propose(text, today)` і в prompt | PASS |
| IV. Секрети лише в `.env` | ключ читається з середовища в `LLMParser.from_env`; не логуються й не потрапляють у відповіді | PASS |
| V. Малі зміни | нові модулі поруч із наявними; `main.py` отримує лише новий маршрут; `tests/test_tasks.py` не змінюється | PASS |
| VI. Кожен критерій має evidence | таблиця AC → тести в `tasks.md`; очікування в тестах записано зі специфікації | PASS |

## Project Structure

### Documentation (this feature)

```text
specs/001-parse-task-from-text/
├── spec.md
├── plan.md              # цей файл
├── research.md          # рішення й альтернативи
├── data-model.md        # моделі та стани
├── quickstart.md        # як перевірити функцію
├── contracts/
│   └── parse-task.md    # HTTP-контракт і контракт виходу моделі
└── tasks.md             # створює /speckit.tasks
```

### Source Code (repository root)

```text
app/
├── main.py        # + маршрут POST /tasks/parse
├── models.py      # + ParseRequest, ParsedTask
├── clock.py       # новий: get_today() — Europe/Kyiv
├── parser.py      # новий: ParseFailure, ModelProposal, LLMParser, get_parser()
├── policy.py      # новий: validate_proposal(), normalize_tags()
├── fallback.py    # новий: rules_fallback()
├── service.py     # новий: parse_task() — retry і вибір шляху
└── storage.py     # без змін
tests/
├── conftest.py        # без змін
├── test_tasks.py      # без змін (регресія, AC6)
├── test_parse.py      # новий: ендпоінт із заглушкою моделі
└── test_llm_parser.py # новий: назви збоїв провайдера з підставним клієнтом
evals/
├── cases.json     # наявний: 8 фраз, очікування
└── run_eval.py    # наявний: використовує get_parser і get_today
```

**Structure Decision**: один проєкт; кожен новий модуль має одну відповідальність, щоб retry, правила й fallback тестувалися окремо.

## Complexity Tracking

Порушень конституції немає.
