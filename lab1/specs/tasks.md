# Задачі реалізації сервісу (Tasks)

- [x] **Task 1: Конфігурація та моделі Pydantic**
  - Створити `app/config.py` (підтримка STORAGE_PATH, AI_PROVIDER, MOCK_SCENARIO).
  - Створити `app/models.py` з валідатором @model_validator, що перевіряє players_min <= players_max та тривалість (5..600).
  - *Привʼязка до критеріїв: AC-2, AC-3, AC-6.*

- [x] **Task 2: Ізольоване сховище даних**
  - Створити `app/storage.py` з методами list_all() та add(record).
  - Забезпечити збереження в JSON та унікальність ID.
  - *Привʼязка до критеріїв: AC-1, AC-2.*

- [x] **Task 3: AI-адаптер та шар валідації**
  - Створити `app/ai_service.py`.
  - Реалізувати Mock-режим зі сценаріями: valid, invalid_structure, invalid_semantics, incomplete, error.
  - Реалізувати валідацію пропозиції перед передачею в базу.
  - *Привʼязка до критеріїв: AC-4, AC-5, AC-6, AC-7.*

- [x] **Task 4: FastAPI маршрути та коди HTTP**
  - Створити `app/main.py` з маршрутами GET /records, POST /records, POST /records/from-text.
  - Налаштувати коди 200, 201, 422, 503.
  - *Привʼязка до критеріїв: всі AC-1..AC-7.*

- [x] **Task 5: Набір автоматичних тестів pytest**
  - Створити `tests/test_manual.py` (AC-1, AC-2, AC-3).
  - Створити `tests/test_ai_flow.py` (AC-4, AC-5, AC-6, AC-7).
