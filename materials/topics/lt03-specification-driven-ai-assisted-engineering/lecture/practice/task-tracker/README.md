# Трекер задач

Мінімальний FastAPI-сервіс задач — стартовий застосунок для демонстрації розробки на основі специфікацій (Specification-Driven Development, SDD) з GitHub Spec Kit і агентом для програмування (coding agent).

| Ендпоінт | Дія |
|---|---|
| `GET /tasks` | список задач |
| `POST /tasks` | створити задачу з полів `title`, `due_date`, `priority`, `tags` |
| `DELETE /tasks/{id}` | видалити задачу |

Задачі зберігаються в пам'яті й у файлі `data/tasks.json`.

## Швидкий старт

Спочатку створіть окрему робочу копію за [SDD_WALKTHROUGH.md](../SDD_WALKTHROUGH.md), розділ 2. Команди нижче виконуються в ній; курсовий baseline залишається вихідним матеріалом.

```powershell
uv sync
uv run pytest
uv run uvicorn app.main:app --reload
```

Після запуску відкрийте `http://127.0.0.1:8000/docs`.

## Що в теці

| Шлях | Роль |
|---|---|
| `app/` | код застосунку |
| `tests/` | тести наявних ендпоінтів (`pytest` + `TestClient`, без мережі) |
| `.specify/memory/constitution.md` | правила проєкту для агента в кожній фазі Spec Kit |
| `evals/run_eval.py`, `evals/cases.json` | eval майбутньої функції `POST /tasks/parse` на 8 фразах |
| `checkpoints/` | готовий стан проєкту після кожної фази (`01_specified` … `07_evaluated`); baseline — корінь `task-tracker/`; окремої теки `00_start` немає |

Покрокова інструкція всього циклу — у [`../SDD_WALKTHROUGH.md`](../SDD_WALKTHROUGH.md).
