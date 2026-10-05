# Contract: POST /tasks/parse

## Запит

```http
POST /tasks/parse
Content-Type: application/json

{"text": "Здати звіт з лабораторної до п'ятниці, терміново"}
```

## Відповідь: розпізнано моделлю

```http
201 Created

{"id": 1, "title": "Здати звіт з лабораторної", "due_date": "2026-10-16", "priority": "high",
 "tags": [], "parsed": true, "path": "llm", "reason": null, "needs_review": false}
```

## Відповідь: fallback на правилах

```http
201 Created

{"id": 2, "title": "Вчора треба було здати есе", "due_date": null, "priority": "medium",
 "tags": [], "parsed": false, "path": "rules_fallback", "reason": "invalid_semantics", "needs_review": true}
```

## Відповідь: некоректний текст

```http
422 Unprocessable Entity
```

Модель не викликається.

## Контракт виходу моделі

Вхід моделі: системне повідомлення з поточною датою, днем тижня й часовим поясом `Europe/Kyiv`; фраза користувача — окремим повідомленням як дані.

Вихід моделі — один JSON-об'єкт:

```json
{"title": "string", "due_date": "YYYY-MM-DD | null", "priority": "low | medium | high | null", "tags": ["string"]}
```
