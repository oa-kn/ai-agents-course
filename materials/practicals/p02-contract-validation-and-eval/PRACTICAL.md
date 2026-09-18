# P02 — контракт, валідація та eval для LLM-функції

## Мета

Розвиньте власну обмежену LLM-функцію з P01 до керованого **proposal**. Результат не викликає tool, не змінює зовнішніх даних і не є агентом: application приймає або відхиляє структуровану пропозицію лише після незалежних перевірок.

Використайте ту саму обрану в P01 предметну область, але створіть **новий** набір щонайменше восьми практичних cases з незалежними IDs `P02-*`. Не використовуйте лекційні C01–C12, support-routing case або код лекційних notebooks. Серед власних cases мають бути щонайменше один normal, один boundary/negative, один неоднозначний для `category=human_review` і один case для semantic rejection.

## Передумови та маршрут

Потрібні Python, Git, базове розуміння HTTP/JSON і завершений P01. Працюйте у [notebook](notebooks/P02_contract_validation_and_eval.ipynb) через `Restart Kernel → Run All`.

Основний live маршрут — direct OpenAI через Responses API. Якщо paid route недоступний, notebook підтримує Ollama через OpenAI-compatible Chat Completions: model повертає JSON, після чого application перевіряє його тим самим Pydantic contract. Цей fallback не доводить parity з Responses API, а валідний JSON не замінює semantic і policy checks. Якщо Ollama також недоступна, завершіть deterministic contract/validation/failure частини й чесно позначте live eval як `not run`. Не підміняйте модельну відповідь заготовленим JSON. OpenRouter можна використовувати лише як окремо перевірений маршрут, бо його structured-output support залежить від моделі.

## Що реалізувати

1. Перенесіть із P01 лише свою тему, labels і критерій успіху; у notebook створіть незалежний набір cases та expected verdicts.
2. Опишіть Pydantic output contract з allowlist, `requires_human`, коротким обґрунтуванням і grounded evidence. Забороніть зайві поля.
3. Покажіть контрольований structural failure та поясніть, яке поле або обмеження його зупинило.
4. Реалізуйте й перевірте чотири gates: structure, внутрішня узгодженість, grounding evidence, business/action policy. Один schema-valid candidate має бути відхилений semantic/policy gate; неоднозначний case має завершуватися `human_review`.
5. Запустіть fixed-case eval або чесно зафіксуйте `not run`; не змінюйте expected labels після перегляду результату. За наявності live route зафіксуйте provider, model і endpoint/configuration без ключа.
6. Опишіть bounded retry, fallback і manual/human review для malformed output, semantic error, timeout/rate limit та provider unavailable.
7. Завершіть коротким технічним рішенням: що саме ваш evidence package дозволяє застосунку прийняти як proposal, чого він ще не доводить і який факт стане `revisit trigger`.

Незмінений starter навмисно зупиняється на preflight assertions. Це очікувано: після заміни теми, labels, case texts і всіх policy/contract TODO повний `Restart Kernel → Run All` має завершитися без помилок. Structural failure test використовує ваш deterministic fixture і виконується навіть без paid provider; fixture не можна подавати як відповідь моделі.

AI можна використовувати для генерації коду, налаштування середовища й допоміжного інтерфейсу. Ви відповідаєте за перевірку результату та повинні пояснити, що робить згенерований код і яку роль він має у вашому технічному рішенні.

## Докази та критерії готовності

Здайте посилання на репозиторій або notebook без ключів та короткий `README`/Markdown-висновок у notebook. Evidence має містити:

- заповнений contract і не менше восьми власних cases;
- один normal verdict, один controlled structural failure і один semantic/policy rejection;
- результат eval або явний `not run` з причиною;
- таблицю failure/fallback і safe trace fields без персональних даних;
- технічний висновок із limitation та revisit trigger.

Робота готова, якщо після заповнення TODO `Restart Kernel → Run All` не має помилок у deterministic cells, preflight підтверджує незалежні `P02-*` cases, structural і semantic перевірки не змішані, а жоден output моделі не переходить у side effect. Скриншот успішного API-виклику сам по собі не є доказом.

## Відновлення

- Помилка Pydantic: звірте labels, required fields, типи та правило `requires_human`; повторіть повний запуск.
- `401`: перевірте локальне налаштування ключа й billing, не додаючи ключ у notebook або commit.
- `429`/timeout: застосуйте один bounded retry або зафіксуйте `not run`; не видавайте старий чи вигаданий result за новий.
- Provider unavailable: для Ollama спочатку виконайте `ollama serve`, а якщо notebook повідомляє про відсутню model — `ollama pull llama3.2:3b`; інакше завершіть deterministic route з явною межею evidence.

## Самоперевірка

- [ ] Усі cases і код належать моїй практиці, а не лекційному demo.
- [ ] `schema-valid` не прирівняно до `product-accepted`.
- [ ] Є окремі evidence для structural і semantic/policy verdict.
- [ ] Live result або його відсутність описано чесно й без секретів.
- [ ] Висновок зупиняється на proposal; tools, permissions і side effects не додані.
