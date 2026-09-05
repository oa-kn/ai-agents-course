# GitHub Spec Kit у Codex і Claude Code: інструкція для студента

Ця інструкція налаштовує однаковий Specification-Driven Development (SDD, розробка на основі специфікації) workflow для Codex або Claude Code. Spec Kit створює specification, plan і task artifacts, але не перевіряє correctness замість вас.

## 1. Передумови

Потрібні Git, Python 3.11+, `uv` і щонайменше один coding agent. У PowerShell перевірте:

```powershell
git --version
uv --version
codex --version   # якщо працюєте з Codex
claude --version  # якщо працюєте з Claude Code
```

Не вставляйте API keys або інші secrets у команди, screenshots чи навчальні artifacts.

## 2. Створіть окремий навчальний проєкт

Не виконуйте перше `specify init` у важливому проєкті з незбереженими змінами.

```powershell
New-Item -ItemType Directory -Path spec-kit-lt03-practice
Set-Location spec-kit-lt03-practice
git init
uv init --bare
```

## 3. Встановіть перевірену версію

```powershell
uv tool install specify-cli --from git+https://github.com/github/spec-kit.git@v1.0.4
specify version
```

Очікування: `CLI Version 1.0.4`. Якщо `specify` не знайдено, перезапустіть terminal і повторіть `specify version`.

## 4A. Налаштуйте Codex

```powershell
specify init --here --force --non-interactive --integration codex
specify integration status
Get-ChildItem .agents\skills -Directory
```

Очікування: `Default integration: codex`, `Integration status: OK` і каталоги `speckit-*` у `.agents/skills`. Перезапустіть Codex із цього каталогу:

```powershell
codex
```

Перші skills:

```text
$speckit-constitution Визнач правила якості, tests, secrets і human approval.
$speckit-specify Опиши потрібну спостережувану поведінку та non-goals.
$speckit-clarify Знайди неоднозначності, що змінюють acceptance criteria.
$speckit-plan Побудуй малий technical plan.
$speckit-tasks Розбий plan на reviewable кроки з verification.
$speckit-implement Виконай погоджені tasks.
$speckit-converge Звір code і tests зі specification.
```

## 4B. Налаштуйте Claude Code

В окремому Claude-only проєкті виконайте:

```powershell
specify init --here --force --non-interactive --integration claude
specify integration status
Get-ChildItem .claude\skills -Directory
claude
```

Очікування: `Default integration: claude`, status `OK` і skills у `.claude/skills`. У Claude Code використовуйте `/speckit-constitution`, `/speckit-specify`, `/speckit-clarify`, `/speckit-plan`, `/speckit-tasks`, `/speckit-implement` та `/speckit-converge`.

## 5. Якщо потрібні обидва agents в одному проєкті

Після ініціалізації Codex додайте Claude Code:

```powershell
specify integration install claude
specify integration status
```

Для перевіреної версії очікуємо `Installed integrations: codex, claude` і `Multi-install safe: yes`. Default integration можна змінити:

```powershell
specify integration use codex
# або
specify integration use claude
```

Після зміни перезапустіть відповідний agent.

## 6. Перевірка готовності

Setup готовий, якщо:

1. `specify version` показує `1.0.4`;
2. `specify integration status` не показує errors;
3. agent бачить `speckit-*` skills у правильному каталозі;
4. `constitution` створює або оновлює `.specify/memory/constitution.md`;
5. `specify` формує specification, а не одразу змінює application code.

## 7. Типові проблеми

| Симптом | Перевірка й відновлення |
|---|---|
| `$speckit-*` або `/speckit-*` відсутні | Перевірте `Get-Location`, `.agents/skills` або `.claude/skills`; перезапустіть agent після `init`. |
| Status показує missing/modified files | Не використовуйте `--force` автоматично. Збережіть власні зміни й перегляньте `specify integration status` перед upgrade. |
| Agent розширює scope | Поверніться до acceptance criteria і non-goals; відхиліть зайві dependencies, UI або network. |
| Agent недоступний | Створіть `spec.md`, `plan.md` і `tasks.md` вручну; оцінюється traceability та verification. |
| Потрібне оновлення Spec Kit | Не оновлюйте перед заняттям без rehearsal. Перевірте release notes, нову версію в sandbox і лише потім змініть pin. |

## Межа результату

Наявність skills доводить лише правильність setup. Приймати зміну можна після перевірки specification alignment, diff, tests, controlled failure або mutation, limitations і human ownership.

Джерела: [GitHub Spec Kit integrations](https://github.github.com/spec-kit/reference/integrations.html), [GitHub Spec Kit v1.0.4](https://github.com/github/spec-kit/releases/tag/v1.0.4), [OpenAI Codex CLI](https://developers.openai.com/codex/cli).
