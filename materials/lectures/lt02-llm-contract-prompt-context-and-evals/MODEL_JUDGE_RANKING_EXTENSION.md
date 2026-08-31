# LT02 — Додатковий блок: ранжування відповідей через LLM-judge

## Навіщо потрібен цей блок

Це погоджене 5–7-хвилинне **extended** продовження `02_prompt_context_eval.ipynb`. Воно показує межу між детермінованою перевіркою та оцінкою за допомогою іншої мовної моделі. LLM-judge може порівняти ясність чи релевантність кількох відповідей, але не замінює schema validation, правила продукту або рішення людини.

## Сценарій

Для неоднозначного case C07 кілька явно названих provider/model configurations створюють відповідь за тим самим контрактом. Application спершу перевіряє властивості, для яких існує точна відповідь: JSON parse, schema, allowlist категорій і `requires_human: true`. Лише відповіді, що пройшли ці перевірки, можна передати judge разом із видимою rubric.

| Час | Дія | Видимий доказ |
|---:|---|---|
| 0–2 хв | Зафіксувати case, rubric і model IDs | configuration record |
| 2–4 хв | Виконати точні policy checks | pass/fail table |
| 4–6 хв | Розібрати JSON із ranking judge | ranking і пояснення за критеріями |
| 6–7 хв | Передати навмисно пошкоджений JSON | `judge_invalid_output → manual_review` |

## Межі повноважень judge

| Властивість | Хто або що вирішує |
|---|---|
| category належить allowlist | детермінований validator |
| C07 має `requires_human: true` | детермінований product grader |
| відповідь відповідає схемі | parser і schema validator |
| пояснення є ясним і спирається на доречні evidence | LLM-judge як advisory signal |
| остаточне продуктове рішення | людина та application policy |

Висновок має бути локальним: «Для цього case, цих моделей, configuration і rubric judge запропонував такий порядок». Один запуск не є benchmark і не доводить загальної переваги моделі.

## Доступ і відновлення

Основний live-шлях використовує явно записані model ID та endpoint у notebook. За відсутності платного доступу ту саму вправу можна повторити локально через Ollama, не змінюючи fixed case і rubric. Недоступний provider або некоректна відповідь judge мають завершитися станом `not_run` чи `manual_review`, а не вигаданою відповіддю моделі.

## Формативне питання

Який критерій ви залишите детермінованим, навіть якщо judge пропонує інший ranking, і чому?

## Джерела

- LT02 Notebook 2: fixed cases, один контрольований change і exact grader.
- LT02 detailed plan: один live run не є model benchmark.
- Pratik Bhavsar, Galileo, *Mastering LLM-as-a-Judge* (`REF-BOOK-007`): criterion decomposition, judge validation проти human/SME labels і відомі bias; використано як paraphrase-and-cite, без копіювання тексту, рисунків чи коду.
- Sclar et al., [*Quantifying Language Models’ Sensitivity to Spurious Features in Prompt Design*](https://proceedings.iclr.cc/paper_files/paper/2024/hash/6c0e99d736da621403018ca7b32b1a4d-Abstract-Conference.html), ICLR 2024: empirical boundary для локального, а не універсального висновку.
