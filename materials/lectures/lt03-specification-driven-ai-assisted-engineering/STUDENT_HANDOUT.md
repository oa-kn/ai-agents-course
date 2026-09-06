# LT03 — матеріал для самостійного опрацювання

## Контролююче питання

**Як перетворити нечіткий запит на малу програмну зміну, правильність якої можна незалежно перевірити?**

## Карта B1–B5

1. **B1 — від запиту до специфікації:** відокремити intent, model proposal та application authority.
2. **B2 — перевірюваний контракт:** визначити examples, acceptance criteria, non-goals і Verification Matrix.
3. **B3 — мала application-owned зміна:** перенести правило у справжні files і не покладатися лише на prompt.
4. **B4 — незалежна перевірка:** звірити diff, виконати tests і test-the-test через mutation.
5. **B5 — ownership і transfer:** сформулювати verdict, limitation, revisit trigger і повторити метод в іншому domain.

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

### Transfer-практична: мініагент від issue до specification

Відкрийте [practice-starter](practice-starter/README.md) і оберіть інший domain, ніж у викладацькому demo: `bug-report clarifier`, `API-change spec assistant` або `accessibility-fix planner`. Практика має два маршрути: коротке ядро для заняття та повне самостійне розширення. Модель не редагує files і не встановлює `approved`.

**Non-goals:** готовий production agent, web API, database, RAG, MCP, зовнішні side effects або повна laboratory solution.

#### Ядро на занятті — 20–25 хв

Працюйте з уже підготовленим starter; встановлення GitHub Spec Kit не входить у цей timebox.

1. **3 хв:** оберіть domain, прочитайте межі й запустіть smoke test.
2. **7 хв:** сформулюйте один observable criterion і normal/ambiguous або incomplete case.
3. **10 хв:** реалізуйте один пов’язаний TODO у `issue_to_spec/policy.py` та один focused test.
4. **5 хв:** запустіть test, перегляньте focused diff і сформулюйте verdict.

**Evidence:** criterion/case, focused diff, normal або boundary test output і короткий verdict. **Успіх:** criterion простежується до test і code boundary; application зберігає authority; студент пояснює limitation. **Recovery:** якщо implementation не завершено, подайте failing focused test, мінімальний diff або псевдокод і точний next check; import error виправляйте з working directory, а не зміною policy.

#### Повне самостійне розширення — 60–90 хв

Завершіть bounded Issue-to-Spec Agent із рівно трьома actions, application-owned двокроковим budget, semantic validator, окремим human approval і mutation evidence. За бажанням спочатку виконайте [інструкцію налаштування GitHub Spec Kit для Codex або Claude Code](SPEC_KIT_SETUP.md); ті самі artifacts дозволено створити вручну.

#### Налаштування у VS Code для повного маршруту

1. Встановіть VS Code, Git, Python 3.11+ та `uv`; у VS Code додайте розширення Python.
2. Відкрийте **Terminal → New Terminal** і виконайте:

```powershell
uv tool install specify-cli --from git+https://github.com/github/spec-kit.git@v1.0.4
specify version
mkdir spec-kit-practice
cd spec-kit-practice
git init
uv init --bare
```

3. Оберіть один agent:

```powershell
# Codex
specify init --here --force --non-interactive --integration codex

# Claude Code — використати замість рядка для Codex
specify init --here --force --non-interactive --integration claude
```

4. Перезапустіть agent у цьому каталозі. У Codex використовуйте `$speckit-*`; у Claude Code — `/speckit.*`.

#### Послідовність роботи

1. У B1 створіть specification для обраного domain і зафіксуйте три actions: `ask_clarification`, `draft_specification`, `escalate_to_human`.
2. У B2 визначте normal, ambiguous та plausible-but-incomplete cases, criteria, non-goals і Verification Matrix.
3. У B3 реалізуйте TODO в `issue_to_spec/policy.py`: максимум два agent steps; повний draft переходить лише в `awaiting_human_approval`; неповний — у `human_review`.
4. У B4 додайте focused tests, виконайте suite, внесіть одну intentional mutation і переконайтеся, що потрібний test падає; поверніть accepted state.
5. У B5 перегляньте diff і заповніть AI Usage & Verification Note з limitation та revisit trigger.
6. GitHub Spec Kit можна використати для `constitution → specify → clarify → plan → tasks → implement → converge`, але ті самі artifacts дозволено створити вручну.

#### Ваш evidence

- Change Specification із normal/ambiguous/incomplete cases і Verification Matrix;
- trace переходів state/action/status;
- короткий diff policy та focused tests;
- normal result, incomplete-draft result, mutation failure і restored suite;
- AI Usage & Verification Note або чесне зазначення, що AI не використовувався;
- технічний verdict: application-owned boundary, limitation і revisit trigger.

Не здавайте screenshot однієї зеленої команди як єдиний доказ. Якщо Spec Kit або agent недоступний, вручну створіть ті самі `spec.md`, `plan.md`, `tasks.md`, код і tests: оцінюється traceability, а не доступ до платного інструмента.

### Evidence завершення

- Change Specification;
- examples і Verification Matrix;
- focused diff;
- normal test result;
- mutation result;
- коротке пояснення limitation і власного ownership.

Не подавайте screenshot успішної команди як єдиний доказ. Evidence має показувати зв’язок між criterion, check і verdict.

**Повний маршрут готовий, коли:** suite повернуто в green state після intentional mutation; normal, ambiguous та incomplete paths мають окреме evidence; Verification Matrix не містить criterion без check; diff не додає зовнішніх side effects; note фіксує limitation і revisit trigger. Якщо mutation не ловиться, не приймайте зміну: звузьте mutation або додайте focused test і повторіть перевірку.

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
