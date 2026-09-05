# LT03 — starter: мініагент від issue до specification

Це формативна transfer-практична, а не повтор викладацького routing demo. Оберіть один domain: `bug-report clarifier`, `API-change spec assistant` або `accessibility-fix planner`. Не додавайте web API, базу даних, RAG, MCP чи зовнішні side effects.

## Результат і маршрут B1–B5

- B1: зафіксуйте issue, goal і три дозволені actions: `ask_clarification`, `draft_specification`, `escalate_to_human`.
- B2: створіть `change-spec.md` з criteria, negative case, non-goals і Verification Matrix.
- B3: реалізуйте TODO у `issue_to_spec/policy.py`; application, а не model, володіє state, двокроковим budget і approval boundary.
- B4: допишіть focused tests, покажіть один intentional mutation failure і поверніть accepted state.
- B5: збережіть короткий trace, diff та `AI_USAGE_AND_VERIFICATION_NOTE.md` з verdict, limitation і revisit trigger.

## Старт

```powershell
Set-Location materials/lectures/lt03-specification-driven-ai-assisted-engineering/practice-starter
python -X utf8 -m unittest discover -s tests -v
python -X utf8 -m issue_to_spec.cli
```

Початковий smoke test проходить. TODO-тести студент додає сам: starter навмисно не містить готової domain policy, повного semantic validator, failure test або mutation solution.

## Обов’язкові межі

- максимум два agent steps;
- model proposal не може встановити `approved`, записувати файли або змінювати step budget;
- draft без goal, щонайменше двох observable criteria, negative case, non-goal або evidence mapping переходить до `human_review`;
- normal path, ambiguous issue і plausible-but-incomplete draft мають окреме evidence;
- AI можна використовувати для коду й налаштування, але студент перевіряє результат і пояснює архітектурну роль кожного generated fragment.

## Evidence завершення

Подайте `change-spec.md`, Verification Matrix, trace переходів, normal/failure test output, mutation failure, restored full-suite result, focused diff та AI Usage & Verification Note. У фінальному висновку назвіть application-owned boundary, limitation і подію, після якої рішення треба переглянути.

Якщо provider недоступний, передавайте proposal як локальний Python object або використайте Ollama. Доступ до paid provider не оцінюється.
