# Data Model: Створення задачі з вільного тексту

## ParseRequest (тіло запиту)

| Поле | Тип | Правило |
|---|---|---|
| `text` | string | 1–500 символів, не з самих пробілів; інакше `422` |

## ModelProposal (вихід моделі, недовірений)

| Поле | Тип | Примітка |
|---|---|---|
| `title` | string | обов'язкове |
| `due_date` | string \| null | ще не перевірена дата |
| `priority` | string \| null | ще не перевірене значення |
| `tags` | list[string] | ще не нормалізовані |

Невідповідність структурі → `invalid_structure`.

## TaskCreate (після правил застосунку)

| Поле | Правило | Порушення |
|---|---|---|
| `title` | 1–200 символів після `strip()` | `invalid_semantics` |
| `due_date` | ISO-дата, не раніше за `today` | `invalid_semantics` |
| `priority` | `low`/`medium`/`high`; `null` → `medium` | `invalid_semantics` |
| `tags` | нижній регістр, без `#`, без порожніх і повторів, перші 5 | — (нормалізація) |

## ParsedTask (відповідь)

`Task` (`id`, `title`, `due_date`, `priority`, `tags`) + `parsed: bool`, `path: "llm" | "rules_fallback"`, `reason: string | null`, `needs_review: bool`.

## Стани збою

| Стан | Джерело | Retry |
|---|---|---|
| `timeout` | `openai.APITimeoutError` | один |
| `rate_limited` | `openai.RateLimitError` (429) | один |
| `provider_unavailable` | інші помилки API, з'єднання, немає ключа, непередбачений виняток | ні |
| `invalid_structure` | не JSON або не відповідає `ModelProposal` | ні |
| `incomplete` | `finish_reason == "length"` | ні |
| `refused` | `message.refusal` або `finish_reason == "content_filter"` | ні |
| `invalid_semantics` | порушено правила полів | ні |
