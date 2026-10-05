# Стартовий проєкт: уточнювач звітів про помилки

Завдання, кроки й критерії — у [`../PRACTICAL.md`](../PRACTICAL.md). Тут — лише структура й команди.

```text
starter-code/
├── bug_report_clarifier/
│   ├── models.py     # ModelProposal, BugCard, ClarifyOutcome, ClarifyFailure, перелік компонентів
│   ├── proposer.py   # виклик моделі: OpenAI або OpenRouter, назви збоїв (готово)
│   ├── policy.py     # правила застосунку після моделі — TODO: review_proposal
│   ├── questions.py  # питання до автора звіту за відсутніми полями (готово)
│   ├── fallback.py   # fallback на правилах (готово)
│   └── service.py    # clarify(): межа входу, один retry, вибір шляху (готово)
├── tests/
│   ├── conftest.py      # заглушка моделі StubProposer
│   ├── test_service.py  # тести шляхів збою + приклад повного звіту (skip)
│   └── test_steps.py    # тест нормалізації кроків — дослідіть і перепишіть
├── evals/
│   ├── cases.json    # C1–C3 з очікуваннями; додайте власні
│   └── run_eval.py   # eval реальної моделі
├── CHANGE-SPEC-TEMPLATE.md
└── AI_USAGE_AND_VERIFICATION_NOTE.TEMPLATE.md
```

## Запуск

Спочатку скопіюйте проєкт у власну нову теку й створіть окремий Git-репозиторій за кроком 1 завдання. Працюйте у цій теці; `.gitignore` виключає `.env`, `.venv` і кеші.

```powershell
uv sync
uv run pytest
```

Очікування до реалізації: 7 passed, 1 skipped. Мережа й API-ключ не потрібні.

Eval (потрібен ключ у `.env`, створеному з `.env.example`):

```powershell
uv run python evals/run_eval.py --provider openai --save
```

Без доступу до провайдера подайте випадки з очікуваннями й пояснення відсутності запуску. Збережена OpenRouter-гілка не гарантує доступність `stealth/union-alpha`; модель не замінюйте без погодження. Порожній `expect` або невідомий ключ зупиняє eval до викликів моделі.
