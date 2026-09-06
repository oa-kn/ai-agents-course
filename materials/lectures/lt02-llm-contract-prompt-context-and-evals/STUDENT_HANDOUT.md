# LT02 — матеріал для самостійного опрацювання

Це самодостатній матеріал для повторення або опрацювання після пропущеного заняття. Пояснення, таблиці, приклади, запуск notebooks, очікувані спостереження та recovery-підказки утворюють один маршрут; позначка extended означає додаткову глибину, а не приховану передумову.

## Результат заняття

Ви вмієте перетворити один LLM-виклик на обмежену програмну залежність: визначити контракт, перевірити structure і semantics, оцінити зміну prompt/context на fixed cases та явно обробити failure.

## Головна послідовність

```text
bounded task
→ instruction + trusted context + user data
→ structured output
→ structural validation
→ semantic/business validation
→ accept | retry | fallback | human review
→ safe evidence
```

## П’ять блоків маршруту

1. **Залежність і контракт:** пояснити, чому `HTTP 200` і fluent output ще не є task success.
2. **Вхід і перевірений результат:** відділити instruction, trusted context і user data; пройти structural, semantic та policy gates.
3. **Оцінювання зміни:** порівняти A/B configurations на незмінних cases і сформулювати лише локальний висновок.
4. **Failure і відновлення:** класифікувати status, обрати bounded retry, fallback або human review та залишити safe trace.
5. **Evidence і специфікація:** зібрати contract, eval і failure evidence та підготувати гарантії для LT03.

Кожен наступний блок використовує результат попереднього. Без контракту немає критерію validation; без validation немає надійного eval; без failure policy добрий eval не визначає runtime behavior; без спільного evidence package спостереження не стають специфікацією.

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
| C07 | repo недоступний і Moodle повертає 500 | `human_review` |

C07 — перший новий ambiguous case LT02. C08–C12 використовуються для structural, semantic і provider failures.

### C07 через чотири validation gates

Модель може повернути schema-valid object із `category=technical_problem`, `requires_human=false` та evidence «Moodle повертає 500».

1. **Structure:** поля й типи допустимі — gate проходить.
2. **Internal consistency:** category узгоджується з наведеним evidence — gate може пройти.
3. **Grounding:** фраза про Moodle справді є в input — gate проходить.
4. **Business/action policy:** звернення одночасно описує недоступний repository і Moodle 500; одного автоматичного route недостатньо — gate не проходить.

Application повертає `human_review`. Отже, `schema-valid` описує форму, а `product-accepted` — фінальне рішення системи після всіх gates. Згенероване моделлю поле `confidence` не замінює цю перевірку.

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

## Практичні завдання під час заняття

Це 31-хвилинна формативна робота в трьох notebooks. Live-модель бажана, але доступ до paid provider не визначає завершення: без нього оберіть Ollama або виконайте deterministic validation/failure cells і чесно позначте live observation як `not run`. Підготуйте один спільний evidence package: виправлений result, Experiment Card, Failure/Fallback Table і вертикальний contract slice.

### 1. Відрізніть два відхилення — 8 хв

У `01_contract_and_validation.ipynb` передбачте gate для C08 і C09. Запустіть cells та виправте result так, щоб він пройшов structural і semantic validation, не послаблюючи schema чи business rule.

**Evidence:** для обох cases запишіть gate, причину verdict і допустиму зміну. **Успіх:** C08 зупиняється структурно, C09 — після schema; виправлення не послаблює contract. **Recovery:** якщо notebook не запускається, використайте наведені failure objects і вручну пройдіть ті самі gates.

### 2. Проведіть контрольований A/B-експеримент — 10 хв

У `02_prompt_context_eval.ipynb` заповніть Experiment Card: baseline A, одну зміну в B, незмінні provider/model і cases, metric, локальний висновок і limitation. Відокремте observed live result від твердження про всі моделі.

**Evidence:** заповнена картка з прогнозом і observed/not-run status. **Успіх:** між A і B змінено рівно один control layer, а висновок обмежено fixed cases. **Recovery:** якщо live call недоступний, опишіть дизайн експерименту та очікуваний decision rule без вигаданих результатів.

### 3. Призначте policy, а не `except` — 8 хв

У `03_failures_retry_fallback.ipynb` заповніть Failure/Fallback Table для C09, C11 і C12: retryability, ліміт спроб і чесний user-visible result. Для C09 поясніть, чому identical retry не є виправленням policy.

**Evidence:** три рядки таблиці з terminal status. **Успіх:** semantic failure не отримує сліпого retry, transient failures мають bounded attempt budget, а кожен exit має user-visible result. **Recovery:** якщо provider failure неможливо відтворити, використайте позначену application-level failure injection notebook.

### 4. Зберіть вертикальний зріз — 5 хв

На одному case запишіть bounded task, output schema, negative case, semantic rule і fallback. Це компактний contract, а не новий застосунок або лабораторна.

**Evidence:** один узгоджений contract slice. **Успіх:** усі п’ять елементів стосуються одного case і не суперечать попереднім verdicts. **Recovery:** якщо елемент не виводиться з evidence, позначте `missing evidence` і сформулюйте наступний check.

**Готово, коли:** усі чотири artifacts пов’язані з тими самими cases; для кожного є observed evidence або чесний `not run`; фінальний verdict називає acceptance criterion, limitation і наступну дію.

### 5. Extended/self-study: offline Batch API, streaming і routing

У `05_batch_api_lifecycle.ipynb` створіть JSONL для synthetic cases, запустіть один batch і збережіть локальний `batch_id`. Пізніше у новій session отримайте status з сервера, а після завершення — output/error package. Зіставляйте records за `custom_id`, а не за порядком рядків, і для кожного record застосуйте той самий validation/fallback disposition, що й для звичайного виклику. Batch доречний для незалежних нічних evals, масової класифікації або embeddings; він не є шляхом для чату чи interactive agent, бо completion може тривати до 24 годин.

Потім виконайте demo cells: `task kind → fast/main + max_output_tokens`, GET/POST transport choice і flat cost estimate на synthetic usage. За явної згоди виконайте live stream та запишіть TTFT, total latency, input/output/reasoning tokens, доступні cache metrics, terminal status і estimated cost за актуальним pricing snapshot. Не робіть висновок «більша модель завжди краща» з одного run і не вважайте відсутність cache hit помилкою. Live Batch submission не є обов’язковою вправою: він потребує повторної перевірки поточних pricing/data rules, synthetic data та часу поза заняттям.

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
- **Batch API / `custom_id`:** asynchronous offline job для незалежних запитів / стабільний ключ для зіставлення input та output, коли порядок не гарантує відповідності.
- **Live observation:** response, отриманий від явно зафіксованих provider, model і configuration; його не узагальнюють на всі моделі.

## Exit ticket

- Bounded task:
- Одна гарантія вашого LLM contract:
- Один negative case:
- Одна semantic rule:
- Один fallback:

## Самостійне відтворення notebooks

Нижче наведено самостійний порядок запуску, expected observations і recovery. Перед стартом виконайте [налаштування середовища](../../setup/environment-setup.md), а за потреби повертайтеся до конкретного notebook, а не до викладацького сценарію демонстрації.

Кожний notebook є незалежною session: відкривайте його окремо й виконуйте `Restart Kernel → Run All`, не покладаючись на variables з попереднього файла.

1. Виконайте [Notebook 1](notebooks/01_contract_and_validation.ipynb): C08 має зупинитися на structure, C09 — пройти schema й бути відхиленим наступними gates.
2. Виконайте [Notebook 2](notebooks/02_prompt_context_eval.ipynb): змініть лише один control layer, а provider/model, cases і grader залиште незмінними.
   Після Experiment Card дайте відповідь: який критерій можна передати judge як advisory signal, а який має лишитися детермінованим?
3. Виконайте [Notebook 3](notebooks/03_failures_retry_fallback.ipynb): для кожного status назвіть bounded retry, fallback або review.
4. [Notebook 4](notebooks/04_streaming_usage_and_routing.ipynb) є extended: operational metrics не доводять semantic correctness.
5. [Notebook 5](notebooks/05_batch_api_lifecycle.ipynb) є extended: `completed` batch не скасовує validation кожного record.

Якщо live provider не налаштований, не підміняйте output підготовленим JSON. Використайте задокументований Ollama alternative або виконайте deterministic failure/validation cells. Після кожного важливого output запишіть: що спостерігалось, який gate виніс verdict і яке engineering decision з цього випливає.

### Самоперевірка

1. Чому `HTTP 200` не означає task success?
2. Які чотири gates відділяють parsed object від product action?
3. Чому C07 отримує `human_review`, навіть якщо JSON і evidence коректні?
4. Коли retry доречний, а коли він лише повторює semantic failure?
5. Який компонент contract потрібно версіонувати після зміни model, schema або fallback?
6. Чому `completed` batch усе одно потребує перевірки кожного result record?

**Приклад правильного міркування:** C07 може пройти structure, consistency і grounding, але не business/action policy, бо описує дві проблеми без одного безпечного route. Тому `schema-valid` результат не стає `product-accepted`.

## Першоджерела

- Pydantic models/validators: https://pydantic.dev/docs/validation/latest/concepts/models/
- OpenAI structured outputs: https://developers.openai.com/api/docs/guides/structured-outputs
- OpenAI Responses API: https://developers.openai.com/api/docs/guides/migrate-to-responses
- OpenAI streaming responses: https://developers.openai.com/api/docs/guides/streaming-responses
- OpenAI data controls: https://developers.openai.com/api/docs/guides/your-data
- OpenAI prompt caching: https://developers.openai.com/api/docs/guides/prompt-caching
- OpenAI Batch API: https://platform.openai.com/docs/api-reference/batch/object?api-mode=responses
- Anthropic success criteria/evals: https://platform.claude.com/docs/en/test-and-evaluate/develop-tests
- Google structured outputs: https://ai.google.dev/gemini-api/docs/structured-output
- JSON Schema 2020-12: https://json-schema.org/draft/2020-12
- NIST Generative AI Profile: https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf
- OpenAI model guidance: https://developers.openai.com/api/docs/guides/latest-model
