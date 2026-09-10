# LT02 — матеріал для самостійного опрацювання

Це самодостатній матеріал для повторення або опрацювання після пропущеного заняття. Пояснення, таблиці, приклади, запуск notebooks, очікувані спостереження та recovery-підказки утворюють один маршрут; позначка extended означає додаткову глибину, а не приховану передумову.

## Результат заняття

Ви вмієте перетворити один LLM-виклик на обмежену програмну залежність: визначити контракт, перевірити structure і semantics, оцінити зміну prompt/context на fixed cases, зафіксувати delivery evidence та явно обробити failure. Результат LT02 — перевірений **proposal** (пропозиція моделі), а не виклик інструмента чи зміна даних.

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

1. **Залежність і контракт:** пояснити, чому `HTTP 200` і fluent output ще не є task success.
2. **Вхід і перевірений результат:** відділити instruction, trusted context і user data; пройти structural, semantic та policy gates.
3. **Оцінювання зміни:** порівняти A/B configurations на незмінних cases і сформулювати лише локальний висновок.
4. **Delivery, limits і failure:** спостерігати streaming/usage/latency, обрати token/timeout limits, класифікувати status, застосувати bounded retry, fallback або manual review та залишити safe trace.
5. **Eval verdict і межа LT02:** зібрати contract, eval і failure evidence; назвати, що доведено для proposal, а що стане окремим typed tool contract у LT04.

Кожен наступний блок використовує результат попереднього. Без контракту немає критерію validation; без validation немає надійного eval; без failure policy добрий eval не визначає runtime behavior; без спільного evidence package неможливо чесно сказати, що саме доведено. LT02 свідомо не викликає tools і не має side effect: цю межу, разом із ризиком і permission, вводить LT04.

## Мінімальний mental model

```text
text → tokens → context
→ probability distribution наступного token
→ послідовне генерування output
→ зовнішня application verification
```

- Fluent output не є доказом truth або business correctness.
- Context window — обмежений budget, а не database чи довготривала memory.
- `temperature=0` не слід трактувати як універсальну гарантію повної детермінованості.
- Поведінку визначає configuration bundle: model + instruction + context + examples + schema + policy + parameters.

## Джерела варіативності

| Джерело | Що фіксувати |
|---|---|
| model/deployment/backend | model або deployment identifier, доступну metadata |
| instruction/context/examples | version і provenance |
| schema/validators/policy | code/config version |
| parameters | temperature/reasoning/output settings, якщо підтримуються |
| provider/runtime | status, latency, attempt |

Reproducibility = versioning + fixed cases + recorded provider/model/configuration + regression eval, а не один parameter.

## LLM Integration Contract — checklist

- [ ] bounded task;
- [ ] allowed/prohibited input;
- [ ] trusted context;
- [ ] output schema;
- [ ] structural constraints;
- [ ] semantic/business rules;
- [ ] explicit statuses;
- [ ] timeout і bounded retry;
- [ ] fallback/human review;
- [ ] safe trace metadata.

## Не змішуйте шари

| Шар | Запитання |
|---|---|
| Instruction | Що модель має зробити? |
| Trusted context | Які контрольовані правила вона використовує? |
| User data | Який конкретний об’єкт обробляється? |
| Examples | Які candidate mappings показані? |
| Schema | Яку форму може перевірити програма? |
| Validator | Чи допустимі значення? |
| Policy | Що робити після success/failure? |

## Мінімальний Responses API contract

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

- `instructions` — стабільні правила application для поточного request;
- `input` — змінні дані користувача, а не policy;
- `text_format=Decision` — Pydantic-схема Structured Output;
- `output_parsed` — перевірений object, якщо generation завершена успішно;
- `max_output_tokens` — верхня межа response budget;
- `store=False` — вимкнення Response application-state storage, але не Zero Data Retention.

Після API-виклику все одно перевіряйте status, refusal/incomplete result, наявність parsed object, semantic correctness і application policy. Якщо використовуєте `previous_response_id`, актуальні instructions потрібно передати повторно або відновити на рівні application.

## Structural vs semantic

- **Structural:** JSON parsable; fields/types/enums/lengths допустимі.
- **Semantic:** values відповідають input evidence і business rules.

Valid JSON може бути неправильним рішенням.

### Чотири gates

1. parsing/structure;
2. internal consistency;
3. grounding/evidence;
4. business/action policy.

Structured output не гарантує factual correctness, completeness, safety або правильну product action.

## Наскрізний case contract LT01 → LT02

Перші шість cases і labels не змінюються між лекціями. У LT02 ми додаємо до них schema, validation, eval і failure policy.

| Case | Скорочений зміст | Expected label |
|---|---|---|
| C01 | посилання на Zoom | `schedule_access` |
| C02 | строк першої лабораторної | `assignment_deadline` |
| C03 | кнопка Moodle не реагує | `technical_problem` |
| C04 | пояснення 12 балів | `grading` |
| C05 | довідка про навчання | `administrative` |
| C06 | нечітка проблема з курсом | `human_review` |
| C07 | не вдається увійти в Moodle, а дедлайн завантаження роботи — сьогодні | `human_review` |

C07 — перший новий ambiguous case LT02. C08–C12 використовуються для structural, semantic і provider failures.

### C07 через чотири validation gates

Модель має повернути schema-valid object із `category=human_review`, `requires_human=true` та evidence «Не можу увійти» і «дедлайн … сьогодні». Так форма вже узгоджена з ручним маршрутом; policy verdict `manual_review` додатково фіксує, що application не виконує автоматичної дії.

1. **Structure:** поля й типи допустимі — gate проходить.
2. **Internal consistency:** category узгоджується з наведеним evidence — gate може пройти.
3. **Grounding:** фраза про Moodle справді є в input — gate проходить.
4. **Business/action policy:** звернення одночасно описує втрату доступу і терміновий дедлайн; одного автоматичного route недостатньо — gate не проходить.

Тут важливо не змішати два рівні. `category=human_review` — поле структурованого proposal моделі; `policy_verdict=manual_review` — рішення application не виконувати автоматичну дію й передати звернення людині. Отже, `schema-valid` описує форму, а `product-accepted` — фінальне рішення системи після всіх gates. Згенероване моделлю поле `confidence` не замінює цю перевірку.

## Experiment Card

1. Baseline configuration:
2. Одна контрольована зміна:
3. Що лишається незмінним:
4. Fixed cases і expected behavior:
5. Metric:
6. Result:
7. Local conclusion:
8. Limitations:

Уникайте prompt overfitting: development cases допомагають змінювати configuration, а check/held-out cases перевіряють, чи покращення переноситься. Навіть смислово еквівалентне форматування prompt може змінити результат, тому один шаблон і один запуск не доводять стабільності. Фіксуйте provider/model/version, перевіряйте кілька правдоподібних формулювань і формулюйте висновок лише в межах фактично перевірених cases ([Sclar et al., ICLR 2024](https://proceedings.iclr.cc/paper_files/paper/2024/hash/6c0e99d736da621403018ca7b32b1a4d-Abstract-Conference.html)).

### Коли доречний LLM-as-a-Judge

LLM-as-a-Judge може бути додатковим оцінювачем для критеріїв на кшталт ясності або релевантності пояснення. Спочатку application виконує точні schema, allowlist, grounding і policy checks; лише потім judge порівнює допустимі candidates за видимою rubric. Його ranking є advisory evidence, а не ground truth: зберігайте case, rubric, model/version і порядок candidates, перевіряйте agreement із human labels та відправляйте некоректний judge output на `manual_review`. Практичний сценарій: [ранжування відповідей через LLM-judge](MODEL_JUDGE_RANKING_EXTENSION.md).

## Delivery evidence: streaming, usage і межі

Streaming може дати перший token раніше, але не доводить semantic correctness остаточного результату. У Notebook 4 спостерігайте час до першого token (TTFT), загальну latency, final status і usage. Ці дані потрібні, щоб application мала обмеження часу й token budget; вони не замінюють structural, semantic або policy validation.

Зафіксуйте provider, model, endpoint і configuration для кожного live observation. Основний маршрут — direct OpenAI. Для звичайного Chat Completions виклику можна використати OpenRouter через OpenAI-compatible client; це не означає parity із Responses API або streaming events. Ollama — локальний fallback, коли paid route недоступний. Не робіть висновок про «найкращу» модель із одного запуску або лише з меншої latency.

## Acceptance dimensions

Однієї accuracy недостатньо. Перевіряйте task correctness, abstention/human review, structure, semantics, consistency, latency, cost/token budget, privacy і failure behavior.

## Матриця інтерпретації результату

| Спостереження/status | Що це означає | Безпечний наступний крок |
|---|---|---|
| schema-valid + semantics-valid | candidate success | перевірити product policy й лише тоді accept |
| `invalid_structure` | structural failure | bounded repair/retry або fallback |
| `invalid_semantics` | task failure попри можливий HTTP 200 | config change, fallback або human review |
| `refusal` | явний non-success | зберегти refusal status; діяти за policy |
| `incomplete` | partial result не є success | перевірити reason; не використовувати як готовий result |
| `timeout` / `rate_limited` / `provider_unavailable` | operational failure | bounded retry, Ollama/alternative provider або review |

Запам’ятайте: `HTTP 200`, правильний JSON і task success — три різні твердження.

## Failure/Fallback Table

| Status | Retryable? | Безпечний наступний крок |
|---|---|---|
| `invalid_structure` | іноді, bounded | repair або human review |
| `invalid_semantics` | не сліпо | human review/config change |
| `refusal` | залежить від policy | явний refusal/review |
| `timeout` / `rate_limited` | так, bounded | retry later/fallback |
| `provider_unavailable` | обмежено | Ollama/alternative provider/review |

## Safe trace

Зберігайте лише необхідне: `request_id`, `mode`, `config_version`, `status`, `latency_ms`, `attempt`. Не логувати API keys. Сирі персональні дані не потрапляють у repository.

## Короткий глосарій

- **Token / context window:** частина тексту, яку обробляє LLM / обмежений бюджет context одного виклику.
- **Configuration bundle:** model/version, instruction, context, examples, schema, policy і parameters, версію яких потрібно зберігати.
- **API client:** Python-бібліотека для API-звернення; вона не є model.
- **Transport success / task success:** технічно успішний запит / результат, що виконав критерій задачі.
- **Trust boundary:** поділ trusted rules/context і untrusted user data.
- **Structured output / schema:** машинно-перевірюваний result / опис його допустимої форми.
- **Structural / semantic validation:** перевірка форми / змісту, evidence та policy.
- **Fixed, negative, regression case:** сталий приклад / безпечне відхилення / case для повторної перевірки після зміни.
- **Eval / metric:** перевірка на cases / вимірювання однієї властивості behavior.
- **Failure taxonomy:** різні status для різних failures, а не один `except`.
- **Proposal / typed tool contract:** перевірена структурована пропозиція моделі / окремий контракт аргументів інструмента, який application валідуватиме у LT04 перед дією.
- **Batch API / `custom_id`:** asynchronous offline job для незалежних запитів / стабільний ключ для зіставлення input та output, коли порядок не гарантує відповідності. Це extended OpenAI-only матеріал.
- **Live observation:** response, отриманий від явно зафіксованих provider, model і configuration; його не узагальнюють на всі моделі.

## Exit ticket

- Bounded task:
- Одна гарантія вашого LLM contract:
- Один negative case:
- Одна semantic rule:
- Один fallback:

## Самостійне відтворення notebooks

Нижче наведено самостійний порядок запуску, expected observations і recovery. Перед першим стартом виконайте [інструкцію доступу та базового ПЗ](../../setup/access-and-software-setup.md), а потім [налаштування середовища](../../setup/environment-setup.md); за потреби повертайтеся до конкретного notebook, а не до викладацького сценарію демонстрації.

Кожний notebook є незалежною session: відкривайте його окремо й виконуйте `Restart Kernel → Run All`, не покладаючись на variables з попереднього файла.

1. Виконайте [Notebook 1](notebooks/01_contract_and_validation.ipynb): C08 має зупинитися на structure, C09 — пройти schema й бути відхиленим наступними gates.
2. Виконайте [Notebook 2](notebooks/02_prompt_context_eval.ipynb): змініть лише один control layer, а provider/model, cases і grader залиште незмінними.
   Після Experiment Card дайте відповідь: який критерій можна передати judge як advisory signal, а який має лишитися детермінованим?
3. Виконайте [Notebook 3](notebooks/03_failures_retry_fallback.ipynb): для кожного status назвіть bounded retry, fallback або review.
4. Виконайте core cells [Notebook 4](notebooks/04_streaming_usage_and_routing.ipynb): terminal status, TTFT, total latency, usage і token budget. Routing, cache, browser transport і cost calculator є extended. Operational metrics не доводять semantic correctness.
5. [Notebook 5](notebooks/05_batch_api_lifecycle.ipynb) є extended: `completed` batch не скасовує validation кожного record.

Якщо live provider не налаштований, не підміняйте output підготовленим JSON. Використайте задокументований Ollama alternative або виконайте deterministic failure/validation cells. Після кожного важливого output запишіть: що спостерігалось, який gate виніс verdict і яке engineering decision з цього випливає.

### Самоперевірка

1. Чому `HTTP 200` не означає task success?
2. Які чотири gates відділяють parsed object від product action?
3. Чому C07 отримує `manual_review`, навіть якщо JSON і evidence коректні?
4. Коли retry доречний, а коли він лише повторює semantic failure?
5. Який компонент contract потрібно версіонувати після зміни model, schema або fallback?
6. Чому `completed` batch усе одно потребує перевірки кожного result record?

**Приклад правильного міркування:** C07 може пройти structure, consistency і grounding, але не business/action policy, бо поєднує втрату доступу й дедлайн без одного безпечного route. Тому `schema-valid` результат не стає `product-accepted`, а application повертає `manual_review`.

## Де читати далі

Повний погоджений список відкритих джерел зібрано в [єдиній бібліографії курсу](../../../course/recommended-literature.md#основна). Claim-specific посилання залишено безпосередньо біля відповідних пояснень у тексті лекції.
