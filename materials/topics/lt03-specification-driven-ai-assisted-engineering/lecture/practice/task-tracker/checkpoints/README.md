# Контрольні точки (checkpoint)

Готовий стан проєкту після кожної фази Spec Kit. Baseline — корінь `task-tracker/`; окремої теки `checkpoints/00_start` немає. Числа нижче — збережені історичні результати, а не новий запуск.

| Checkpoint | Що додано | `pytest` |
|---|---|---|
| `00_start` (корінь) | застосунок, тести наявних ендпоінтів, `constitution`, eval-скрипт | 8 passed |
| `01_specified` | `specs/001-parse-task-from-text/spec.md` з позначками `[NEEDS CLARIFICATION]` | 8 passed |
| `02_clarified` | уточнений `spec.md`: розділ `Clarifications`, FR-001–FR-011, AC1–AC8 | 8 passed |
| `03_planned` | `plan.md`, `research.md`, `data-model.md`, `contracts/parse-task.md`, `quickstart.md` | 8 passed |
| `04_tasks` | `tasks.md` (тести раніше за код, трасування AC → задачі) | 8 passed |
| `05_implemented` | код `POST /tasks/parse` і тести; `tests/test_tasks.py` без змін; правила для однозначних днів тижня й низької терміновості | 52 passed (початкова реалізація — 44) |
| `06_mutated` | видалено перевірку «дата не в минулому»; `demo/test_circular_oracle.py`; зроблено з початкової реалізації (44 тести), до уточнення правил | 1 failed, 43 passed |
| `07_evaluated` | код початкової реалізації `05_implemented` + звіти eval OpenAI у `evals/results/`: baseline 5/8 і 8/8 після уточнення правил (обидва від 2026-09-25); результат 8/8 отримано на коді `05_implemented` | 44 passed |

Checkpoint містить файли проєкту й артефакти функції. Створіть для нього окрему робочу копію за [спільною інструкцією](../../SDD_WALKTHROUGH.md), розділ 9; не накладайте історичний стан на прийняту реалізацію. До заняття підготуйте залежності та, якщо продовжуватиме агент, інтеграцію Spec Kit і metadata активної функції. Файл `.specify/feature.json` у цих checkpoints відсутній.

Мутація `06_mutated` демонструє чутливість тесту на старій версії. `07_evaluated` зберігає історичні звіти; для поточного коду/нового eval використовуйте `05_implemented` або власну прийняту реалізацію.
