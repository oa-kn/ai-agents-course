# Research: Створення задачі з вільного тексту

## 1. Де виконується retry

- **Decision**: єдиний retry для `timeout` і `rate_limited` виконує `app/service.py`; SDK створюється з `max_retries=0` і `timeout=20.0`.
- **Rationale**: вбудований retry SDK повторює також `5xx` і помилки з'єднання, а специфікація забороняє повтор для `provider_unavailable`. Retry в коді застосунку перевіряється тестом із заглушкою (AC4) без мережі.
- **Alternatives considered**: `max_retries=1` у SDK — простіше, але повторює стани, які не можна повторювати, і його не видно в тестах із заглушкою.

## 2. Як отримати структурований вихід

- **Decision**: `response_format={"type": "json_object"}` + опис полів у системному повідомленні + перевірка структури `ModelProposal` (Pydantic).
- **Rationale**: режим JSON-об'єкта підтримують обидва маршрути (OpenAI й OpenRouter). Структуру однаково перевіряє застосунок.
- **Alternatives considered**: `json_schema` зі `strict` — надійніша структура, але не кожна модель OpenRouter її підтримує; можна ввімкнути після перевірки моделі.

## 3. Структура проти змісту

- **Decision**: два рівні перевірки: `ModelProposal` (типи й наявність полів → `invalid_structure`) і `validate_proposal` (правила полів → `invalid_semantics`).
- **Rationale**: різні стани мають різну реакцію й різний `reason`, який бачить користувач.

## 4. Звідки дата

- **Decision**: залежність `get_today()` повертає дату в `Europe/Kyiv`; `zoneinfo` + пакет `tzdata` для Windows.
- **Rationale**: тести й eval підміняють дату на 2026-10-12, тому відносні дати мають одну правильну відповідь.

## 5. Модель і провайдер

- **Decision**: `LLM_PROVIDER=openai` (`gpt-4o-mini`) або `openrouter` (`stealth/union-alpha`, `https://openrouter.ai/api/v1`); модель і endpoint записано явно в окремій гілці для кожного провайдера в `app/parser.py` (без контейнера конфігурацій).
- **Rationale**: ті самі маршрути, що й у попередніх заняттях курсу; модель видно в коді й у звіті eval.
