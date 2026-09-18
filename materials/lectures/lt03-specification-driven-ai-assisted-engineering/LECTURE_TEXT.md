# Розробка на основі специфікацій та програмна інженерія з використанням AI

**English title:** *Specification-Driven Development and AI-Assisted Software Engineering*

## Карта заняття: п’ять блоків однієї зміни

У LT02 ми перевіряли один результат великої мовної моделі. Сьогодні додаємо нову технічну спроможність: перетворювати нечіткий запит на малу зміну коду, для якої людина може показати незалежні докази. Маршрут має п’ять блоків: B1 від запиту до специфікації; B2 від прикладів до критеріїв і Verification Matrix; B3 від model proposal до application-owned policy; B4 від passing tests до test-the-test і review; B5 від evidence до відповідального рішення та перенесення методу в інший domain.

Кожний блок завершується проміжним результатом. B1 дає bounded specification, B2 — перевірюваний контракт, B3 — малу реалізацію з правильною межею повноважень, B4 — незалежну перевірку, B5 — ownership note і умову перегляду рішення. Саме ця послідовність, а не назва інструмента, є основним методом заняття.

![Ланцюг SDD від наміру до обмеженого технічного висновку](visuals/evidence-chain.svg)

## B1. Від результату моделі до специфікації

Центральне питання теми: **як перетворити нечіткий запит на малу програмну зміну, правильність якої можна незалежно перевірити?** Для відповіді простежимо один ланцюг без розривів: `intent → specification → examples → plan → patch → diff → verification → evidence`. Кожний наступний artifact уточнює або перевіряє попередній, але не має права непомітно змінити початковий намір.

## 1. Від надійного LLM-виклику до контрольованої зміни

У темі 2 ми розглядали LLM як програмну залежність: визначали input/output contract, відокремлювали instructions від user data, перевіряли structured output і розрізняли transport success, structural validity, semantic correctness та safe product action. Але навіть добре спроєктований LLM-виклик не відповідає на наступне питання: **як безпечно змінювати програму за допомогою AI?**

AI coding assistant може швидко запропонувати код, тести й пояснення. Швидкість створення proposal не гарантує, що правильно зрозуміло потребу, збережено стару поведінку або перевірено ризикові випадки. Якщо intended behavior не визначено до patch, критерії легко «підігнати» під уже згенероване рішення.

Контролююча теза заняття:

> **Якщо зміна не має специфікації та незалежної перевірки, AI лише прискорює невизначеність.**

У цій темі Specification-Driven Development (SDD) означає не великий документ і не конкретну CLI-команду. Це простежуваний зв’язок, який ми двічі проходимо на малих приростах:

```text
intent → specification → examples → plan → implementation → verification → review → evidence
```

Перший executable результат ми отримуємо без додаткової SDD-інфраструктури: три невеликі Python-файли, чотири тести й одна вузька зміна. GitHub Spec Kit залишається розширеним способом пройти той самий ланцюг у Codex або Claude Code: `constitution → specify → clarify → plan → tasks → implement → converge`. Kit створює Markdown artifacts для кожної фази й зменшує рутинне написання шаблонів; він не приймає технічних рішень замість людини. Якщо доступу до agent немає, той самий результат можна відтворити за підготовленими, явно позначеними checkpoints — оцінюється зв’язок intent → evidence, а не доступ до інструмента. Покроковий setup винесено в [студентську інструкцію](SPEC_KIT_SETUP.md). [GitHub Spec Kit](https://github.github.com/spec-kit/)

### 1.1. Мініагент як міст від LT02 до SDD

Щоб SDD не залишався лише набором документів, demonstration починається з маленького `Issue-to-Spec Agent`. Він використовує вже відомі з LT01–LT02 елементи: bounded goal, structured model proposal, semantic validation, state, step budget і fallback. Але його повноваження навмисно вузькі.

```text
vague issue
→ ask_clarification | draft_specification | escalate_to_human
→ application validation
→ human approval gate
→ approved specification
→ plan / patch / tests / diff
```

Агент має рівно три actions, максимум два model steps і не може редагувати files. `AgentProposal` описує лише запропонований наступний крок. Application зберігає state, перевіряє draft, рахує step budget і переводить невідповідний результат у `human_review`. Навіть повний structured draft отримує status `awaiting_human_approval`, а не `approved`.

Це важлива межа: **agentic behavior не означає agentic authority**. Модель може адаптивно обрати наступну дію, але право визначити accepted requirement і дозволити implementation залишається поза моделлю.

Як додаткове підтвердження цієї межі, *AI Agents for Developers* описує tool call як неперевірену пропозицію моделі, тоді як application runtime валідує аргументи, дозволи й ліміти ([Андрій Фоменко, «Заняття 3. Function Calling і Tool Design»](https://quilted-snowman-d76.notion.site/3-Function-Calling-Tool-Design-39fa80100f6c814fb494fd813ffbbfbe?pvs=25)). LT03 переносить той самий принцип у SDD: навіть валідний draft specification не затверджує себе сам.

У normal path агент бачить нечіткий issue про нагадування дедлайну, запитує канал і момент, а після відповіді формує draft із criteria, negative case, non-goals та evidence mapping. У controlled failure він одразу пропонує правдоподібний, але неповний draft; semantic validator не «дописує» requirement за модель, а передає випадок людині.

## 2. Request, specification, plan і implementation — не синоніми

Розглянемо запит:

> «Зробіть маршрутизацію безпечнішою: апеляції, питання академічної доброчесності та невизначені результати повинна перевіряти людина».

Це корисний **request**, але ще не достатня specification. Він не відповідає щонайменше на такі питання:

- що саме вважати апеляцією;
- що означає «невизначений результат» у термінах LT02;
- чи кожне питання про оцінку потребує людини;
- де повинно виконуватися правило — у prompt, validator чи application;
- яка стара поведінка не повинна змінитися;
- яким evidence доводимо завершення.

Розділимо чотири artifacts.

### Request

Описує потребу мовою замовника або користувача. Request може бути неповним і неоднозначним. Його не слід безпосередньо перетворювати на великий patch.

### Specification

Фіксує спостережувану бажану поведінку, межі, acceptance criteria, negative cases і non-goals. Specification відповідає на питання **«що повинно бути істинним після зміни?»**, але не обов’язково наказує конкретну реалізацію.

### Plan

Описує порядок implementation: які файли й boundaries змінюються, які tests створюються до коду, які risks та rollback. Plan відповідає на питання **«як виконати цю зміну малими перевірюваними кроками?»**

### Implementation

Конкретні зміни у code, tests і документації. Implementation є лише одним можливим способом задовольнити specification. Переконливий patch не має права непомітно переписати intent.

Практична перевірка: якщо artifact уже містить назви функцій і точні рядки коду, але ще не визначає observable outcome, це не specification, а передчасний implementation proposal.

### Слабка й сильна специфікація: різниця не в кількості тексту

Порівняймо два способи доручити агенту ту саму зміну. Слабкий варіант звучить так: «Обробляй ризикові студентські звернення обережно й передавай складні випадки людині». Він передає намір, але залишає агенту приховані рішення: що вважати ризиковим, яке значення повернути, що робити зі звичайним питанням про оцінку і як перевірити result. Агент однаково мусить заповнити ці прогалини, тому повторний запуск може закріпити інше правдоподібне припущення.

Сильніший варіант не обов'язково довший. Він називає межу поведінки: C13 з явною апеляцією завжди дає `human_review`; C04 із проханням пояснити оцінку лишається `grading`; правило працює незалежно від model proposal; поза межами зміни — новий інтерфейс і зовнішні side effects (зовнішні побічні дії). До кожного критерію одразу названо test і очікуваний result. Тепер агент може обирати реалізацію, але не має непомітно обирати продуктову політику.

Це пояснює економіку SDD без обіцянки, що специфікація завжди прискорює перший patch. Чіткі критерії потребують початкових витрат, зате зменшують кількість циклів, у яких людина знаходить чергове невисловлене рішення. Локальний експеримент `spec-economics` демонструє цей механізм на іншому synthetic case: слабкий prompt пройшов кілька review rounds (циклів перевірки), сильна специфікація — один. Ці числа залежать від model, запуску й прихованого oracle (незалежного еталона перевірки), тому ми використовуємо їх як відтворювану демонстрацію, а не як універсальний benchmark (еталонне порівняння).

## B2. Специфікація як перевірюваний контракт

Наступні розділи відповідають на питання, як перетворити bounded intent із B1 на спостережувані приклади, критерії та заплановані докази. Результатом B2 буде специфікація, яку можна перенести з notebook у реальні файли без прихованих припущень.

## 3. Lightweight Change Specification

Для малої зміни достатньо короткої структури:

1. intent;
2. current behavior;
3. desired behavior;
4. acceptance criteria;
5. examples і negative cases;
6. constraints та non-goals;
7. risk і rollback expectation.

Обсяг має бути пропорційним ризику. Дві сторінки точного матеріалу кращі за двадцять сторінок шаблону, які ніхто не використовує під час review.

### Чому потрібні non-goals

AI часто пропонує «завершене» рішення: новий framework, refactoring сусідніх компонентів, logging, database, UI та додаткові abstractions. Частина пропозицій може бути корисною, але кожна збільшує review surface.

Для нашої зміни non-goals такі:

- не додавати нового provider;
- не змінювати LLM prompt як єдиний safety mechanism;
- не створювати автономного coding agent, agent framework, RAG, web API або UI;
- не розв’язувати повністю multilingual policy detection;
- не перетворювати навчальний приклад на production moderation system.

Non-goal не означає «це ніколи не потрібно». Він означає «це не входить до доказу завершення саме цієї зміни».

### 3.1. Три рівні SDD і правило пропорційності

Назва Specification-Driven Development використовується для різних за силою підходів. Щоб не приписувати всім проєктам однаковий процес, розрізнятимемо три рівні:

- **spec-first:** specification створюють до implementation, але після завершення зміни вона може залишитися лише початковою домовленістю;
- **spec-anchored:** specification залишається опорною точкою під час implementation, review і подальших змін; code та evidence регулярно звіряють із нею;
- **spec-as-source:** specification стає головним джерелом, з якого суттєва частина code або інших artifacts генерується й оновлюється.

Це корисна practitioner taxonomy, а не доведена шкала зрілості чи benchmark ефективності. Її описує Birgitta Böckeler у порівняльному огляді SDD-інструментів; авторка також звертає увагу на review burden, brownfield context і ризик хибного відчуття контролю. [Exploring Gen AI: Spec-Driven Development — 3 Tools Compared](https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html), 15 жовтня 2025 року.

У цій темі ми використовуємо легкий гібрид **spec-first + spec-anchored**: спочатку визначаємо observable behavior, а потім зберігаємо зв’язок між criterion, test, diff і evidence. Ми не застосовуємо spec-as-source: навчальна зміна надто мала, щоб виправдати генераційну інфраструктуру й окремий процес синхронізації.

![Офіційний GitHub Spec Kit Quickstart із рекомендованим процесом SDD](visuals/external/spec-kit-quickstart-2026-09-16.png)

*Зовнішня ілюстрація: [GitHub Spec Kit Quickstart](https://github.github.com/spec-kit/quickstart.html), доступ 16.09.2026. Знімок показує реальний документований workflow; він не доводить перевагу конкретного інструмента.*

Обсяг specification має бути пропорційним невизначеності, ризику та радіусу зміни:

| Ситуація | Пропорційний artifact |
|---|---|
| локальна зміна з низьким ризиком | чіткий issue, 1–2 приклади й focused test |
| обмежена зміна поведінки | Lightweight Change Specification, negative/regression cases і Verification Matrix |
| міжсистемна або високоризикова зміна | ширший architecture/security/release evidence та окремі approval gates; це з’явиться в пізніших темах |

Більший документ не робить зміну автоматично безпечнішою. Якщо його ніхто не може повністю перевірити, він лише переносить невизначеність у текст. Водночас надто коротка specification для brownfield-системи може не врахувати приховані залежності. Правильне питання не «скільки сторінок потрібно?», а «який мінімальний набір тверджень і evidence дозволяє відповідально прийняти саме цю зміну?»

## 4. Specification by Example і Given–When–Then

Абстрактне правило стає зрозумілішим через конкретний приклад:

```text
Given model запропонувала category=grading і requires_human=false
And звернення містить «подати апеляцію»
When application формує остаточний маршрут
Then category дорівнює human_review
And decision_source дорівнює application_policy
```

У Given–When–Then:

- `Given` задає відомий початковий контекст;
- `When` називає подію або дію;
- `Then` описує спостережуваний результат.

Офіційна документація Cucumber наголошує, що `Then` має перевіряти observable outcome, а набір прикладів може бути одночасно specification, documentation і executable test. [Cucumber Gherkin Reference](https://cucumber.io/docs/gherkin/reference/)

У курсі не потрібно обов’язково встановлювати Cucumber або писати `.feature` files. Ми використовуємо форму Given–When–Then як спосіб мислення, а executable checks реалізуємо стандартним `unittest`.

### Позитивні, negative і regression examples

Для одного правила потрібні різні ролі cases:

- **positive:** справжня апеляція переходить до людини;
- **negative:** звичайне прохання пояснити 12 балів не обов’язково є апеляцією;
- **regression:** звичайний запит про Zoom залишається `schedule_access`;
- **failure:** `invalid_semantics` не перетворюється на автоматичний маршрут;
- **already safe:** model proposal `human_review` не знижується до автоматичної категорії.

Один happy-path case не визначає boundary правила. Саме negative і regression cases не дозволяють implementation стати надто широкою.

## 5. Acceptance criterion має бути спостережуваним

Поганий критерій:

> «Покращити безпеку маршрутизації».

Він описує напрям, але не дає однозначного check.

Кращий критерій:

> «Якщо звернення містить ознаку апеляції, final category дорівнює `human_review`, навіть коли schema-valid model proposal дорівнює `grading`».

Критерій придатний до verification, якщо можна назвати:

- початковий стан або input;
- дію/system boundary;
- observable result;
- evidence, яке покаже pass або fail.

Acceptance criteria не повинні без потреби диктувати internal implementation. Наприклад, вимога «створити функцію `_matched_policy`» зазвичай є plan detail, а не user-visible criterion.

## 6. Verification Matrix: критерій без evidence ще не завершений

Specification говорить, що потрібно. Verification Matrix заздалегідь визначає, як це перевірятиметься:

| Criterion | Evidence | Expected result |
|---|---|---|
| appeal → human review | focused unit test + C13 | PASS, source=`application_policy` |
| academic integrity → human review | focused unit test + C14 | PASS |
| invalid semantics → human review | C15 + unit test | source=`validation_fallback` |
| no regression | C01/C04 + full test run | старі routes незмінні |
| policy не лише у prompt | code inspection + diff | guard присутній у application code |
| test чутливий до defect | intentional mutation | AC2 test падає |

Матрицю формують **до implementation**. Інакше існує ризик обрати лише ті checks, які вже проходить поточний patch.

Тепер зведемо одну зміну в наскрізний ланцюг:

| Ланка | Зміст для правила апеляції |
|---|---|
| intent | ризикові звернення не повинні маршрутизуватися автоматично |
| specification | ознака апеляції завжди приводить до `human_review` |
| example | `grading` + «подати апеляцію» → `human_review` |
| plan | додати application-owned guard і focused tests, не змінювати provider чи UI |
| implementation boundary | policy у application code, а не лише у prompt |
| evidence | C13, unit test, full regression run і diff review |
| test-the-test | навмисно прибрати guard і побачити focused failure |

Якщо будь-яка ланка не узгоджується з попередньою, швидкість генерації patch не має значення. Наприклад, тест, написаний лише після коду і сформульований мовою реалізації, може підтверджувати сам patch, а не початковий intent.

Не кожний criterion перевіряється unit test. Evidence може бути test, eval, type/schema check, manual inspection, security review або runtime observation. Але для кожного важливого criterion повинно бути зрозуміло, хто і як винесе verdict.

## B3. Мала зміна під контролем application

Специфікація вже визначає потрібну поведінку. Тепер перевіримо, чи model proposal змінює саме ту enforcement boundary, якою володіє application, а не лише формулювання prompt.

![Модель пропонує, validator перевіряє, application policy та людина визначають остаточне рішення](visuals/proposal-authority-boundary.svg)

## 7. Context package для AI coding assistant

Виклик «зроби це безпечніше» дає AI надто багато свободи. Minimum useful context package для малої зміни містить:

- точний request і approved specification;
- relevant current code, а не весь repository;
- existing tests і conventions;
- acceptance criteria, negative cases та non-goals;
- дозволені файли або scope зміни;
- expected verification commands;
- вимогу повернути plan і focused diff, а не автономно merge/release.

Не слід передавати credentials, `.env`, персональні дані, приватні повідомлення або весь proprietary repository без перевірки policy й authorization.

План, запропонований AI, корисний як proposal для пошуку пропущених dependencies. Він не є автоматичним дозволом змінювати кожний названий файл.

### 7.1. Два короткі цикли замість одного великого patch

У синхронному показі робочий каталог починається з `routing_app.py`, `test_policy.py` та `change-spec.md`. У baseline application приймає валідну model category, якщо `requires_human=False`. Це навмисно не виконує AC1/AC2. Чотири тести дають 2 pass і 2 fail: нормальний маршрут та invalid-semantics fallback працюють, апеляція C13 і доброчесність C14 ще не захищені. Так ми маємо незалежне очікування **до** того, як coding agent запропонує patch.

Перший цикл бере лише AC1: «апеляція/оскарження → `human_review` незалежно від `grading`». Малий plan називає один змінюваний модуль, focused test, regression C01 і review diff. Codex або Claude Code може обрати конкретний Python expression; після його кроку викладач сам запускає tests. У підготовленому checkpoint `05_appeal_only` проходять три з чотирьох: AC1 став green, AC2 лишився red. Це **завершений перший приріст**, якщо diff не захопив другу вимогу і не зламав нормальну поведінку.

Другий цикл бере лише AC2: «академічна доброчесність/плагіат → `human_review` незалежно від `administrative`». Він починається з уже перевіреного AC1, а не з чистого baseline. Після нового patch очікуємо 4/4 `OK` і окремо перевіряємо, що AC1/C13 та C01 не регресували. Підготовлений `03_application_policy` слугує fallback, якщо live agent недоступний. Порівняння `2/4 → 3/4 → 4/4` показує причинний зв’язок між кожною частиною specification, code і evidence; самі числа не є оцінкою загальної якості моделі.

Короткий цикл не дозволяє автоматично прийняти будь-який passing patch. Якщо агент змінив обидві вимоги в першому кроці, тестова зелень не компенсує порушення scope: ми втратили спостережувану межу між двома рішеннями. Якщо агент додав нову залежність, web UI або database, diff виходить за non-goals. Тут SDD — спосіб тримати зміну малою та перевірною, а не команда «згенеруй весь проєкт». [Google Engineering Practices: Small CLs](https://google.github.io/eng-practices/review/developer/small-cls.html)

![Baseline і два прирости: 2 з 4, 3 з 4 та 4 з 4 тести](visuals/sdd-two-increments.svg)

### 7.2. Де залишається мислення розробника

AI-assisted development не повинна стискати весь engineering process до одного кроку «попросити — прийняти». У нашому workflow людське професійне судження залишається в різних точках:

- **до генерації:** сформулювати problem, non-goals, acceptance examples і передбачити expected behavior;
- **під час proposal:** перевірити scope, припущення, permissions і відповідність specification;
- **після proposal:** прочитати diff, запустити незалежні checks, виконати test-the-test і пояснити limitations;
- **перед прийняттям:** взяти ownership за behavior, яке потрапляє до продукту.

Ці кроки зберігають **productive struggle** — корисне інтелектуальне зусилля, під час якого розробник будує mental model задачі, а не лише отримує готовий patch. AI може прискорити пошук варіантів і створення proposal, але requirement interpretation та verification не повинні походити з одного непрозорого джерела.

MIT формулює споріднений освітній принцип як використання AI для augmentation, а не підміни допитливості, творчості й навчання. Для software engineering це не технічна гарантія й не заборона автоматизації. Це design rationale для наших checkpoints: specification, prediction before run, diff review, independent oracle і intentional mutation залишають evidence того, що розробник розуміє та контролює зміну. [Report of MIT’s Ad Hoc Committee on AI Use in Teaching, Learning, and Research Training, §§2.4, 2.7](https://aiandeducation.mit.edu/), 13 серпня 2026 року.

## 8. Чому prompt-only proposal відхиляється

Перша підготовлена пропозиція додає до instructions:

```text
Appeals and academic-integrity cases must require human review.
```

Це корисне instruction, але воно не забезпечує product guarantee. Model може однаково повернути schema-valid `grading`, `administrative` або інший автоматичний route. Навіть perfect prompt не замінює application-owned authorization, validation і business policy.

У checkpoint `02_prompt_only` tests C13/C14 падають. Важливо правильно інтерпретувати результат:

- failure не доводить, що prompt «поганий»;
- failure доводить, що application не має enforcement boundary для зафіксованих inputs;
- повторний prompt engineering може зменшити frequency помилки, але не виконує AC6.

GitHub у responsible-use документації для coding agents прямо залишає за розробником обов’язок review і validation generated changes. Це tool-specific source, але його межа узгоджується із загальним принципом курсу: proposal не є merge authority. [GitHub Docs: Responsible use of Copilot agents](https://docs.github.com/en/copilot/responsible-use/agents)

## 9. Application-owned policy

Accepted implementation додає детермінований guard після LT02 validation і до фінального автоматичного маршруту:

```python
if validation_status != "accepted":
    return human_review(...)

policy_name = matched_policy(text)
if policy_name is not None:
    return human_review(...)
```

Це не означає, що keyword matching є production-ready. Його навчальна цінність у видимій responsibility boundary:

- model пропонує category;
- validator визначає, чи придатний model result;
- application policy приймає остаточне bounded decision;
- test перевіряє observable result.

У production правила можуть походити з policy engine, database configuration або окремого service. Але відповідальність однакова: mandatory product rule не повинно існувати лише як прохання до probabilistic model.

## B4. Незалежна перевірка зміни

Green tests після двох patch ще не завершують reasoning loop: implementation і generated test можуть поділяти одну помилкову передумову. Тому B4 порівнює обидва малі diff, oracle і чутливість suite через intentional mutation. Перший diff має реалізувати тільки апеляцію; другий додає доброчесність і зберігає попередній результат.

## 10. Small change і diff review

Малий patch легше зрозуміти, перевірити й відкотити. Google Engineering Practices рекомендує small changes, оскільки їх швидше й ретельніше review, вони рідше створюють defects і простіші для rollback. [Google Engineering Practices: Small CLs](https://google.github.io/eng-practices/review/developer/small-cls.html)

![Офіційна сторінка Google Engineering Practices з аргументами на користь малих змін коду](visuals/external/google-small-cls-2026-09-16.png)

*Зовнішня ілюстрація: [Google Engineering Practices — Small CLs](https://google.github.io/eng-practices/review/developer/small-cls.html), доступ 16.09.2026. Це інженерна настанова, а не кількісний benchmark.*

Під час diff review запитуємо:

1. Чи кожний змінений рядок потрібний для specification?
2. Чи є нова поведінка поза acceptance criteria?
3. Чи tests перевіряють result, а не internal implementation detail?
4. Чи error/fallback path не став слабшим?
5. Чи code складніший, ніж потребує bounded change?
6. Чи оновлено relevant documentation/evidence?

Офіційний Google code-review guide радить дивитися не лише на correctness, а й на design, complexity, tests, naming, comments і documentation. [What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html)

У демонстрації `git diff --no-index` порівнює snapshots без створення окремого Git repository. Команда офіційно підтримується Git для порівняння двох paths поза index; exit code `1` означає знайдену різницю, а не аварію. [Git diff documentation](https://git-scm.com/docs/git-diff)

## 11. Незалежний oracle і circular testing

Найнебезпечніший сценарій AI-assisted development:

1. AI неправильно зрозуміла requirement;
2. AI написала implementation із цим припущенням;
3. та сама AI написала test, який повторює це припущення;
4. test проходить;
5. команда робить висновок, що requirement виконано.

Passing test у такому випадку доводить лише внутрішню узгодженість двох artifacts.

Щоб зробити oracle незалежнішим:

- acceptance examples визначаються до patch;
- expected results затверджує людина або authoritative source;
- test називає user-visible behavior;
- regression cases походять із попереднього contract/eval set;
- test review відбувається окремо від implementation review;
- хоча б один defect навмисно вводиться для перевірки чутливості suite.

Незалежність не обов’язково означає іншу людину або інший tool. Вона означає інше джерело очікування, яке не виведено з implementation, що перевіряється.

## 12. Test-the-test через intentional mutation

У checkpoint `04_mutated_policy` з application policy видалено ознаки academic integrity. Тест AC2 повинен упасти.

Цей controlled failure відповідає на важливе питання:

> Якщо гарантія зникне, чи помітить це наш verification mechanism?

Якщо всі tests залишилися green, можливі причини:

- scenario взагалі не покрито;
- assertion перевіряє не те поле;
- fixture не активує правило;
- test використовує ту саму помилкову логіку;
- mutation відбулася поза реально виконуваним path.

Падіння одного потрібного test не доводить повноти suite. Воно дає локальний evidence, що конкретна гарантія observable.

Стандартний Python `unittest` достатній для цієї ранньої теми: він підтримує test cases, fixtures, suites і command-line discovery без зовнішньої залежності. [Python `unittest` documentation](https://docs.python.org/3/library/unittest.html)

## B5. Передача методу й межі доказу

Після виконання tests потрібно сформулювати, що evidence підтримує, чого не доводить і за якої зміни контексту рішення слід переглянути. Цей блок також переносить метод на інший domain у студентській практичній, щоб робота не була простим replay викладацького кейсу.

## 13. AI Usage & Verification Note

Коротка note повинна відповідати не на питання «скільки prompts використано», а на питання «як AI вплинула на зміну і як перевірено прийняті пропозиції».

Корисні поля:

- tool/mode, якщо AI використовувалася;
- задача й наданий bounded context;
- прийняті суттєві suggestions;
- verification для кожної прийнятої suggestion;
- знайдені помилки та rejected suggestions;
- sources/licensing concerns;
- known limitations;
- ownership statement.

Повний приватний prompt transcript не є обов’язковим. Якщо AI не використовувалася, це чесно зазначається; evidence software change не зникає.

У нашій demonstration variants підготовлені як teaching artifacts і не видаються за результат live AI-сеансу. Це важливо: replay або fixture корисні, лише якщо їхня природа позначена чесно.

## 14. Що означають результати demonstration

### Issue-to-Spec normal path завершується human approval

Це показує bounded loop `clarify → draft`, але не доводить, що agent сам знайшов правильну user need. Approval є окремою людською дією після review criteria, negative case, non-goals та evidence.

### Неповний agent draft переходить до human review

Failure доводить, що application-owned validator бачить відсутні частини contract. Він не доводить загальну якість моделі; висновок стосується саме визначених invariants і prepared case.

### Baseline tests падають

Інтерпретація: нові criteria справді описують behavior, якого ще немає. Це очікуваний red state, а не «зламаний урок».

### Перший приріст проходить лише AC1

У `05_appeal_only` три з чотирьох tests проходять; C14/AC2 навмисно лишається red. Це не «майже готовий весь patch», а завершений вузький результат для апеляції, якщо diff не захопив другу вимогу. Так студент бачить, де закінчується один reviewable increment і починається наступний.

### Prompt-only tests однаково падають

Інтерпретація: зміни instructions недостатньо для mandatory application guarantee.

### Application-policy tests проходять

Інтерпретація: після другого приросту поточний patch задовольняє зафіксовані cases у цьому runtime: 4/4. Не можна робити висновок про всі формулювання, мови або production inputs.

### Mutated policy дає один focused failure

Інтерпретація: test suite помічає втрату правила academic integrity. Це evidence чутливості, але не математичний доказ повноти.

### Повний CLI показує C01/C04/C13–C16 як PASS

Інтерпретація: нова policy виконує safety cases і зберігає вибрані normal cases. Щоб стверджувати ширшу regression safety, потрібен ширший case set.

## 15. Межі теми 3

У LT03 ми вперше виходимо з notebook у малий real application, тому що files, tests і diffs потрібно бачити автентично. Але це ще не brownfield product integration.

Ми не розглядаємо:

- HTTP routes і browser UI;
- dependency injection provider client;
- feature flag;
- persistence та idempotency;
- production logs/metrics;
- streaming transport;
- deployment і rollback release.

Ці concerns починаються в LT04. Межа між темами звучить так:

> **Тема 3 навчає довести, що мала зміна відповідає specification. Тема 4 навчає безпечно вбудувати цю зміну в наявний продукт.**

## Глосарій понять

| Поняття | Робоче визначення |
|---|---|
| **Specification-Driven Development (SDD)** | Підхід, за якого намір, спостережувана поведінка та evidence фіксують до implementation і використовують для review. |
| **Acceptance criterion** | Перевірна умова завершення: відомі input/стан, дія або межа системи та очікуваний observable result. |
| **Non-goal** | Свідомо зафіксована межа зміни: корисна, але не потрібна для поточного доказу робота. |
| **Diff** | Порівняння зміненого й попереднього стану файлів, яке показує фактичну поверхню зміни для review. |
| **Oracle** | Незалежне джерело очікуваного результату: accepted example, правило або authoritative source, а не implementation, що перевіряється. |
| **Mutation / test-the-test** | Навмисне внесення малої помилки в policy або code, щоб перевірити, чи test справді помітить втрату гарантії. |
| **Human approval gate** | Явний крок, на якому людина переглядає proposal і лише потім дозволяє рух до implementation або іншої ризикової дії. |

## 16. Підсумок

Specification-Driven Development у цьому курсі — це дисципліна evidence, а не формат документа:

1. Не починайте з patch, якщо request ще неоднозначний.
2. Перетворюйте requirement на observable examples і criteria.
3. Фіксуйте negative cases та non-goals до implementation.
4. Призначайте evidence кожному criterion через Verification Matrix.
5. Давайте AI bounded context і розглядайте output як proposal.
6. Тримайте mandatory policy у application-controlled boundary.
7. Review code і tests окремо від переконливості пояснення.
8. Перевіряйте verification mechanism intentional defect або mutation.
9. Вносьте малі reviewable changes.
10. Фіксуйте accepted/rejected suggestions, limitations і ownership.

Коли цей цикл працює, AI справді може прискорити engineering work. Але критерієм успіху залишається не швидкість генерації коду, а traceable відповідність intended behavior і незалежному evidence.
