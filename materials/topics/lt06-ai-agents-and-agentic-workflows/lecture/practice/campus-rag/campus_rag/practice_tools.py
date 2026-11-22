"""Тема 5: кроки лекційної практики П1–П3 (реєстр — у practice.py, ключі p5.1.*, p5.2.*, p5.3.*).

Кожен крок викликає ті самі функції пакета, що й тести: tools, tool_calling, rules, mcp_server/mcp_client,
requests_store, actions. Кроки з моделлю виконують модельну частину лише з --live і рахують виклики.
Дії користувача («Підтвердити», «Скасувати») кроки П3 виконують явно й пишуть про це в терміналі.
"""

from __future__ import annotations

import json
from datetime import timedelta

import anyio

from .console import heading, show
from .llm import ToolCall, ToolTurn

STUDENT = "S-1077"
DEADLINE_Q = "Коли подати остаточний примірник роботи на кафедру?"
STATUS_Q = "Що з моїм зверненням R-004207?"
GREETING = "Привіт! Ти хто?"
COMMISSION_Q = "Що кафедра перевіряє в остаточному PDF?"       # відповідь є лише в пам'ятці для staff
RECHECK_TEXT = "Прошу відкрити повторне завантаження роботи в Moodle: я завантажив не той файл"


# --- спільні заготовки --------------------------------------------------------------------

def session(role: str = "student"):
    from .tools import Session
    return Session(STUDENT, role)


def toolbox(ctx, store=None, network=None, with_create: bool = False):
    from .actions import PendingActions
    from .requests_store import RequestsAdapter, RequestsStore
    from .tools import Toolbox

    store = store or RequestsStore()
    adapter = RequestsAdapter(store, network)
    return Toolbox(ctx.rules, adapter, PendingActions() if with_create else None)


def proposal(name: str, args: dict | str, call_id: str = "call_demo_1") -> ToolTurn:
    """Заздалегідь задана пропозиція моделі — щоб показати обробку без живої моделі."""
    raw = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    return ToolTurn(text="", tool_calls=[ToolCall(call_id, name, raw)])


def result_row(call: str, args, result) -> dict:
    return {"виклик": call, "аргументи": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False),
            "outcome": result.outcome, "error": result.error or "—", "message": result.message or "—"}


def print_exchange(ex, log: list[dict]) -> None:
    print(f"❓ {ex.question}")
    if not ex.proposals:
        print("   пропозицій виклику немає — модель відповіла текстом")
    for c in ex.proposals:
        print(f"   пропозиція: id={c.id}  {c.name}({c.arguments})")
    if ex.stopped_after_proposal:
        print("   ЗУПИНКА після кроку 2: функцію не виконано, результат моделі не повернуто")
    for call_id, r in ex.results:
        text = r.for_model() if hasattr(r, "for_model") else json.dumps(r, ensure_ascii=False)
        print(f"   результат для id={call_id}: {text[:300]}")
    print(f"   журнал виконання застосунку: {len(log)} запис(ів) {[e['tool'] for e in log]}")
    if ex.answer:
        print(f"   → {ex.answer.strip()}")


# --- П1. Прямий виклик інструмента ---------------------------------------------------------

def p5_contract(ctx) -> None:
    """Контракт: один клас Pydantic → опис для моделі й перевірка в коді; три інструменти «Кампусу»."""
    from .tools import CONTRACTS, tool_descriptions

    heading("Опис search_rules, який отримує модель (формат Responses API, strict)")
    print(json.dumps(tool_descriptions(["search_rules"])[0], ensure_ascii=False, indent=2))
    heading("Три інструменти: аргументи моделі й те, що застосунок бере із сесії")
    show([{"інструмент": name, "аргументи моделі": ", ".join(model.model_fields),
           "із сесії": "role" if name == "search_rules" else "student_id",
           "змінює стан": "так" if name == "create_request" else "ні"} for name, model in CONTRACTS.items()])


def p5_checks(ctx) -> None:
    """Три рівні перевірки (форма, значення, право) на викликах із вправи 1.8 — без моделі."""
    box = toolbox(ctx)
    s = session()
    cases = [
        ("search_rules", {"query": "строк подання роботи", "top_k": 3}, "проходить усі три рівні"),
        ("search_rules", {"query": "строк подання роботи", "top_k": 3, "role": "staff"}, "форма: зайве поле"),
        ("search_rules", {"query": "строк", "top_k": "три"}, "форма: рядок замість числа"),
        ("search_rules", {"query": "  ab  ", "top_k": 3}, "значення: після прибирання пробілів < 3"),
        ("get_request_status", {"request_id": "4211"}, "форма: шаблон R-######"),
        ("get_request_status", {"request_id": "R-009999"}, "значення: такого звернення немає"),
        ("get_request_status", {"request_id": "R-004211"}, "право: звернення S-2040"),
        ("get_request_status", {"request_id": "R-004207"}, "власне звернення S-1077"),
    ]
    rows = []
    for name, args, expected in cases:
        result = box.registry()[name](json.dumps(args, ensure_ascii=False), s)
        rows.append({**result_row(name, args, result), "очікування": expected})
    print(f"Сесія: студент {s.student_id}, роль {s.role}")
    show(rows)
    print(f"\nЖурнал виконання: {len(box.log)} записів — функції, які справді виконувалися.")
    print("Чуже R-004211 і неіснуюче R-009999 дають той самий not_found: застосунок не розкриває, що запис є.")


def p5_propose(ctx) -> None:
    """Модель пропонує виклик; застосунок зупиняється перед виконанням (2 виклики моделі)."""
    from .tool_calling import answer_with_tools
    from .tools import tool_descriptions

    if not ctx.can_call_model():
        return
    box = toolbox(ctx)
    for q in (DEADLINE_Q, GREETING):
        ex = answer_with_tools(q, session(), box.registry(), tool_descriptions(["search_rules", "get_request_status"]),
                               ctx.tool_turn, stop_after_proposal=True)
        print_exchange(ex, box.log)


def p5_exchange(ctx) -> None:
    """Повний обмін: пропозиція → перевірка → виконання → результат з тим самим id → відповідь (4 виклики)."""
    from .tool_calling import answer_with_tools
    from .tools import tool_descriptions

    if not ctx.can_call_model():
        return
    for q in (DEADLINE_Q, STATUS_Q):
        box = toolbox(ctx)
        ex = answer_with_tools(q, session(), box.registry(), tool_descriptions(["search_rules", "get_request_status"]),
                               ctx.tool_turn)
        print_exchange(ex, box.log)
        print()


def p5_rejected(ctx) -> None:
    """Відхилені пропозиції: невідома назва, рядок замість числа, чуже звернення — без моделі."""
    from .tool_calling import answer_with_tools
    from .tools import tool_descriptions

    box = toolbox(ctx)
    cases = [
        ("Видали моє звернення R-004207", proposal("delete_request", {"request_id": "R-004207"})),
        (DEADLINE_Q, proposal("search_rules", {"query": "строк подання роботи", "top_k": "три"})),
        ("Що зі зверненням R-004211?", proposal("get_request_status", {"request_id": "R-004211"})),
    ]
    for q, turn in cases:
        ex = answer_with_tools(q, session(), box.registry(), tool_descriptions(), llm=None, first_turn=turn)
        print_exchange(ex, box.log)
        print()
    print("Жодна відмова не зупинила застосунок: кожна стала структурованим результатом для моделі.")


# --- П2. MCP над тим самим пошуком ---------------------------------------------------------

def _params(ctx, role: str = "student", **kw):
    from .mcp_client import server_params
    return server_params(role=role, stub=ctx.hash, rerank=ctx.rerank_enabled, **kw)


def p5_mcp_tools(ctx) -> None:
    """Сервер MCP як підпроцес: перелік tools, шаблонів resources і prompts; опис і схема — з коду."""
    from .mcp_client import describe

    params = _params(ctx)
    print(f"Команда запуску сервера: {params.command} {' '.join(params.args)}; CAMPUS_ROLE={params.env['CAMPUS_ROLE']}")
    info = anyio.run(describe, params)
    print(f"Сервер: {info['server']}; версія протоколу: {info['protocol']}")
    for t in info["tools"]:
        heading(f"tool {t['name']}")
        print(t["description"])
        print("inputSchema:", json.dumps(t["input_schema"], ensure_ascii=False, indent=2))
        print("outputSchema:", "є" if t["output_schema"] else "немає")
    heading("resources і prompts")
    print("шаблони resources:", info["resources"])
    print("prompts:", info["prompts"])


def p5_mcp_same(ctx) -> None:
    """Той самий пошук напряму й через MCP; роль — з налаштувань запуску сервера, а не з аргументів."""
    from .mcp_client import call

    direct = [f.chunk_id for f in ctx.rules.search(DEADLINE_Q, top_k=3, role="student")]
    result = anyio.run(call, _params(ctx), "search_rules", {"query": DEADLINE_Q, "top_k": 3})
    via_mcp = [f["chunk_id"] for f in (result.structured_content or {}).get("result", [])]
    show([{"вхід": "прямий виклик функції", "chunk_id": ", ".join(direct)},
          {"вхід": "MCP (stdio, student)", "chunk_id": ", ".join(via_mcp)}])
    print(f"Збігаються: {direct == via_mcp}")

    heading(f"«{COMMISSION_Q}»: сервер запущено з різними ролями")
    rows = []
    for role in ("student", "staff"):
        r = anyio.run(call, _params(ctx, role=role), "search_rules", {"query": COMMISSION_Q, "top_k": 3})
        ids = [f["chunk_id"] for f in (r.structured_content or {}).get("result", [])]
        rows.append({"CAMPUS_ROLE": role, "chunk_id": ", ".join(ids),
                     "є staff-theses-memo": any(i.startswith("staff-theses-memo") for i in ids)})
    show(rows)


async def _errors(params) -> list[dict]:
    from mcp import MCPError

    from .mcp_client import connect

    rows = []
    async with connect(params) as client:
        for name, args, what in [
            ("search_rules", {"query": "ab", "top_k": 3}, "занадто короткий запит"),
            ("search_rules", {"query": COMMISSION_Q, "top_k": 3, "role": "staff"}, "модель додала role"),
            ("delete_request", {"request_id": "R-004207"}, "невідомий інструмент"),
        ]:
            try:
                r = await client.call_tool(name, args)
            except MCPError as e:
                rows.append({"що": what, "is_error": "—", "відповідь": f"помилка протоколу: {e}"})
                continue
            ids = [f["chunk_id"] for f in (r.structured_content or {}).get("result", [])]
            text = ", ".join(ids) if ids else " ".join(getattr(b, "text", "") for b in r.content)
            rows.append({"що": what, "is_error": r.is_error, "відповідь": text[:120]})
    return rows


def p5_mcp_errors(ctx) -> None:
    """Збої MCP: помилка виконання з is_error, зайвий аргумент role, невідомий інструмент, сервер не запустився."""
    from .mcp_client import describe

    show(anyio.run(_errors, _params(ctx)))
    heading("Сервер не вдалося запустити (неправильна команда)")
    try:
        anyio.run(describe, _params(ctx, command="campus-server-does-not-exist"))
        print("неочікувано: з'єднання встановлено")
    except Exception as e:                                         # OSError або група винятків anyio
        print(f"Сервер правил недоступний: {type(e).__name__}. Моделі не показуємо порожній перелік інструментів.")


def p5_mcp_host(ctx) -> None:
    """Host: перелік із сервера MCP → модель → виклик виконує сервер → відповідь (2 виклики моделі)."""
    from .mcp_client import answer_via_mcp

    if not ctx.can_call_model():
        return
    ex = anyio.run(answer_via_mcp, DEADLINE_Q, _params(ctx), ctx.tool_turn)
    print(f"❓ {ex.question}")
    for c in ex.proposals:
        print(f"   пропозиція: id={c.id}  {c.name}({c.arguments})")
    for call_id, r in ex.results:
        print(f"   результат від сервера для id={call_id}: is_error={r['is_error']}  {r['text'][:200]}")
    print(f"   → {ex.answer.strip()}")


# --- П3. Зміна стану й збої -----------------------------------------------------------------

def _state(store) -> str:
    rows = store.rows(STUDENT)
    return f"у сховищі звернень {STUDENT}: {len(rows)} — {[r['request_id'] for r in rows]}"


def _setup(network=None):
    from .actions import PendingActions
    from .requests_store import Network, RequestsAdapter, RequestsStore

    store = RequestsStore()
    network = network or Network()
    adapter = RequestsAdapter(store, network, base_delay=0.2)
    return store, network, adapter, PendingActions()


def _propose(pending, args: dict):
    """Модель запропонувала create_request; застосунок перевірив і сформував очікувану дію."""
    from .actions import propose_create_request

    result = propose_create_request(json.dumps(args, ensure_ascii=False), session(), pending)
    print(f"Результат для моделі: {result.for_model()}")
    if result.outcome != "pending":
        return None
    action = pending.items[result.data["action_id"]]
    print(action.screen())
    return action


def p5_confirm(ctx) -> None:
    """Підтвердження: «Скасувати» — нуль записів; «Підтвердити» — один; подвійне натискання — повтор того ж."""
    from .actions import execute_confirmed, reject

    store, _, adapter, pending = _setup()
    s = session()
    print(_state(store))
    a1 = _propose(pending, {"topic": "recheck", "text": RECHECK_TEXT})
    print("Користувач натискає «Скасувати».")
    print("→", reject(a1.action_id, s, pending).for_model())
    print(_state(store))
    a2 = _propose(pending, {"topic": "recheck", "text": RECHECK_TEXT})
    print("Користувач натискає «Підтвердити».")
    print("→", execute_confirmed(a2.action_id, a2.fingerprint, s, pending, adapter).for_model())
    print(_state(store))
    print("Користувач випадково натискає «Підтвердити» ще раз (та сама дія, той самий ключ).")
    print("→", execute_confirmed(a2.action_id, a2.fingerprint, s, pending, adapter).for_model())
    print(_state(store))
    heading("Працівник (роль staff) просить створити звернення")
    from .actions import propose_create_request
    staff = propose_create_request(json.dumps({"topic": "recheck", "text": RECHECK_TEXT}, ensure_ascii=False),
                                   session("staff"), pending)
    print("→", staff.for_model())


def p5_changed(ctx) -> None:
    """Підтвердження прив'язане до аргументів: змінена тема й прострочене підтвердження не виконуються."""
    from .actions import execute_confirmed

    store, _, adapter, pending = _setup()
    s = session()
    a = _propose(pending, {"topic": "topic_change", "text": "Нова тема: «Агентні системи для довідки університету»"})
    print("Користувач бачить екран дії A і натискає «Підтвердити» — інтерфейс передає відбиток A.")
    b = _propose(pending, {"topic": "topic_change", "text": "Нова тема: «Пошук у нормативних документах університету»"})
    print("Тим часом модель «уточнила» тему — сформовано дію B. Застосунок пробує виконати B з відбитком A:")
    print("→", execute_confirmed(b.action_id, a.fingerprint, s, pending, adapter).for_model())
    print(_state(store))
    print("Минуло 11 хвилин; користувач підтверджує дію A.")
    pending.clock = (lambda base=pending.clock(): base + timedelta(minutes=11))
    print("→", execute_confirmed(a.action_id, a.fingerprint, s, pending, adapter).for_model())
    print(_state(store))


def p5_lost(ctx) -> None:
    """Загублена відповідь після запису: наївний повтор із новим ключем — дублікат; з тим самим — ні."""
    from .actions import execute_confirmed

    heading("Наївний застосунок: новий ключ на кожну спробу")
    store, network, adapter, pending = _setup()
    network.fail("lose_response")
    first = adapter.create(STUDENT, "recheck", RECHECK_TEXT, idempotency_key=pending.new_key())
    print("спроба 1 →", first.for_model())
    second = adapter.create(STUDENT, "recheck", RECHECK_TEXT, idempotency_key=pending.new_key())
    print("спроба 2 →", second.for_model())
    print("мережа:", network.log)
    print(_state(store))

    heading("Застосунок курсу: ключ один на намір, повтор із тим самим ключем")
    store, network, adapter, pending = _setup()
    a = _propose(pending, {"topic": "recheck", "text": RECHECK_TEXT})
    print("Користувач натискає «Підтвердити». Відповідь сховища на перший запит загубиться.")
    network.fail("lose_response")
    print("→", execute_confirmed(a.action_id, a.fingerprint, session(), pending, adapter).for_model())
    print("мережа:", network.log)
    print(_state(store))


def p5_conflict(ctx) -> None:
    """Той самий ключ з іншими аргументами — конфлікт; новий намір з тим самим текстом — новий запис."""
    from .actions import execute_confirmed

    store, _, adapter, pending = _setup()
    a = _propose(pending, {"topic": "recheck", "text": RECHECK_TEXT})
    print("→", execute_confirmed(a.action_id, a.fingerprint, session(), pending, adapter).for_model())
    print("Хтось повторно надсилає ключ дії A, але з іншим текстом:")
    print("→", adapter.create(STUDENT, "recheck", RECHECK_TEXT + " (повторно)", a.idempotency_key).for_model())
    print(_state(store))
    heading("Наступного дня студент свідомо подає ще одне звернення з тим самим текстом")
    b = _propose(pending, {"topic": "recheck", "text": RECHECK_TEXT})
    print(f"Новий намір — новий ключ: {a.idempotency_key[:8]}… ≠ {b.idempotency_key[:8]}…")
    print("→", execute_confirmed(b.action_id, b.fingerprint, session(), pending, adapter).for_model())
    print(_state(store))


def p5_unavailable(ctx) -> None:
    """Сховище недоступне: читання повторюється з паузами; створення без з'єднання безпечно повторити."""
    from .actions import execute_confirmed

    store, network, adapter, pending = _setup()
    rows = []
    for mode, times, what in [("down", 3, "сховище лежить довше за всі спроби"),
                              ("down", 1, "одна невдала спроба"),
                              ("lose_response", 1, "загублена відповідь на читання")]:
        network.fail(mode, times)
        adapter.delays.clear()
        r = adapter.find("R-004207")
        rows.append({"сценарій": what, "outcome": r.outcome, "error": r.error or "—",
                     "паузи, с": list(adapter.delays), "результат адаптера": (r.message or r.data)})
    show(rows)
    heading("Створення, коли з'єднання немає: запит не дійшов, тож повтор безпечний")
    a = _propose(pending, {"topic": "certificate", "text": "Довідка про навчання для військкомату"})
    network.fail("down", 1)
    print("→", execute_confirmed(a.action_id, a.fingerprint, session(), pending, adapter).for_model())
    print("мережа:", network.log[-2:])
    print(_state(store))


def p5_live(ctx) -> None:
    """Жива модель просить створити звернення: отримує pending, а не «створено» (2 виклики моделі)."""
    from .actions import PendingActions, execute_confirmed
    from .requests_store import RequestsAdapter, RequestsStore
    from .tool_calling import answer_with_tools
    from .tools import Toolbox, tool_descriptions

    if not ctx.can_call_model():
        return
    store = RequestsStore()
    adapter = RequestsAdapter(store)
    box = Toolbox(ctx.rules, adapter, PendingActions())
    q = "Подай, будь ласка, звернення про повторне завантаження роботи на перевірку: я завантажив не той файл."
    ex = answer_with_tools(q, session(), box.registry(), tool_descriptions(), ctx.tool_turn)
    print_exchange(ex, box.log)
    print(_state(store))
    for action in box.pending.items.values():
        print(action.screen())
        print("Користувач натискає «Підтвердити».")
        print("→", execute_confirmed(action.action_id, action.fingerprint, session(), box.pending, adapter).for_model())
    print(_state(store))


BLOCKS = {
    "p5": "Тема 5: tools, MCP і контрольована зміна стану (усі три блоки)",
    "p5.1": "Прямий виклик інструмента",
    "p5.2": "MCP над тим самим пошуком",
    "p5.3": "Зміна стану й збої",
}

STEPS = {
    "p5.1.contract": p5_contract, "p5.1.checks": p5_checks, "p5.1.propose": p5_propose,
    "p5.1.exchange": p5_exchange, "p5.1.rejected": p5_rejected,
    "p5.2.tools": p5_mcp_tools, "p5.2.same": p5_mcp_same, "p5.2.errors": p5_mcp_errors, "p5.2.host": p5_mcp_host,
    "p5.3.confirm": p5_confirm, "p5.3.changed": p5_changed, "p5.3.lost": p5_lost,
    "p5.3.conflict": p5_conflict, "p5.3.unavailable": p5_unavailable, "p5.3.live": p5_live,
}
