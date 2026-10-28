# Лабораторна робота №1: Від перевірки ідеї в notebook до перевіреного AI-сервісу

**Предметна область:** Каталог настільних ігор клубу (Варіант №1)  
**Гілка розробки:** `lab1-sdd-service`

---

## 1. Вибір задачі та предметна область

Сервіс призначений для ведення каталогу настільних ігор клубу. Кожна картка гри у сховищі описується структурованою схемою з **4 змістових полів** та серверного ідентифікатора:
- `id` (`str`, UUID4) — унікальний ідентифікатор запису (призначається виключно сервером);
- `title` (`str`, 1..100 символів) — назва настільної гри;
- `players_min` (`int`, $1 \le players\_min \le players\_max$) — мінімальна кількість гравців;
- `players_max` (`int`, $players\_min \le players\_max \le 20$) — максимальна кількість гравців;
- `duration_minutes` (`int`, $5 \le duration\_minutes \le 600$) — орієнтовна тривалість партії у хвилинах.

**Чому ця операція корисна та де проходить межа автоматизації:**
Адміністратори та учасники клубу часто додають ігри короткими повідомленнями у вільному форматі (наприклад, *«Вчора грали в Монополія, зібралось від 2 до 4 людей, сиділи десь 120 хвилин»*). Базовий парсер на регулярних виразах (`baseline_rule_parser`) добре справляється зі стандартними шаблонами (*«3-4 гравців, 75 хвилин»*), але втрачає точність при витягненні назви гри з розмовних речень. Водночас **LLM ніколи не отримує прямого доступу до сховища**: модель лише формує структуровану пропозицію (`AIProposal`), а рішення про збереження приймає детермінований код сервісу після перевірки повноти та змістових правил.

---

## 2. Зв’язок із попередніми темами курсу

1. **Вибір AI-рішення (Тема 1):** Порівняння на 10 фіксованих синтетичних випадках у [`notebooks/01_experiment.ipynb`](notebooks/01_experiment.ipynb) показало, що правила на регулярних виразах дають **8/10** через складність виділення назви у вільних перефразуваннях. LLM допомагає структурувати природний текст, проте потребує чіткої інструкції не вигадувати відсутні значення (`PROMPT_V2`).
2. **LLM як програмний компонент (Тема 2):** Навіть синтаксично валідний JSON від моделі (`{"title": "Тест", "players_min": 5, "players_max": 2, "duration_minutes": 40}`) може порушувати інваріанти предметної області. Тому в сервісі розділено:
   - перевірку структури (`AIProposal`),
   - перевірку повноти (`None` у будь-якому полі $\rightarrow$ HTTP `422` зі статусом `clarification_needed`),
   - змістову валідацію (`BoardGameCreate` з `@model_validator` $\rightarrow$ HTTP `422` при `players_min > players_max` або `duration_minutes > 600`),
   - обробку недоступності моделі (`AIProviderUnavailableError` $\rightarrow$ HTTP `503` без впливу на ручний маршрут `POST /records`).
3. **Розробка на основі специфікацій — SDD (Тема 3):** Усі три функції (`GET /records`, `POST /records`, `POST /records/from-text`), критерії приймання `AC-1..AC-7` та матриця верифікації були зафіксовані у Git (`specs/constitution.md`, `specs/spec.md`, `CHANGE-SPEC.md`, `specs/clarify.md`, `specs/plan.md`, `specs/tasks.md`) **до появи першого рядка коду в `lab1/app/`**.

---

## 3. Інструкція з відтворення (Reproducibility Guide)

Усі команди виконуються з **кореня репозиторію** (`ai-agents-course`).

### 3.1. Підготовка середовища
```bash
python3 -m venv .venv
.venv/bin/pip install fastapi uvicorn pydantic pytest httpx jupyter nbconvert
```

### 3.2. Відтворення Частини 1 (Дослід у першому notebook)
Перший notebook не потребує запущеного сервера:
```bash
.venv/bin/jupyter nbconvert --to notebook --execute --inplace lab1/notebooks/01_experiment.ipynb
```

### 3.3. Запуск автоматичних тестів сервісу (`pytest`)
Тести автоматично використовують тимчасове ізольоване сховище через фікстуру `tmp_path`:
```bash
PYTHONPATH=lab1 .venv/bin/pytest lab1/tests/ -v
```

### 3.4. Запуск HTTP-сервісу та перевірка другим notebook (`02_api_verification.ipynb`)
1. Підготуйте чисте тестове сховище та запустіть сервер на порту `8000` в окремому терміналі:
   ```bash
   rm -f lab1/data/verify_storage.json
   STORAGE_PATH=lab1/data/verify_storage.json PYTHONPATH=lab1 .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
2. У другому терміналі виконайте клієнтський notebook зверху вниз:
   ```bash
   .venv/bin/jupyter nbconvert --to notebook --execute --inplace lab1/notebooks/02_api_verification.ipynb
   ```
3. Після завершення перевірки зупиніть сервер (`Ctrl+C`) та видаліть тимчасовий файл тестового сховища:
   ```bash
   rm -f lab1/data/verify_storage.json
   ```

> **Примітка щодо керування режимами AI-компонента:** Конфігурація у [`app/config.py`](app/config.py) підтримує змінні середовища `STORAGE_PATH`, `AI_PROVIDER` (`mock` | `live`) та `MOCK_SCENARIO` (`valid` | `incomplete` | `invalid_structure` | `invalid_semantics` | `error`). У режимі `AI_PROVIDER=mock` адаптер [`AIService.get_proposal`](app/ai_service.py) також детерміновано розпізнає синтетичні тригери сценаріїв для наскрізного проходу всіх негативних тестів без обходу валідації чи збереження даних.

---

## 4. Хронологія SDD та навігаційна таблиця артефактів

Розробка виконана у 5 послідовних змістових станах Git:

| Фаза SDD | Файл / Розділ | Коміт (історична версія) | Що студент перевірив або вирішив |
|---|---|---|---|
| **1. Дослід (`experiment`)** | [`lab1/notebooks/01_experiment.ipynb`](notebooks/01_experiment.ipynb) | `c7e8715` (`feat(exp)`) | Сформовано 10 синтетичних випадків; перевірено базовий парсер на правилах та визначено потребу у змістовій валідації (`players_min <= players_max`, `duration <= 600`) і вимозі `null` для пропущених полів. |
| **2. Правила та Специфікація (`constitution` & `specify`)** | [`lab1/specs/constitution.md`](specs/constitution.md), [`lab1/specs/spec.md`](specs/spec.md), [`lab1/CHANGE-SPEC.md`](CHANGE-SPEC.md) | `9975849` (`docs(spec)`) | Зафіксовано контракт усіх 3 ендпоінтів (`GET /records`, `POST /records`, `POST /records/from-text`), критерії `AC-1..AC-7`, коди `200/201/422/503` та матрицю верифікації до написання коду. |
| **3. Уточнення, План і Задачі (`clarify`, `plan`, `tasks`)** | [`lab1/specs/clarify.md`](specs/clarify.md), [`lab1/specs/plan.md`](specs/plan.md), [`lab1/specs/tasks.md`](specs/tasks.md) | `a752be8` (`docs(plan)`) | Прийнято рішення повертати HTTP `422` зі статусом `clarification_needed` без значень за замовчуванням при неповних даних, HTTP `503` при збої AI та захищати JSON-файл через `threading.Lock`. |
| **4. Реалізація та автотести (`implement`)** | [`lab1/app/`](app/), [`lab1/tests/test_manual.py`](tests/test_manual.py), [`lab1/tests/test_ai_flow.py`](tests/test_ai_flow.py) | `4205b01` (`feat(app)`) | Реалізовано FastAPI-сервіс, Pydantic-валідатори та 7 модульних тестів `pytest` для всіх критеріїв `AC-1..AC-7`. |
| **5. Незалежна зовнішня перевірка та звірка (`e2e` & `converge`)** | [`lab1/notebooks/02_api_verification.ipynb`](notebooks/02_api_verification.ipynb), [`lab1/app/storage.py`](app/storage.py), [`lab1/app/main.py`](app/main.py), [`lab1/README.md`](README.md) | Фінальний коміт `test(e2e)` (`HEAD`) | Виконано зовнішню HTTP-верифікацію через `urllib.request`, виявлено та виправлено шаблонні поля у клієнтському ноутбуці, винесено `_lock = threading.Lock()` на рівень класу `JSONStorage` та усунено `DeprecationWarning` для HTTP 422. |

---

## 5. Результати першого notebook (`01_experiment.ipynb`)

У [`notebooks/01_experiment.ipynb`](notebooks/01_experiment.ipynb) проведено порівняння регулярних виразів (`baseline_rule_parser`) та двох версій інструкції моделі (`PROMPT_V1` без заборони додумувати поля vs `PROMPT_V2` з обов'язковим `null` для відсутніх даних) у поєднанні з детермінованим валідатором `validate_proposal`:

| ID | Тип випадку | Очікування | Правила (Regex) | Prompt V1 + Валідатор | Prompt V2 + Валідатор | Жива LLM |
|---:|---|---|---|---|---|---|
| 1 | `standard` | Картка (`Катан`, 3–4, 75 хв) | PASSED | PASSED | PASSED | `not_run` |
| 2 | `standard` | Картка (`Каркасон`, 2–5, 45 хв) | FAILED (назва) | PASSED | PASSED | `not_run` |
| 3 | `standard` | Картка (`Діксіт`, 3–6, 30 хв) | FAILED (назва) | PASSED | PASSED | `not_run` |
| 4 | `conversational` | Картка (`Монополія`, 2–4, 120 хв) | PASSED | PASSED | PASSED | `not_run` |
| 5 | `conversational` | Картка (`7 Чудес Дуель`, 2–2, 30 хв) | PASSED | PASSED | PASSED | `not_run` |
| 6 | `incomplete_players` | Відмова / Уточнення | PASSED | FAILED (вигадано гравців) | PASSED | `not_run` |
| 7 | `incomplete_duration` | Відмова / Уточнення | PASSED | FAILED (вигадано час) | PASSED | `not_run` |
| 8 | `contradictory_players` | Відмова (`players_min > players_max`) | PASSED | PASSED (відхилено валідатором) | PASSED (відхилено валідатором) | `not_run` |
| 9 | `edge_solo` | Картка (`Пасьянс`, 1–1, 15 хв) | PASSED | PASSED | PASSED | `not_run` |
| 10 | `edge_duration_limit` | Відмова (`duration > 600`) | PASSED | PASSED (відхилено валідатором) | PASSED (відхилено валідатором) | `not_run` |

* **Підсумок:** Правила = `8/10`, Prompt V1 = `8/10`, **Prompt V2 + детермінований валідатор = `10/10`**.

---

## 6. Автоматичні тести сервісу (`pytest`) та виявлені під час перевірки виправлення

Команда запуску:
```bash
PYTHONPATH=lab1 .venv/bin/pytest lab1/tests/ -v
```
Результат виконання: **`7 passed in 0.30s` (0 warnings)**.

### Матриця покриття та результати верифікації (`CHANGE-SPEC.md`)

| Критерій | Опис вимоги | Автотест (`pytest`) | Сценарій у `02_api_verification.ipynb` | Фактичний результат |
|---|---|---|---|---|
| **AC-1** | Перегляд списку ігор | `test_get_records_empty_and_populated` | «Список і початковий стан» | `PASSED` (HTTP 200, JSON-масив) |
| **AC-2** | Ручне створення валідного запису | `test_create_record_manual_valid` | «Ручне створення» | `PASSED` (HTTP 201, унікальний `id`, `+1` запис) |
| **AC-3** | Відхилення хибного ручного входу | `test_create_record_manual_invalid` | «Хибний ручний вхід» | `PASSED` (HTTP 422, `snapshot` без змін) |
| **AC-4** | Створення запису з коректного тексту (AI) | `test_ai_create_valid` | «Коректна AI-пропозиція» | `PASSED` (HTTP 201, `+1` запис, поля збігаються) |
| **AC-5** | Обробка неповного тексту | `test_ai_create_incomplete` | «Неповний або неоднозначний текст» | `PASSED` (HTTP 422 `clarification_needed`, без змін) |
| **AC-6** | Відхилення структурно та змістовно хибної пропозиції | `test_ai_create_invalid_proposal` | «Структурно хибна пропозиція» та «Змістовно хибна пропозиція» | `PASSED` (HTTP 422 в обох випадках, без змін у сховищі) |
| **AC-7** | Збій AI та працездатність ручного шляху | `test_ai_provider_failure_fallback` | «Збій моделі й незалежний ручний шлях» | `PASSED` (HTTP 503 на AI; далі HTTP 201 вручну) |

### Чутливість перевірки, знайдена проблема та її виправлення (`converge`)
1. **Чутливість зовнішньої перевірки:** Під час першого запуску стартового шаблону `02_api_verification.ipynb` клітинка «Ручне створення» надсилала шаблонні поля `{"name": "Навчальний запис", "quantity": 1, "category": "навчальна"}` замість контракту `BoardGameCreate`. Сервер відхилив запит із кодом `HTTP 422`, а функція `run_check` зафіксувала `failed` (`AssertionError: Очікували HTTP 201, отримали 422`). Після заміни полів на контракт зі специфікації (`title`, `players_min`, `players_max`, `duration_minutes`) та видалення дубльованих шаблонних клітинок перевірка пройшла зі статусом `passed`.
2. **Інженерне виправлення коду сервісу під час незалежного аудиту:**
   - У [`app/storage.py`](app/storage.py) атрибут `_lock = threading.Lock()` перенесено з `__init__` на рівень класу `JSONStorage`, щоб блокування потокобезпечно працювало між різними екземплярами `JSONStorage`, які створюються у `get_storage()`.
   - У [`app/main.py`](app/main.py) застарілу константу `HTTP_422_UNPROCESSABLE_ENTITY` замінено на `HTTP_422_UNPROCESSABLE_CONTENT` та додано структуроване поле `"status": "clarification_needed" | "validation_failed"` у тіло відповіді помилки відповідно до [`specs/clarify.md`](specs/clarify.md).

---

## 7. Результати другого notebook (`02_api_verification.ipynb`)

Зовнішня перевірка виконувалася через стандартний `urllib.request` проти запущеного процесу `uvicorn` на `http://127.0.0.1:8000` з окремим файлом сховища:

| Критерій | Сценарій | Джерело AI | Очікування | Статус | Спостереження та зміна записів |
|---|---|---|---|---|---|
| `AC-1` | Список і початковий стан | не застосовується | HTTP 200, JSON-масив | **passed** | HTTP 200, отримано масив (0 записів) |
| `AC-2` | Ручне створення | не застосовується | HTTP 201, +1 запис у сховищі | **passed** | HTTP 201, створено `Каркасон`, записів: 0 → 1 |
| `AC-3` | Хибний ручний вхід | не застосовується | HTTP 422, 0 нових записів | **passed** | HTTP 422, стан сховища незмінний (1 запис) |
| `AC-4` | Коректна AI-пропозиція | підготовлена відповідь (mock) | HTTP 201, +1 запис у сховищі | **passed** | HTTP 201, створено `Катан`, записів: 1 → 2 |
| `AC-5` | Неповний або неоднозначний текст | підготовлена відповідь (mock) | HTTP 422 (уточнення), 0 нових записів | **passed** | HTTP 422 (`clarification_needed`), записів без змін (2) |
| `AC-6` | Структурно хибна пропозиція | підготовлена відповідь (mock) | HTTP 422, 0 нових записів | **passed** | HTTP 422 (`structural failure`), записів без змін (2) |
| `AC-6` | Змістовно хибна пропозиція | підготовлена відповідь (mock) | HTTP 422, 0 нових записів | **passed** | HTTP 422 (`semantic failure`), записів без змін (2) |
| `AC-7` | Збій моделі й незалежний ручний шлях | імітований збій (mock error) | HTTP 503 на AI, далі HTTP 201 вручну | **passed** | HTTP 503 на AI (без змін), далі HTTP 201 на `POST /records` (2 → 3) |
| `AC-4 (Live)` | Жива інтеграція через сервіс | реальна модель (не налаштовано) | HTTP 201 або чесний `not_run` | **not_run** | Зовнішній LLM-провайдер не підключений локально; детермінований контракт сервісу перевірено на підготовлених відповідях |

**Підсумок виконання:** `passed: 8`, `failed: 0`, `not_run: 1`.

---

## 8. Висновок

1. **Що підтвердив дослід (`01_experiment.ipynb`):** Правила ефективні для витягнення чисел зі стандартних фраз, а LLM допомагає виділяти сутності з вільного тексту за умови явної заборони вигадувати пропущені значення (`PROMPT_V2`). Проте фінальний захист цілісності даних завжди лежить на детермінованому валідаторі.
2. **Що перевірили внутрішні тести (`pytest`):** Модульні тести підтвердили дотримання всіх критеріїв `AC-1..AC-7`, валідацію Pydantic (`players_min <= players_max`, `5 <= duration_minutes <= 600`) та ізоляцію сховища.
3. **Що підтвердив зовнішній клієнт (`02_api_verification.ipynb`):** Окремо запущений HTTP-сервер коректно обслуговує мережеві запити, повертає валідний JSON за контрактом, зберігає цілісність усіх попередніх записів (`snapshot(get_records()) == before`) при будь-яких структурних чи семантичних помилках і забезпечує безвідмовну роботу ручного маршруту `POST /records` навіть під час повного збою AI-провайдера (`HTTP 503`).
