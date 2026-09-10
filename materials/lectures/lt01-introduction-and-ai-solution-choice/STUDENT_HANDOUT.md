# LT01 — матеріал для самостійного опрацювання

## Доступ до заняття

- Zoom і актуальний розклад: https://edutrack.kleban.page/timetable
- Moodle: https://moodle.oa.edu.ua/course/view.php?id=3003 — код доступу: `Agents`
- Google Chat: https://chat.google.com/room/AAQAWGJKlNk?cls=1

Повні URL наведено навмисно, щоб їх можна було скопіювати навіть поза Markdown-переглядачем.

Moodle є джерелом істини для умов і строків. Якщо повідомлення в Chat, repository чи слайдах йому суперечить, орієнтуйтеся на Moodle та повідомте про розбіжність у Google Chat.

### Якщо зупинився практичний крок

Надішліть у Google Chat: `операційна система → команда → крок → повний текст помилки → без секретів`. Скриншот може доповнювати цей опис, але не замінює текст помилки. Не надсилайте ключі, `.env` або персональні дані.

## Від проблеми до AI-рішення: problem framing і minimum-sufficient architecture

### Карта п’яти блоків

`межа задачі → спектр архітектур → перший контрольований виклик → порівняння та відмова → технічне рішення`

У кожному блоці зберігайте проміжний доказ: опис поведінки; обраний клас рішення; status/output першого виклику; comparison на C01–C06 із failure/fallback; підсумковий Decision Brief.

### Результат заняття

Після заняття ви зможете:

- відрізнити rules, bounded LLM call, workflow і bounded agent;
- пояснити, чому складніше рішення не обов’язково краще;
- порівняти два підходи на тих самих fixed cases;
- визначити failure і безпечний fallback;
- оформити короткий Mini Decision Brief.

## Головна послідовність

**Обмежена проблема (bounded problem)** має визначені входи, допустимі результати, критерій успіху та межу відповідальності системи. **Детермінована поведінка** означає, що за однакового входу й стану правила дають однаковий результат. Це полегшує перевірку, але не гарантує правильності самого правила.

```text
bounded problem
→ expected behavior
→ fixed cases
→ simplest baseline
→ evidence
→ failure behavior
→ justified complexity, якщо вона справді потрібна
```

## Що означає результат демо

Успішний запуск показує лише те, що реально спостерігалося: наприклад, що конфігурація існує, сервіс відповів або результат пройшов перевірку на конкретних fixed cases. Він сам по собі не доводить готовність до випуску (release readiness): для цього окремо потрібні докази безпеки, вартості, стабільності після зміни моделі, поведінки на масштабі та відповідності політикам. Статус `not_run` чесно означає, що live-виклик не виконувався; збережений приклад виводу не є live-доказом.

## Перші 30 хвилин після заняття

1. Відкрийте матеріали LT01 із Moodle та repository.
2. Прочитайте цей handout, відкрийте Notebook 1 і виконайте `Restart Kernel → Run All`.
3. За blocker скористайтеся форматом повідомлення вище; не додавайте секрети.

## Чотири рівні рішення

| Рівень | Коли доречний | Що додає | Основний ризик |
|---|---|---|---|
| Rules | умови відомі й стабільні | повторюваність, просте пояснення | погано покриває мовну варіативність |
| Bounded LLM call | задача вузька, але вхід семантично різноманітний | розуміння paraphrases | variability, format, latency, cost |
| Workflow | є кілька явних кроків і переходів | стан, контроль процесу | складність переходів і recovery |
| Bounded agent | модель має обирати дозволену tool/action | гнучке досягнення мети | permissions, autonomy, verification burden |

Шкала не означає «гірше → краще». Обираємо найпростіший рівень, який виконує вимоги й проходить перевірку.

## Користь не дорівнює надійності

У campus-wide опитуванні MIT навесні 2026 року 60% респондентів відчували, що AI підвищує їхню ефективність. Водночас 39% оцінювали його як непередбачуваний або ненадійний, а надійним його вважали 21%. Це локальні самооцінки спільноти MIT, а не універсальна оцінка AI чи benchmark моделей. Практичний висновок для інженера: навіть корисну AI-функцію потрібно перевіряти на fixed cases, обмежувати application checks і забезпечувати fallback. [MIT Ad Hoc Committee Final Report, Appendix C.2, pp. 36–37](https://aiandeducation.mit.edu/), 13 серпня 2026 року; 8 193 відповіді на шкалу ефективності та 8 250 — на шкалу надійності.

## Case set LT01

| ID | Синтетичне повідомлення | Expected label |
|---|---|---|
| C01 | Де знайти посилання на Zoom для завтрашньої лекції? | `schedule_access` |
| C02 | До якого числа треба надіслати першу лабораторну? | `assignment_deadline` |
| C03 | У Moodle кнопка завантаження нічого не робить | `technical_problem` |
| C04 | Чому за мою роботу 12 балів? | `grading` |
| C05 | Як замовити довідку про навчання? | `administrative` |
| C06 | У мене проблема з курсом, допоможіть | `human_review` |

Це synthetic cases з очікуваними labels. Вони не містять реальних звернень або персональних даних. Labels є критерієм перевірки; відповіді LLM завжди отримуються live від явно вказаної моделі.

### Як C03 проходить через усю архітектуру

1. Keyword baseline шукає слова на кшталт `помилка`, `не працює` або `error`.
2. У C03 сказано «кнопка нічого не робить», тому буквальне правило може повернути `human_review`.
3. Це evidence конкретної semantic gap, а не доказ, що всі rules погані.
4. LLM може запропонувати `technical_problem`, бо розпізнає перефразування.
5. Application перевіряє дозволену category і переводить невизначений або некоректний результат у `human_review`.

Отже, LLM додається не «заради AI», а для однієї виявленої прогалини. Контракт і fallback залишаються у application.

## Як ми порівнюємо рішення

Використовуємо **ті самі** повідомлення й expected labels. Для кожного підходу перевіряємо:

- правильність на fixed cases;
- repeatability;
- здатність працювати з paraphrase;
- explainability;
- latency і cost;
- failure behavior;
- доступність fallback;
- verification burden.

## Важлива межа

Один LLM call, який класифікує повідомлення, — **не агент**. У ньому немає циклу вибору наступної дії, tool use, stateful plan або permission boundary. Не називайте рішення агентом лише тому, що в ньому є LLM.

## Human review — це коректна поведінка

Якщо контексту недостатньо, система не повинна вгадувати. `human_review` є валідним результатом, коли автоматичне рішення було б необґрунтованим або могло б вплинути на людину.

## Практичні завдання під час заняття

Усі завдання формативні: вони допомагають перевірити міркування, а не оцінюються. Працюйте самостійно або в парі; короткий результат можна подати в чаті чи зберегти в notebook.

### 1. Notebook 1: прогноз першого виклику — 2 хв

Перед `Restart Kernel → Run All` у `01_first_llm_call.ipynb` запишіть очікуваний зміст відповіді й дві умови, яких ще не доводить успішний API response. Після запуску зафіксуйте provider, model, observed status/output і одну limitation. Успіх: ви відрізняєте доступність сервісу від придатності результату. Recovery: якщо provider недоступний, запишіть error category і скористайтеся документованою альтернативою або deterministic evidence.

### 2. Notebook 2: прогноз C01, C03 і C06 — 3 хв

До запуску `02_rules_vs_llm.ipynb` заповніть `rules prediction / LLM hypothesis / safe fallback`. Після запуску знайдіть одну збіжність, одну semantic gap і одну межу автоматизації. Очікуваний evidence: C01 показує силу rules, C03 — прогалину literal keyword, C06 — потребу зупинитися на `human_review`.

### 3. Порівняння однакових кейсів — 3 хв

Для C01–C06 порівняйте `expected label / rules result / LLM proposal / validated result`. Одним реченням поясніть, що LLM додала для C03 і чого вона не виправила для C06. Не робіть загального висновку про всі задачі з одного case set.

### 4. Failure policy — 2 хв

Якщо provider недоступний або output не входить до allowlist, запишіть policy «якщо …, то …»: коли можна повернути результат rules, а коли потрібні `human_review` або явна недоступність. Trigger має бути спостережуваним: `даних недостатньо`, `label не входить до allowed set`, `validation failed` або `provider unavailable і rules не покривають case`.

### 5. Технічне рішення реалізації — 4 хв

Для C01–C06 сформулюйте потрібну технічну поведінку, критерії приймання (acceptance criteria), відсутній доказ (missing evidence) і технічну умову повторного перегляду (revisit trigger), а потім заповніть Mini Decision Brief нижче. Окремо назвіть наслідок помилкового route, спостережувану умову human review і fallback. `Workflow` чи `agent` називайте лише якщо можете вказати потрібний state, дозволену action/tool і спосіб перевірки. Backlog може бути лише необов'язковим прикладом того, де команда збереже вже сформоване технічне рішення; управління проєктами не є темою цієї вправи.

## Короткий глосарій

- **LLM:** модель, що генерує текст на основі context; її output є пропозицією, а не гарантією істини.
- **Baseline:** найпростіше рішення для чесного порівняння.
- **Детермінований:** за тих самих умов дає той самий результат.
- **Semantic paraphrase:** інше формулювання того самого змісту без тих самих keywords.
- **Fixed case:** незмінний приклад входу з expected behavior.
- **Evidence:** case, тест або вимірювання, яким перевіряють твердження про рішення.
- **Contract:** домовленість про input, допустимий output, обмеження й реакцію на failure.
- **Workflow:** задана кодом послідовність кроків.
- **Tool:** оголошена можливість застосунку; модель не має необмеженого доступу до системи.
- **Agent loop:** керований цикл пропозиції моделі, перевірки runtime, виконання та оновлення state.

## Mini Decision Brief

Заповніть після демонстрації:

1. **Потрібна технічна поведінка:** ___________________________
2. **User, context / success і negative conditions:** _________
3. **Where baseline fails:** _________________________________
4. **Minimum solution:** _____________________________________
5. **Acceptance criteria та evidence:** _______________________
6. **Missing evidence:** _____________________________________
7. **Failure consequence:** __________________________________
8. **Human-review trigger і fallback / response:** ____________
9. **Revisit trigger:** ______________________________________

`Failure consequence` відповідає на питання «якої шкоди завдасть помилка?». `Human-review trigger` — це конкретна умова, яку application може побачити й перевірити. `Fallback / response` визначає, що система робить після цієї умови. `Missing evidence` чесно називає, чого ще не довели cases або запуск. `Revisit trigger` визначає вимірювану зміну, після якої команда знову відкриває рішення.

## Самостійне відтворення notebooks

Нижче наведено самостійний студентський маршрут: перед першим стартом виконайте [інструкцію доступу та базового ПЗ](../../setup/access-and-software-setup.md), а потім [налаштування середовища](../../setup/environment-setup.md). Після кожного запуску зафіксуйте спостереження й безпечно опрацюйте помилку за підказками notebook.

1. Відкрийте [Notebook 1](notebooks/01_first_llm_call.ipynb), виконайте `Restart Kernel → Run All` і зафіксуйте provider/model та terminal status. Якщо доступ не налаштовано, notebook має чесно позначити call як пропущений, а не показати підготовлену відповідь.
2. Відкрийте [Notebook 2](notebooks/02_rules_vs_llm.ipynb). До запуску передбачте C01, C03 і C06; після запуску порівняйте rules та live LLM на тих самих expected labels.
3. Очікуване спостереження: rules добре працюють на явних signals; C03 показує semantic gap; C06 має залишатися safe `human_review`. Один live run не доводить універсальної переваги LLM.
4. Перед live run у видимій configuration cell оберіть `openai` або `openrouter`, внесіть лише відповідний локальний ключ у Git-ignored `.env` і зафіксуйте provider/model. Якщо route недоступний, не вставляйте ключ у notebook або screenshot: зафіксуйте error category та перейдіть до deterministic evidence.

## Самоперевірка

1. Чому bounded problem не обов’язково є простою задачею?
2. Чому deterministic rule може бути стабільно неправильним?
3. Яке конкретне evidence у C03 виправдовує перевірку LLM-capability?
4. Чому LLM proposal ще не є final product decision?
5. Які state, tools і loop мали б з’явитися, щоб classifier став агентом?

**Приклад правильного міркування:** якщо rules повернули `human_review` для C03, а LLM — `technical_problem`, це не доводить, що LLM «краща загалом». Це показує локальну semantic advantage на одному case; рішення ще потребує fixed-case comparison, application checks і fallback.

**Приклад межі автоматизації:** для C06 наслідком помилки є хибна маршрутизація; trigger — відсутність достатніх деталей; response — `human_review` із короткою причиною. Формулювання «передати людині, якщо щось не так» не підходить, бо його не можна перевірити.

## Цитати заняття та першоджерела

> “AI should be used to augment and enhance curiosity, creativity, and learning, not automate them.”
>
> «AI слід використовувати, щоб підсилювати й розширювати допитливість, творчість і навчання, а не автоматизувати їх».
>
> — MIT Ad Hoc Committee on AI Use in Teaching, Learning, and Research Training, [Final Report](https://aiandeducation.mit.edu/), 13 серпня 2026 року, §2.7, p. 7.

> “AI is the new electricity.”
>
> «AI — це нова електрика.»
>
> — Andrew Ng, [“Why AI Is the New Electricity”, Stanford Graduate School of Business](https://www.gsb.stanford.edu/insights/andrew-ng-why-ai-new-electricity), 2017.

> “Simplicity is a great virtue but it requires hard work to achieve it.”
>
> «Простота — велика чеснота, але її досягнення вимагає наполегливої праці.»
>
> — Edsger W. Dijkstra, [“On the nature of Computing Science” (EWD896)](https://www.cs.utexas.edu/~EWD/transcriptions/EWD08xx/EWD896.html), 1984.

> “They look much, much easier to use than they actually are.”
>
> «Вони здаються набагато, набагато простішими у використанні, ніж є насправді.»
>
> — Simon Willison, [“Think of language models like ChatGPT as a ‘calculator for words’”](https://simonwillison.net/2023/Apr/2/calculator-for-words/), 2023.

> “Technology does not exist in a vacuum.”
>
> «Технологія не існує у вакуумі.»
>
> — Fei-Fei Li, [“Fei-Fei Li Wins Queen Elizabeth Prize for Engineering”, Stanford HAI](https://hai.stanford.edu/news/fei-fei-li-wins-queen-elizabeth-prize-for-engineering), 2025.

Цитати є смисловими акцентами, а не заміною evidence. Повний авторський текст теми: [LECTURE_TEXT.md](LECTURE_TEXT.md).
