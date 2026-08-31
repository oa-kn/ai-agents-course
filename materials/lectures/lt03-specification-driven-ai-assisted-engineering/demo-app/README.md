# LT03 demo application

Це малий детермінований Python-застосунок для переходу від specification до перевіреної зміни коду. Він не потребує API key, network або зовнішніх Python packages.

Відкрийте terminal у каталозі `demo-app/` і виконайте:

```powershell
python -X utf8 -m request_router.cli
python -X utf8 -m spec_agent.cli
python -X utf8 -m unittest discover -s tests -v
```

Очікувано: normal routes і human-review boundary показані в CLI, а дванадцять unit tests завершуються `OK`. Далі порівняйте checkpoints у порядку `01_baseline` → `02_prompt_only` → `03_application_policy` → `04_mutated_policy`.

`prompt-only` демонструє, що переконлива пропозиція не замінює policy. `application_policy` повертає контроль над рішенням коду, а `mutated_policy` показує цінність test-the-test. Код і tests є навчальним прикладом, не production implementation.
