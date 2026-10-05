# Tasks: Створення задачі з вільного тексту

**Input**: Design documents from `specs/001-parse-task-from-text/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/parse-task.md

**Tests**: обов'язкові (конституція, принцип VI). Тести пишуться раніше за код і мають падати до реалізації.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: можна виконувати паралельно (різні файли, без залежностей)
- **[Story]**: US1 — задача з однієї фрази; US2 — збій моделі не втрачає задачу

## Phase 1: Setup

- [ ] T001 Перевірити, що `openai` і `tzdata` (часовий пояс на Windows) є в `pyproject.toml`; нові залежності не додаються

## Phase 2: Foundational (blocking prerequisites)

- [ ] T002 [P] Створити `app/clock.py` з `get_today()` для `Europe/Kyiv`
- [ ] T003 [P] Створити в `app/parser.py` `ParseFailure` зі станом, `ModelProposal`, протокол `TaskParser` і `get_parser()`
- [ ] T004 [P] Додати `ParseRequest` (1–500 символів, не пробільний) і `ParsedTask` в `app/models.py`

**Checkpoint**: залежності `get_parser` і `get_today` існують; `uv run pytest` — наявні тести зелені.

## Phase 3: User Story 1 — Задача з однієї фрази (P1)

**Goal**: валідна фраза → `201`, `parsed: true`, задача в `GET /tasks`.

### Tests for User Story 1 (write first, must fail)

- [ ] T005 [US1] `tests/test_parse.py`: заглушка `StubParser` і фікстура з `dependency_overrides` для `get_parser` і `get_today` (2026-10-12)
- [ ] T006 [US1] `tests/test_parse.py`: AC1 — валідна фраза → `201`, `parsed: true`, `path: "llm"`, задача в `GET /tasks`
- [ ] T007 [US1] `tests/test_parse.py`: AC2 — заглушка отримує дату 2026-10-12; відсутній `priority` → `medium`
- [ ] T008 [US1] `tests/test_parse.py`: AC3 — дата в минулому, `priority` `critical`, пуста/довга назва, неіснуюча дата → `rules_fallback`, `invalid_semantics`, 1 виклик; нормалізація тегів з очікуванням зі специфікації
- [ ] T009 [US1] `tests/test_parse.py`: AC5 — порожній, пробільний, 501 символ → `422`, 0 викликів; 500 символів → `201`

### Implementation for User Story 1

- [ ] T010 [US1] `app/policy.py`: `normalize_tags()` і `validate_proposal()` за FR-004
- [ ] T011 [US1] `app/service.py`: `parse_task()` — модель → policy → `ParseOutcome`
- [ ] T012 [US1] `app/main.py`: маршрут `POST /tasks/parse` із залежностями `get_store`, `get_parser`, `get_today`

**Checkpoint**: US1 працює з заглушкою; `tests/test_tasks.py` зелений без змін (AC6).

## Phase 4: User Story 2 — Збій моделі не втрачає задачу (P1)

**Goal**: кожен збій названо; один retry для тимчасових; інакше `rules_fallback`; ніколи не `500`.

### Tests for User Story 2 (write first, must fail)

- [ ] T013 [US2] `tests/test_parse.py`: AC4 — `timeout` → успіх (2 виклики, `parsed: true`); `rate_limited` двічі → `rules_fallback`, `reason: "rate_limited"`
- [ ] T014 [US2] `tests/test_parse.py`: AC4 — `provider_unavailable`, `invalid_structure`, `incomplete`, `refused` → `rules_fallback` без retry; непередбачений виняток → `201`, не `500`
- [ ] T015 [US2] `tests/test_parse.py`: FR-008 — fallback бере лише текст, `#хештеги`, явну ISO-дату не в минулому, `medium`
- [ ] T016 [P] [US2] `tests/test_llm_parser.py`: підставний клієнт — назви станів для `APITimeoutError`, `RateLimitError`, `5xx`, `401`, з'єднання, не-JSON, `length`, `refusal`, відсутній ключ

### Implementation for User Story 2

- [ ] T017 [US2] `app/fallback.py`: `rules_fallback()` за FR-008
- [ ] T018 [US2] `app/service.py`: retry лише для `timeout`/`rate_limited`, максимум 2 спроби; інакше `rules_fallback` з `reason`
- [ ] T019 [US2] `app/parser.py`: `LLMParser.from_env()` (OpenAI / OpenRouter, `timeout=20.0`, `max_retries=0`) і `propose()` з відображенням винятків SDK на стани

**Checkpoint**: усі тести зелені без `.env`.

## Phase 5: Polish & Verification

- [ ] T020 Переглянути diff: наявні ендпоінти й `tests/test_tasks.py` не змінено; ключів немає в коді й тестах (AC6, AC7)
- [ ] T021 Запустити `uv run pytest` без `.env` (AC7)
- [ ] T022 Запустити `uv run python evals/run_eval.py --provider openai --save` і `--provider openrouter --save`, записати обидва результати (AC8) — виконує розробник

## Dependencies & Execution Order

- Phase 1 → Phase 2 → US1 і US2; у межах історії тести раніше за код.
- T010 блокує T011; T011 блокує T012 і T018; T017 блокує T018.
- Задачі з [P] у межах однієї фази можна виконувати паралельно: T002–T004 і T016 змінюють різні файли. Тести T005–T015 пишуться в один файл `tests/test_parse.py` і залежать від фікстури T005, тому виконуються послідовно.

## Traceability

| AC | Задачі |
|---|---|
| AC1 | T006, T012 |
| AC2 | T002, T007 |
| AC3 | T008, T010 |
| AC4 | T013, T014, T016, T018, T019 |
| AC5 | T004, T009 |
| AC6 | T020 |
| AC7 | T016, T021 |
| AC8 | T022 |
