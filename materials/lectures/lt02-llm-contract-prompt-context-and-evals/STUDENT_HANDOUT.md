# LLM як програмна залежність: контракт, перевірка та eval

Це самодостатній матеріал для повторення або опрацювання після пропущеного заняття. Пояснення, таблиці, приклади, запуск notebooks (робочі зошити), очікувані спостереження та recovery-підказки (підказки з відновлення) утворюють один маршрут; позначка extended (розширений) означає додаткову глибину, а не приховану передумову.

## Результат заняття

Ви навчитеся перетворювати один виклик LLM на обмежену програмну залежність: визначати контракт, перевіряти структуру й зміст, оцінювати зміну prompt/context на fixed cases (незмінному наборі випадків), фіксувати delivery evidence (свідчення доставлення відповіді) та явно обробляти failure (збій). Результат теми — перевірений **proposal (пропозиція моделі)**, а не виклик інструмента чи зміна даних.

## Головна послідовність

```text
bounded task
→ instruction + trusted context + user data
→ structured output
→ structural validation
→ semantic/business validation
→ policy verdict: accept | manual_review | retry | fallback
→ safe evidence
→ verified proposal
```

## П’ять блоків маршруту

1. **Залежність і контракт:** пояснити, чому `HTTP 200` і fluent output (плавно сформульований результат) ще не є task (задача) success.
2. **Вхід і перевірений результат:** відділити instruction (інструкція), trusted context і user data (дані); пройти structural (структурний), semantic (семантичний) та policy (політика) gates.
3. **Оцінювання зміни:** порівняти A/B configurations (конфігурації) на незмінних cases (випадки) і сформулювати лише локальний висновок.
4. **Delivery (доставлення результату), limits (обмеження) і failure (збій):** спостерігати streaming/usage/latency (потокове передавання, використання та затримка), обрати token/timeout limits (обмеження), класифікувати status (стан), застосувати bounded retry (обмежена повторна спроба), fallback (запасний маршрут) або manual review (ручна перевірка) та залишити safe (безпечний) trace.
5. **Eval verdict (висновок оцінювання) і межа теми:** зібрати contract (контракт), eval (оцінювання) і failure evidence (свідчення збою); назвати, що доведено для proposal (пропозиція), а що потребуватиме окремого typed tool contract (контракту інструмента) в наступній темі про інтеграцію.

Кожен наступний блок використовує результат попереднього. Без контракту немає критерію validation (перевірка); без validation (перевірка) немає надійного eval (оцінювання); без failure policy (правила дій у разі збою) добрий eval (оцінювання) не визначає runtime behavior (поведінку під час виконання); без спільного evidence package (набору свідчень) неможливо чесно сказати, що саме доведено. У цій темі модель свідомо не викликає tools (інструменти) і не має side effect (побічної дії): ризик, permission (дозвіл) і виконання дії з’являться в наступній темі про інтеграцію.

## Мінімальний mental model

```text
text → tokens → context
→ probability distribution наступного token
→ послідовне генерування output
→ зовнішня application verification
```

- Fluent output (плавно сформульований результат) не є доказом truth (істинність) або business (бізнесовий) correctness.
- context window (вікно контексту) — обмежений budget (ліміт), а не database (база даних) чи довготривала memory.
- `temperature=0` не слід трактувати як універсальну гарантію повної детермінованості.
- Поведінку визначає configuration bundle (набір налаштувань): model + instruction (інструкція) + context + examples (приклади) + schema + policy (політика) + parameters.

## Джерела варіативності

| Джерело | Що фіксувати |
|---|---|
| model/deployment/backend (модель, розгортання та серверна частина) | model або deployment identifier (ідентифікатор розгортання), доступну metadata (метадані) |
| instruction/context/examples (інструкція, контекст і приклади) | version (версія) і provenance (походження) |
| schema/validators/policy (схема даних, валідатори та політика) | code/config version (версія конфігурації) |
| parameters (параметри) | temperature/reasoning/output settings (налаштування), якщо підтримуються |
| provider/runtime (провайдер і середовище виконання) | status (стан), latency (затримка), attempt (спроба) |

Reproducibility (відтворюваність) = versioning (версіювання) + fixed cases (незмінний набір випадків) + recorded (зафіксований) provider/model/configuration (провайдер, модель і конфігурація) + regression eval (регресійне оцінювання), а не один parameter.

## LLM Integration Contract (контракт інтеграції великої мовної моделі) — checklist (контрольний список)

- [ ] bounded task (обмежена задача);
- [ ] allowed/prohibited input (вхідні дані);
- [ ] trusted context;
- [ ] output schema;
- [ ] structural constraints (структурні обмеження);
- [ ] semantic/business rules (бізнес-правила);
- [ ] explicit statuses (явно визначені стани);
- [ ] timeout (граничний час очікування) і bounded retry (обмежена повторна спроба);
- [ ] fallback/human review (запасний маршрут або перевірка людиною);
- [ ] safe trace (безпечний журнал перебігу) metadata.

## Не змішуйте шари

| Шар | Запитання |
|---|---|
| Instruction (інструкція) | Що модель має зробити? |
| trusted context | Які контрольовані правила вона використовує? |
| User data (дані) | Який конкретний об’єкт обробляється? |
| Examples (приклади) | Які candidate mappings (запропоновані відповідності) показані? |
| Schema | Яку форму може перевірити програма? |
| Validator (валідатор) | Чи допустимі значення? |
| Policy (політика) | Що робити після success/failure (успіх або збій)? |

## Мінімальний Responses API contract (контракт API)

```python
response = client.responses.parse(
    model=MODEL,
    instructions=APP_INSTRUCTIONS,
    input=case_text,
    text_format=Decision,
    max_output_tokens=300,
    store=False,
)

decision = response.output_parsed
```

- `instructions` (інструкції) — стабільні правила application (застосунок) для поточного request (запит);
- `input` (вхідні дані) — змінні дані користувача, а не policy (політика);
- `text_format=Decision` — Pydantic-схема Structured Output (структурований результат);
- `output_parsed` — перевірений object (об’єкт), якщо generation завершена успішно;
- `max_output_tokens` — верхня межа response budget (ліміт обсягу відповіді);
- `store=False` — вимкнення Response (відповідь) application-state storage, але не Zero Data (дані) Retention.

Після API-виклику все одно перевіряйте status (стан), refusal/incomplete result, наявність parsed object (об’єкт), semantic correctness (змістова правильність) і application (застосунок) policy. Якщо використовуєте `previous_response_id`, актуальні instructions (інструкції) потрібно передати повторно або відновити на рівні application.

## Structural (структурний) vs semantic (семантичний)

- **Structural (структурний):** JSON (структуровані дані JSON) parsable; fields/types/enums/lengths допустимі.
- **Semantic (семантичний):** values відповідають input evidence (свідчення про вхідні дані) і business (бізнесовий) rules.

Valid JSON (структуровані дані JSON) може бути неправильним рішенням.

### Чотири gates (контрольні рубежі)

1. parsing/structure;
2. internal consistency (узгодженість);
3. grounding/evidence;
4. business/action policy.

Structured output (структурований результат) не гарантує factual correctness (правильність), completeness, safety або правильну product (продукт) action.

## Як розвивається наскрізний приклад

Перші шість cases (випадки) і labels (підписи) переходять із попередньої теми без змін. Тепер до них додаються schema, validation (перевірка), eval (оцінювання) і failure policy (правила дій у разі збою).

| Case (випадок) | Скорочений зміст | expected label (очікувана категорія) |
|---|---|---|
| C01 | посилання на Zoom | `schedule_access` |
| C02 | строк першої лабораторної | `assignment_deadline` |
| C03 | кнопка Moodle не реагує | `technical_problem` |
| C04 | пояснення 12 балів | `grading` (оцінювання) |
| C05 | довідка про навчання | `administrative` |
| C06 | нечітка проблема з курсом | `human_review` |
| C07 | не вдається увійти в Moodle, а дедлайн завантаження роботи — сьогодні | `human_review` |

C07 — перший новий ambiguous case (неоднозначний випадок). C08–C12 використовуються для структурних, змістових і провайдерських збоїв.

### C07 через чотири validation gates (контрольні рубежі перевірки)

Модель має повернути schema-valid object (об’єкт) із `category=human_review`, `requires_human=true` та evidence (свідчення) «Не можу увійти» і «дедлайн … сьогодні». Так форма вже узгоджена з ручним маршрутом; policy verdict (висновок про дотримання правил) `manual_review` додатково фіксує, що application (застосунок) не виконує автоматичної дії.

1. **Structure (структура):** поля й типи допустимі — gate (контрольний рубіж) проходить.
2. **Internal consistency (узгодженість):** category (категорія) узгоджується з наведеним evidence (свідчення) — gate (контрольний рубіж) може пройти.
3. **Grounding:** фраза про Moodle справді є в input (вхідні дані) — gate (контрольний рубіж) проходить.
4. **Business/action policy (політика):** звернення одночасно описує втрату доступу і терміновий дедлайн; одного автоматичного route (маршрут) недостатньо — gate (контрольний рубіж) не проходить.

Тут важливо не змішати два рівні. `category=human_review` — поле структурованого proposal (пропозиція) моделі; `policy_verdict=manual_review` — рішення application (застосунок) не виконувати автоматичну дію й передати звернення людині. Отже, `schema-valid` описує форму, а `product-accepted` — фінальне рішення системи після всіх gates. Згенероване моделлю поле `confidence` не замінює цю перевірку.

## Experiment (експеримент) Card

1. Baseline configuration (базова конфігурація):
2. Одна контрольована зміна:
3. Що лишається незмінним:
4. Fixed cases (незмінний набір випадків) і expected behavior (очікувана поведінка):
5. Metric:
6. Result:
7. Local conclusion (локальний висновок):
8. Limitations:

Уникайте prompt overfitting: development cases (випадки) допомагають змінювати configuration (конфігурація), а check/held-out cases (випадки) перевіряють, чи покращення переноситься. Навіть смислово еквівалентне форматування prompt може змінити результат, тому один шаблон і один запуск не доводять стабільності. Фіксуйте provider/model/version, перевіряйте кілька правдоподібних формулювань і формулюйте висновок лише в межах фактично перевірених cases (випадки) ([Sclar et al., ICLR 2024](https://proceedings.iclr.cc/paper_files/paper/2024/hash/6c0e99d736da621403018ca7b32b1a4d-Abstract-Conference.html)).

### Коли доречний LLM-as-a-Judge (велика мовна модель у ролі судді)

LLM-as-a-Judge (велика мовна модель у ролі судді) може бути додатковим оцінювачем для критеріїв на кшталт ясності або релевантності пояснення. Спочатку application (застосунок) виконує точні schema, allowlist, grounding і policy checks (перевірки правил застосунку); лише потім judge (суддя) порівнює допустимі candidates (кандидати) за видимою rubric. Його ranking (ранжування) є advisory evidence (свідчення), а не ground truth (еталонна правильна відповідь): зберігайте case (випадок), rubric (рубрика), model/version і порядок candidates (кандидати), перевіряйте agreement із human labels (підписи) та відправляйте некоректний judge output (результат оцінювання моделлю) на `manual_review`. Практичний сценарій: [ранжування відповідей через LLM-judge](MODEL_JUDGE_RANKING_EXTENSION.md).

## Delivery evidence (свідчення доставлення відповіді): streaming (потокове передавання), usage (використання) і межі

Streaming (потокове передавання) може дати перший token (токен) раніше, але не доводить semantic correctness (семантичну правильність) остаточного результату. У Notebook (робочий зошит) 4 спостерігайте time to first token (час до першого токена, TTFT), загальну latency (затримку), final status (кінцевий стан) і usage (використання). Ці дані потрібні, щоб application (застосунок) мала обмеження часу й token budget (ліміт токенів); вони не замінюють structural (структурну), semantic (семантичну) або policy validation (перевірку політик).

Зафіксуйте provider (провайдер), model, endpoint (кінцева точка API) і configuration (конфігурація) для кожного live (у режимі реального виклику) observation. Notebook (робочий зошит) 4 окремо показує OpenAI typed (типізований) Responses stream (потік) і runnable Chat Completions stream (потік) для direct OpenAI або OpenRouter. Другий шлях порівнює incremental delivery (доставлення результату), але не означає parity (еквівалентність) подій, usage (використання) або caching. Ollama — локальний fallback (запасний маршрут), коли paid route (маршрут) недоступний. Не робіть висновок про «найкращу» модель із одного запуску або лише з меншої latency.

## Acceptance dimensions

Однієї accuracy (точності) недостатньо. Перевіряйте task correctness (правильність виконання задачі), abstention/human review (відмову від відповіді або перевірку людиною), structure (структуру), semantics (семантику), consistency (узгодженість), latency (затримку), cost/token budget (вартість і ліміт токенів), privacy (приватність) і failure behavior (поведінку під час збою).

## Матриця інтерпретації результату

| Спостереження/status | Що це означає | Безпечний наступний крок |
|---|---|---|
| schema-valid + semantics-valid | candidate (кандидат) success | перевірити product policy (правила продукту) й лише тоді accept |
| `invalid_structure` | structural failure (структурний збій) | bounded repair/retry (обмежене виправлення або повторна спроба) чи fallback (запасний маршрут) |
| `invalid_semantics` | task failure (невиконання задачі) попри можливий HTTP (протокол передавання гіпертексту) 200 | config (конфігурація) change, fallback (запасний маршрут) або human review (перевірка людиною) |
| `refusal` (відмова) | явний non-success | зберегти refusal status (стан відмови); діяти за policy (політика) |
| `incomplete` | partial result не є success | перевірити reason; не використовувати як готовий result |
| `timeout` (граничний час очікування) / `rate_limited` / `provider_unavailable` | operational failure (збій) | bounded retry (обмежена повторна спроба), Ollama/alternative provider (провайдер) або review (огляд) |

Запам’ятайте: `HTTP 200`, правильний JSON (структуровані дані JSON) і task success — три різні твердження.

## Failure/Fallback (збій і запасний маршрут) Table

| Status (стан) | Retryable? | Безпечний наступний крок |
|---|---|---|
| `invalid_structure` | іноді, bounded (обмежений) | repair або human review (перевірка людиною) |
| `invalid_semantics` | не сліпо | human review (перевірка людиною)/config change (перевірка людиною або зміна конфігурації) |
| `refusal` (відмова) | залежить від policy (політика) | явний refusal/review |
| `timeout` (граничний час очікування) / `rate_limited` | так, bounded (обмежений) | retry (повторна спроба) later/fallback |
| `provider_unavailable` | обмежено | Ollama/alternative provider/review |

## Safe trace (безпечний журнал перебігу)

Зберігайте лише необхідне: `request_id`, `mode`, `config_version`, `status` (стан), `latency_ms`, `attempt` (спроба). Не логувати API (програмний інтерфейс) keys. Сирі персональні дані не потрапляють у repository.

## Короткий глосарій

- **Token (токен) / context window (вікно контексту):** частина тексту, яку обробляє LLM / обмежений бюджет context одного виклику.
- **configuration bundle (набір налаштувань):** model/version, instruction (інструкція), context, examples (приклади), schema, policy (політика) і parameters (параметри), версію яких потрібно зберігати.
- **API client (клієнт API):** Python-бібліотека для API-звернення; вона не є model.
- **transport success / task success:** технічно успішний запит / результат, що виконав критерій задачі.
- **Trust boundary (межа довіри):** поділ trusted (довірений) rules/context і untrusted user data.
- **Structured output (структурований результат) / schema:** машинно-перевірюваний result / опис його допустимої форми.
- **Structural (структурний) / semantic validation (змістова перевірка):** перевірка форми / змісту, evidence (свідчення) та policy.
- **Fixed (незмінний), negative, regression case (приклад для регресійної перевірки):** сталий приклад / безпечне відхилення / case (випадок) для повторної перевірки після зміни.
- **Eval (оцінювання) / metric:** перевірка на cases (випадки) / вимірювання однієї властивості behavior.
- **Failure taxonomy (класифікація збоїв):** різні status (стан) для різних failures (збої), а не один `except`.
- **Proposal (пропозиція) / typed tool contract (контракт інструмента):** перевірена структурована пропозиція моделі / окремий контракт аргументів інструмента, який application (застосунок) перевірятиме в наступній темі перед дією.
- **Batch API (інтерфейс пакетної обробки) / `custom_id`:** asynchronous offline job (відкладене завдання) для незалежних запитів / стабільний ключ для зіставлення input (вхідні дані) та output (результат), коли порядок не гарантує відповідності. Це extended (розширений) OpenAI-specific lifecycle (життєвий цикл); Notebook (робочий зошит) 5 окремо показує runnable синхронну OpenAI/OpenRouter queue як порівнюване рішення, а не Batch API (інтерфейс пакетної обробки) parity.
- **Live (у режимі реального виклику) observation:** response (відповідь), отриманий від явно зафіксованих provider (провайдер), model і configuration (конфігурація); його не узагальнюють на всі моделі.

## Exit ticket

- Bounded task (обмежена задача):
- Одна гарантія вашого LLM contract (контракт великої мовної моделі):
- Один negative case (випадок):
- Одна semantic rule (змістове правило):
- Один fallback (запасний маршрут):

## Самостійне відтворення notebooks (робочі зошити)

Нижче наведено самостійний порядок запуску, expected observations (очікувані спостереження) і recovery. Перед першим стартом виконайте [інструкцію доступу та базового ПЗ](../../setup/access-and-software-setup.md), а потім [налаштування середовища](../../setup/environment-setup.md); за потреби повертайтеся до конкретного notebook (робочий зошит), а не до викладацького сценарію демонстрації.

Кожний notebook (робочий зошит) є незалежною session (сеанс): відкривайте його окремо й виконуйте `Restart Kernel → Run All`, не покладаючись на variables з попереднього файла.

1. Виконайте [Notebook 1](notebooks/01_contract_and_validation.ipynb): C08 має зупинитися на structure (структура), C09 — пройти schema й бути відхиленим наступними gates.
2. Виконайте [Notebook 2](notebooks/02_prompt_context_eval.ipynb): змініть лише один control (контроль) layer, а provider/model, cases (випадки) і grader (оцінювач) залиште незмінними.
   Після Experiment (експеримент) Card дайте відповідь: який критерій можна передати judge (суддя) як advisory signal, а який має лишитися детермінованим?
3. Виконайте [Notebook 3](notebooks/03_failures_retry_fallback.ipynb): для кожного status (стан) назвіть bounded retry (обмежена повторна спроба), fallback (запасний маршрут) або review.
4. Виконайте основні комірки [Notebook 4](notebooks/04_streaming_usage_and_routing.ipynb): terminal status (підсумковий стан), TTFT (час до першого токена), total latency (загальна затримка), usage (використання) і token budget (ліміт токенів). Routing (маршрутизація), cache, browser transport (транспорт браузера) і cost calculator (калькулятор витрат) є додатковими. Operational metrics (операційні показники) не доводять semantic correctness (змістову правильність).
5. [Notebook 5](notebooks/05_batch_api_lifecycle.ipynb) є extended (розширений): `completed` batch (пакетна обробка) не скасовує validation (перевірка) кожного record.

Якщо live provider (провайдер у режимі реального виклику) не налаштований, не підміняйте output (результат) підготовленим JSON. Використайте задокументований Ollama alternative або виконайте deterministic (детермінований) failure/validation cells. Після кожного важливого output (результат) запишіть: що спостерігалось, який gate (контрольний рубіж) виніс verdict (висновок) і яке engineering decision (інженерне рішення) з цього випливає.

### Самоперевірка

1. Чому `HTTP 200` не означає task success?
2. Які чотири gates (контрольні рубежі) відділяють parsed object (об’єкт) від product (продукт) action?
3. Чому C07 отримує `manual_review`, навіть якщо JSON (структуровані дані JSON) і evidence (свідчення) коректні?
4. Коли retry (повторна спроба) доречний, а коли він лише повторює semantic failure (змістовий збій)?
5. Який компонент contract (контракт) потрібно версіонувати після зміни model, schema або fallback (запасний маршрут)?
6. Чому `completed` batch (пакетна обробка) усе одно потребує перевірки кожного result record (запис)?

**Приклад правильного міркування:** C07 може пройти structure (структура), consistency (узгодженість) і grounding, але не business/action policy (політика), бо поєднує втрату доступу й дедлайн без одного безпечного route. Тому `schema-valid` результат не стає `product-accepted`, а application (застосунок) повертає `manual_review`.

## Де читати далі

Повний погоджений список відкритих джерел зібрано в [єдиній бібліографії курсу](../../../course/recommended-literature.md#основна). Claim-specific посилання залишено безпосередньо біля відповідних пояснень у тексті лекції.
