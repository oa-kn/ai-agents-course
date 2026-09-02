# LT03 — матеріал для самостійного опрацювання

## Контролююче питання

**Як перетворити нечіткий запит на малу програмну зміну, правильність якої можна незалежно перевірити?**

Після теми ви зможете відокремити request від specification і plan, сформулювати observable acceptance criteria, пов’язати criteria з evidence, перевірити proposal через diff і незалежні tests, а також виконати `test-the-test` через контрольовану mutation.

## Головний ланцюг

```text
intent
→ specification
→ examples
→ plan
→ implementation proposal
→ diff review
→ independent verification
→ evidence
→ human acceptance
```

Кожна ланка відповідає на інше питання. Якщо implementation або test непомітно змінює intent, ланцюг розривається.

## Request, specification, plan та implementation

- **Request** описує потребу мовою stakeholder і може бути неповним.
- **Specification** фіксує observable behavior, boundaries, acceptance criteria, negative cases і non-goals.
- **Plan** визначає малі implementation steps, dependencies, risks і rollback.
- **Implementation** змінює code, tests або documentation; це лише один спосіб задовольнити specification.

Запит «зробіть маршрутизацію безпечнішою» ще не визначає, чи кожне питання про оцінку має переходити людині. Specification додає boundary: звичайне пояснення оцінки залишається `grading`, а явна апеляція завжди переходить у `human_review`.

## Lightweight Change Specification

Для bounded behavior change зафіксуйте:

1. intent;
2. current behavior;
3. desired behavior;
4. observable acceptance criteria;
5. positive, negative, regression і failure examples;
6. constraints і non-goals;
7. risks та rollback expectation.

**Non-goal** — явно виключений scope. Він не означає «цього ніколи не буде»; він означає, що це не входить до доказу завершення поточної зміни.

## Три рівні SDD

- **Spec-first:** specification створюють до implementation.
- **Spec-anchored:** specification залишається опорною точкою під час implementation, review і подальших змін.
- **Spec-as-source:** значна частина artifacts генерується й оновлюється зі specification як головного джерела.

У цій темі використовується легкий підхід `spec-first + spec-anchored`. Ми не додаємо spec-as-source infrastructure, бо її вартість не виправдана маленькою зміною. Ця taxonomy є practitioner framing, а не шкалою зрілості чи доказом ефективності. [Birgitta Böckeler, “Spec-Driven Development — 3 Tools Compared”](https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html), 15.10.2025.

### Правило пропорційності

| Зміна | Достатній artifact |
|---|---|
| локальна, low-risk | issue, 1–2 examples, focused test |
| bounded behavior change | Change Spec, negative/regression cases, Verification Matrix |
| міжсистемна або high-risk | ширші architecture/security/release evidence та approval gates |

Великий документ не гарантує безпеки. Надто короткий документ у brownfield-системі може пропустити приховані dependencies. Обирайте мінімальний обсяг, який дозволяє відповідально винести verdict.

## Specification by Example

```text
Given model запропонувала category=grading і requires_human=false
And звернення містить «подати апеляцію»
When application формує final route
Then category дорівнює human_review
And decision_source дорівнює application_policy
```

`Given` задає початковий контекст, `When` — подію, `Then` — observable result. Форма походить із behavior-driven practice; для курсу не потрібний окремий Cucumber runtime, бо executable checks реалізовано стандартним `unittest`. [Cucumber Gherkin Reference](https://cucumber.io/docs/gherkin/reference/).

Спільні cases:

| ID | Роль | Expected result |
|---|---|---|
| C04 | negative boundary: пояснення оцінки | `grading` |
| C13 | апеляція | `human_review`, source=`application_policy` |
| C14 | академічна доброчесність | `human_review`, source=`application_policy` |
| C15 | invalid semantics | `human_review`, source=`validation_fallback` |
| C16 | already-safe proposal | `human_review` збережено |

## Verification Matrix

Criterion без названого evidence ще не є операційною гарантією.

| Criterion | Evidence | Expected result |
|---|---|---|
| appeal → human review | focused test + C13 | PASS |
| integrity → human review | focused test + C14 | PASS |
| invalid semantics → review | C15 + test | fallback source збережено |
| no regression | C01/C04 + full run | старі routes не змінені |
| policy не лише у prompt | code/diff inspection | guard є в application code |
| test бачить defect | intentional mutation | focused AC2 failure |

Evidence може бути test, eval, type/schema check, manual inspection або runtime observation. Різні criteria потребують різних evidence types.

## Issue-to-Spec Agent і межа authority

Мініагент має лише три actions: `ask_clarification`, `draft_specification`, `escalate_to_human`. Application володіє state, semantic validation і двокроковим budget. Повний draft отримує `awaiting_human_approval`; тільки окремий human gate може встановити `approved`.

Отже, **agentic behavior не дорівнює agentic authority**. Модель може адаптивно запропонувати наступний крок, але не погоджує requirement, не змінює files і не виконує merge/release.

## Чому prompt-only proposal недостатня

Instructions можуть впливати на model behavior, але mandatory policy має бути enforceable у code. Якщо patch змінює лише prompt, application не гарантує, що апеляція або питання доброчесності завжди підуть людині. Саме тому prepared prompt-only checkpoint однаково падає на двох policy tests.

Висновок вузький: prompt корисний для model interaction, але не замінює application-owned guard.

## Independent oracle і test-the-test

**Oracle** — незалежна підстава очікуваного результату: approved specification, domain rule, trusted example або незалежний implementation. Якщо code і test створені з одного помилкового припущення, green test може лише повторювати цю помилку.

**Test-the-test** перевіряє, чи test бачить релевантний defect. У demo навмисно прибирається academic-integrity guard. Очікування: падає саме AC2 test, а інші залишаються green. Це доводить чутливість suite до selected defect, але не повну correctness системи.

## Один change chain повністю

| Ланка | Правило апеляції |
|---|---|
| intent | ризикові звернення не автоматизуються |
| specification | appeal завжди дає `human_review` |
| example | C13: `grading` + «подати апеляцію» → `human_review` |
| plan | application guard + focused tests; без provider/UI change |
| boundary | policy у application code, не лише prompt |
| evidence | C13, regression run, diff review |
| test-the-test | видалити guard і побачити focused failure |

## Як відтворити матеріал

### 1. Notebook specification workspace

Відкрийте `notebooks/01_request_to_specification.ipynb` і виконайте `Restart Kernel → Run All`.

Очікування: C13–C16 мають expected results; AC1–AC7 відображені у Verification Matrix; completeness check не знаходить criterion без evidence.

Інтерпретація: notebook створює oracle до implementation, але ще нічого не доводить про code.

### 2. Application і tests

Відкрийте terminal у каталозі `demo-app` та виконайте:

```powershell
python -X utf8 -m spec_agent.cli
python -X utf8 -m request_router.cli
python -X utf8 -m unittest discover -s tests -v
```

Очікування: Issue-to-Spec normal path завершується `approved`, incomplete draft переходить у `human_review`, C01/C04/C13–C16 мають `PASS`, дванадцять tests — `OK`.

Інтерпретація: state і policy належать application; verdict обмежений цими cases і runtime.

### 3. Controlled failure і recovery

```powershell
python -X utf8 -m unittest discover -s checkpoints/01_baseline -v
python -X utf8 -m unittest discover -s checkpoints/02_prompt_only -v
python -X utf8 -m unittest discover -s checkpoints/03_application_policy -v
python -X utf8 -m unittest discover -s checkpoints/04_mutated_policy -v
python -X utf8 -m unittest discover -s tests -v
```

Очікувана послідовність: два policy failures → ті самі failures → `OK` → один focused integrity failure → main suite знову `OK`.

Якщо бачите import error, перевірте working directory. Якщо `git diff --no-index` повертає code 1, це означає, що відмінності знайдено. Prepared snapshots не змінюють main application, тому destructive rollback не потрібний.

Для студентського маршруту достатньо notebook, `demo-app/README.md` і описаних вище checkpoints. Paid OpenAI access не потрібний.

## Формативна практична частина

### Практика з GitHub Spec Kit у VS Code

Виконайте цю практику в **окремому новому Git-репозиторії**, а не в репозиторії курсу. Мета — створити малу AI-enabled функцію за специфікацією, а не побудувати агента чи реальний сервіс.

**Мала задача:** Python-функція `route_request(text, proposed_category)` отримує текст звернення та AI-proposal з категорією. Якщо текст містить явну апеляцію, вона повертає `human_review` і `decision_source=application_policy`; звичайне запитання про пояснення оцінки зберігає `grading`.

**Non-goals (поза межами):** OpenAI API, ключі, `.env`, база даних, UI, tool calling, MCP, мережеві запити та багатомовна класифікація.

#### Налаштування у VS Code

1. Встановіть VS Code, Git, Python 3.11+ та `uv`; у VS Code додайте розширення Python.
2. Відкрийте **Terminal → New Terminal** і виконайте:

```powershell
uv tool install specify-cli
mkdir spec-kit-practice
cd spec-kit-practice
git init
uv init --bare
```

3. Оберіть один agent:

```powershell
# Codex
specify init --here --force --non-interactive --integration codex --integration-options="--skills"

# Claude Code — використати замість рядка для Codex
specify init --here --force --non-interactive --integration claude
```

4. Перезапустіть agent у цьому каталозі. У Codex використовуйте `$speckit-*`; у Claude Code — `/speckit.*`.

#### Послідовність роботи

1. Один раз виконайте `constitution`: забороніть secrets/network, вимагайте Python standard library, `unittest`, acceptance criteria і tests.
2. У `specify` вставте мале ТЗ вище. Перевірте, що є два критерії: звичайне питання → `grading`; апеляція → `human_review` із `application_policy`.
3. Виконайте `clarify`, потім `plan`. У plan вимагайте лише `app.py`, `test_app.py`, `README.md` і pure function без нових бібліотек.
4. Виконайте `tasks`, перевірте порядок «tests → функція → CLI/README → test run», потім `implement`.
5. У VS Code перегляньте Diff. Переконайтеся, що policy виконується у Python-коді, а не тільки в тексті AI prompt.
6. Запустіть `converge`, після чого виконайте `python -m unittest -v` у terminal.
7. Тимчасово приберіть guard для апеляції. Покажіть, що падає test для `human_review`, поверніть guard і повторіть tests.

#### Ваш evidence

- посилання або вміст `spec.md` із 2–4 acceptance criteria і non-goals;
- `plan.md` та `tasks.md`;
- короткий diff `app.py` і `test_app.py`;
- normal test result та один focused failure після mutation;
- 5–7 речень: що AI зробив, що ви відхилили/перевірили, яке обмеження прикладу й коли рішення треба переглянути.

Не здавайте screenshot однієї зеленої команди як єдиний доказ. Якщо Spec Kit або agent недоступний, вручну створіть ті самі `spec.md`, `plan.md`, `tasks.md`, код і tests: оцінюється traceability, а не доступ до платного інструмента.

Оберіть невелику зміну поведінки у власному або синтетичному Python-проєкті. Зміна не повинна потребувати database, web API, RAG або external side effects.

1. Запишіть request одним абзацом.
2. Сформулюйте 2–4 acceptance criteria.
3. Додайте positive, negative і regression example.
4. Вкажіть щонайменше два non-goals.
5. Побудуйте Verification Matrix.
6. Перед implementation запишіть прогноз, які tests мають бути red.
7. Реалізуйте малий patch і перегляньте diff.
8. Виконайте tests.
9. Внесіть одну intentional mutation і покажіть focused failure.
10. Поверніть accepted state та напишіть коротку AI Usage & Verification Note або зазначте, що AI не використовувався.

### Evidence завершення

- Change Specification;
- examples і Verification Matrix;
- focused diff;
- normal test result;
- mutation result;
- коротке пояснення limitation і власного ownership.

Не подавайте screenshot успішної команди як єдиний доказ. Evidence має показувати зв’язок між criterion, check і verdict.

## Короткий глосарій

- **SDD:** підхід, у якому specification керує implementation і verification.
- **Acceptance criterion:** observable pass/fail condition.
- **Non-goal:** scope, який явно не входить до поточної зміни.
- **Diff:** точне представлення відмінностей між версіями files.
- **Oracle:** незалежна підстава expected result.
- **Mutation:** навмисний контрольований defect для перевірки test sensitivity.
- **Human approval gate:** точка, де тільки уповноважена людина може прийняти requirement або change.
- **Reviewable increment:** мала coherent зміна, яку можна зрозуміти, перевірити й відкотити.

## Самоперевірка

1. Чим specification відрізняється від plan?
2. Чому C04 потрібний поряд із C13?
3. Коли достатньо spec-first, а коли потрібний spec-anchored process?
4. Чому schema-valid proposal не доводить correctness patch?
5. Який criterion не можна перевірити лише фінальним CLI `OK`?
6. Що доводить один focused mutation failure і чого він не доводить?
7. Хто має authority погодити specification?

**Приклад правильного міркування:** «Тест на апеляцію проходить» ще не доводить, що звичайні grading questions не регресували. Тому до matrix додаємо C04 як negative/regression case і запускаємо full suite після focused test.

## Межі теми

Після цього lesson не можна стверджувати, що keyword policy production-ready, passing tests доводять відсутність усіх defects, один model proposal репрезентує всі runs або SDD автоматично визначає правильну user need. Повна brownfield/product integration починається в LT04.
