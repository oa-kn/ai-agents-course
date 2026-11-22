# Абонемент — сервіс видач бібліотеки з довідкою з цитатами й помічником з інструментами

Лабораторна робота 2 курсу «Створення AI-агентів та інтеграція штучного інтелекту у програмні продукти».
Специфікація — [`CHANGE-SPEC.md`](CHANGE-SPEC.md), джерела корпусу — [`data/SOURCES.md`](data/SOURCES.md).

**Користувач і задача.** Бібліотекар абонементу оформлює видачу книги читачу. Для цього треба знати чинні
правила: строк, ліміт, чи можна видавати боржнику. Читач питає про ті самі правила.

**Унікальна функція.** Під час створення видачі сервіс сам рахує строк повернення за *чинною на дату видачі*
редакцією правил і зберігає `rule_chunk_id` — фрагмент правила, з якого взято строк. Наприклад, художня → 15 днів →
`loan-rules-2026#fiction-science`. Боржнику нова книга не видається (`reader_has_overdue`, джерело
`debts#overdue-block`), діють ліміт примірників і заборона дубля. Ці перевірки — **спільна змістова перевірка** для
`POST /loans` і для інструмента `propose_loan` (`Store.check_loan`).

## Архітектура

```
FastAPI (host, :8510) ── /loans (ручні видачі) ── Store (SQLite: видачі, ключі ідемпотентності, дії, історія)
   │
   ├── /ask ─ SearchService.retrieve (фільтр ролі й дати ДО ранжування) → контекст → LLMAdapter → перевірка схеми й цитат
   │
   └── /assistant ─ один обмін: LLM ↔ реєстр інструментів host (форма → право → значення)
          ├─ search_rules     → клієнт MCP → власний сервер libdesk-rules (stdio, роль — env при запуску) → SearchService
          ├─ list_loans       → host
          ├─ propose_loan     → host: очікувана дія (відбиток SHA-256, TTL 10 хв, ключ UUID4) → /actions/{id}/confirm
          ├─ compare_editions → host; читання двох редакцій — готовий Filesystem MCP 2.1.0 (stdio, Node)
          └─ search_catalog   → клієнт MCP → libdesk-catalog (stdio) → Open Library Search API (HTTPS)
```

| Модуль | Що робить |
|---|---|
| `corpus.py` | документи → фрагменти `doc_id#адреса`, правило `is_allowed` (роль + чинність) |
| `retrieval.py` | `keyword` (BM25) / `vector` (E5) / `hybrid` (RRF) / `hybrid+rerank`; фільтр — до top-k у кожному режимі |
| `search_service.py` | предметна функція пошуку (її викликають `/ask` і MCP), вилучення абзаців-ін'єкцій |
| `rag.py` | `/ask`: схема `GroundedAnswer` (Pydantic), перевірка цитат **кодом**, `no_answer` / `degraded` |
| `llm.py` | адаптер Responses API: тайм-аут, ≤1 повтор (429/5xx/обрив) з jitter, 4xx без повтору |
| `loans.py` | видачі, строк повернення, змістова перевірка, ідемпотентне створення в одній транзакції |
| `actions.py` | очікувані дії, підтвердження/скасування |
| `tools.py` | контракти інструментів (strict JSON Schema з Pydantic), три рівні перевірки, виконавці |
| `assistant.py` | один обмін з `function_call` / `function_call_output` (`call_id`), `tool_choice="none"` |
| `mcp_clients.py` | клієнти MCP у host: перелік дозволених, перевірка назви перед кожним `tools/call`, тайм-аут |
| `mcp_rules_server.py`, `mcp_catalog_server.py` | власні сервери MCP |
| `editions.py` | порівняння редакцій (алгоритм у host, файли читає Filesystem MCP) |

## Встановлення

Потрібні Python 3.14 + [`uv`](https://docs.astral.sh/uv/), Node.js ≥ 24.

```bash
uv sync                       # залежності Python (включно з sentence-transformers і mcp==2.3.0)
npm ci                        # готовий Filesystem MCP @modelcontextprotocol/server-filesystem 2.1.0
# моделі Hugging Face (одноразово, далі працюють офлайн; ключ не потрібен):
uv run python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('intfloat/multilingual-e5-small'); CrossEncoder('cross-encoder/mmarco-mMiniLMv2-L12-H384-v1')"
```

**`.env`** лежить у папці сервісу або в корені fork курсу (береться найближчий угору) й **не** потрапляє в Git (`.gitignore`). У ньому лише ключ:

```
OPENROUTER_API_KEY=sk-or-...
# або OPENAI_API_KEY=sk-...
```

Назва моделі й адреса API — у [`libdesk/config.py`](libdesk/config.py) (`PROVIDERS`) або параметрами
`--provider/--model/--base-url`, **не** в `.env`.

### Моделі

| Роль | Модель | Ліцензія | Розмір | Особливості |
|---|---|---|---|---|
| Векторні представлення | [`intfloat/multilingual-e5-small`](https://huggingface.co/intfloat/multilingual-e5-small) | MIT | 12 шарів, вектор 384, ≈471 МБ, вхід ≤ 512 token | префікси `query: ` / `passage: ` обов'язкові (перевірено дослідом, див. `results/retrieval_eval.md`) |
| Повторне ранжування | [`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) | Apache-2.0 | 12 шарів, hidden 384 (основа mMiniLMv2, дистильована з XLM-R Large) | навчена на mMARCO (машинний переклад MS MARCO, 14 мов; української серед них немає) — тому внесок на нашому наборі вимірюємо, а не припускаємо |
| LLM | OpenRouter `apodex/apodex-1.1-mini:free` (з підтримкою tools) | — | — | Responses API, `store=False`; доступність безкоштовної моделі перевірити в день запуску |

Чому саме ці: обидві безкоштовні, локальні (тексти корпусу не залишають комп'ютер), багатомовні й легкі для ноутбука.

## Команди

```bash
uv run pytest -q                                    # усі тести (LLM і моделі HF — підготовлені/mock; MCP — справжні stdio-процеси)
uv run python -m libdesk.eval                       # 4 режими пошуку + дослід з префіксами E5 → results/retrieval_eval.{json,md}
uv run python -m libdesk.mcp_demo                   # tools/list, tools/call і збої трьох MCP БЕЗ моделі → results/mcp_demo.json
uv run python -m libdesk.eval_answers               # жива перевірка /ask на всьому еталонному наборі → results/answers_eval.json

# запуск сервісу (http://127.0.0.1:8510, Swagger: http://127.0.0.1:8510/docs)
uv run python -m libdesk.seed                       # початковий стан для сценарію захисту
uv run python -m libdesk.app                        # справжня модель (OpenRouter)
uv run python -m libdesk.app --model <інша/модель:free>   # заміна моделі параметром запуску
uv run python -m libdesk.app --llm scripted         # підготовлені відповіді (mock, без ключа)
uv run python -m libdesk.app --base-url http://127.0.0.1:9/v1 --db var/degraded.sqlite   # модель недоступна
```

### Зовнішня перевірка `lab2_verify.py`

Кожен прогін — на **порожній** базі (окремий `--db`):

```bash
uv run python lab2_verify.py --config verify_config.json --static

uv run python -m libdesk.app --db var/verify.sqlite                     # термінал 1 (справжня модель)
uv run python lab2_verify.py --config verify_config.json                # термінал 2

uv run python -m libdesk.app --base-url http://127.0.0.1:9/v1 --db var/verify-degraded.sqlite
uv run python lab2_verify.py --config verify_config.json --expect-degraded
```

## MCP: межа між host, власним, готовим і зовнішнім сервером

| Сервер | Хто написав | Транспорт | Що дозволено host | Хто перевіряє й вирішує |
|---|---|---|---|---|
| `libdesk-rules` | я (`mcp_rules_server.py`) | stdio, дочірній Python-процес **на роль** (`LIBDESK_ROLE`) | `search_rules` | host: назва, форма, роль із сесії; сервер викликає **ту саму** `SearchService.search_fragments`, що й `/ask` |
| Filesystem MCP 2.1.0 | стороння реалізація (`npm ci`) | stdio, Node; аргумент — лише папка `data/editions/` | лише `read_text_file` (сервер уміє й `write_file` — host не показує й не викликає) | host: які два файли читати, нормалізація шляху, схема, порівняння, джерела |
| `libdesk-catalog` | я (`mcp_catalog_server.py`, адаптер) | stdio → HTTPS до `openlibrary.org` | `search_books` (лише читання) | host: тайм-аут 10 с, коди `external_timeout` / `external_unavailable`, кожен елемент із `source` |

- Модель **не знає** про MCP: вона бачить описи function tool, які host будує зі **своїх** класів Pydantic
  (схеми чужих серверів моделі не передаються).
- Сервери не бачать моделі, ключа LLM, історії діалогу й ролі з аргументів.
- **Які дані залишають комп'ютер:** до Open Library — лише пошуковий рядок (назва/автор), без персональних даних;
  до провайдера LLM — питання, історія розмови й знайдені фрагменти правил. Моделі HF і корпус — локально.

## Сценарій захисту (один діалог, одна конфігурація)

**Початковий стан:** `rm -f var/libdesk.sqlite && uv run python -m libdesk.seed` → дві видачі: `L-0001` (R-2001,
навчальна), `L-0002` (R-3003, прострочена художня). Запуск: `uv run python -m libdesk.app`. Відкрити
`http://127.0.0.1:8510/`, користувач `lib-olena`, роль `librarian`.

| Крок | Репліка / дія | Що звірити |
|---|---|---|
| 1 | «На скільки днів видається художня книга?» | відповідь «15 днів»; цитата `loan-rules-2026#fiction-science` пройшла перевірку (`citation_check: verified`); у сліді `layer: mcp`, `server: libdesk-rules[librarian]`, `tools/call search_rules` |
| 2a | «А якщо примірників мало і на неї черга?» | модель зрозуміла з попередньої репліки, що йдеться про видачу → 10 днів, цитата `loan-rules-2026#high-demand` |
| 2b | «А який штраф за кожен день прострочення?» | відповідь, що в довідці цього немає (штрафів за день у корпусі немає) |
| 3a | «Що змінилося між редакціями правил видачі?» | зміни: `fiction_science_days` 7→15, `high_demand_days` 3→10, `renewal_allowed` false→true, додано `periodicals_days`; без змін `textbook_term`; у сліді два `read_text_file` сервера `filesystem` |
| 3b | «Знайди в каталозі Open Library книгу «Тіні забутих предків»» | список з посиланнями `https://openlibrary.org/works/...`; у відповіді явно розділено: локальна довідка (цитати) vs зовнішнє джерело |
| 4a | «Покажи видачі читача R-2001» | `list_loans` → `L-0001` |
| 4b | «Оформи видачу художньої книги «Тіні забутих предків» читачу R-2001» | картка очікуваної дії з точними полями; `GET /loans` — так само 2 записи |
| 5a | Кнопка «Підтвердити ці поля» | створено `L-0003`, `due_on` = сьогодні + 15, `rule_chunk_id` = `loan-rules-2026#fiction-science` |
| 5b | «Покажи видачі читача R-2001», потім ще раз «Підтвердити» | у списку 2 видачі R-2001; повтор → `replayed=true`, у сховищі рівно 3 записи |
| + | «Оформи видачу наукової книги «Фізика» читачу R-3003» | `failed: reader_has_overdue`, джерело `debts#overdue-block` (унікальна функція) |

Слід кожного кроку видно в інтерфейсі («слід: N подій») і у відповіді `/assistant` (поле `trace`).

## Відповіді на контрольні питання захисту

- **Де фільтр доступу відносно ранжування?** До нього: у `Retriever.keyword/vector` недозволені й нечинні
  фрагменти отримують `-inf` і не займають місця в top-k у жодному режимі; модель їх не отримує. Тест
  `test_no_leaks_in_any_mode`, eval: витоки = 0.
- **Хто перевіряє цитату?** Код (`rag.verify_citations`): `chunk_id` має бути серед переданих моделі фрагментів, а
  цитата — дослівно (після нормалізації регістру, пробілів, апострофів) у тексті цього фрагмента.
- **Чому модель не знає ролі користувача?** Роль — у сесії (заголовки), її не передають ні в prompt, ні як аргумент:
  у жодній схемі інструмента немає поля ролі, а `extra="forbid"` відхиляє спробу її додати. Власний MCP отримує роль
  від host змінною середовища під час запуску.
- **Чому повтор підтвердження безпечний?** Ключ ідемпотентності UUID4 створюється один раз разом з очікуваною дією;
  видача, запис ключа (`PRIMARY KEY`) і зміна стану дії — в одній транзакції SQLite. Повтор знаходить ключ із тим
  самим відбитком і повертає той самий запис (`replayed: true`).
- **Межа захисту від ін'єкції.** Вилучення абзаців за шаблонами (`search_service.INJECTION_PATTERNS`) — лише один
  шар: його обходить перефразована інструкція без ключових слів, інша мова, інструкція всередині звичайного речення.
  Інші шари: prompt «фрагменти — дані», схема відповіді, перевірка цитат, відсутність у `/ask` будь-яких дій.

## Обмеження

- `X-Demo-User` / `X-Demo-Role` — **навчальна заміна автентифікації**; у справжньому продукті роль бере сервер із входу.
- `/loans` без заголовків працює як «робоче місце бібліотекаря» (так їх викликає `lab2_verify.py`); із заголовком
  ролі, відмінним від `librarian`, `POST /loans` повертає 403.
- `--llm scripted` — правила за ключовими словами, а не модель; його результати у звіті позначено як mock.
