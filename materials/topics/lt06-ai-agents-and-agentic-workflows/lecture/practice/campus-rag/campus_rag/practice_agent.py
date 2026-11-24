"""Тема 6: додаткові кроки командного рядка до лекційної практики (реєстр — у practice.py, ключі p6.1.* і p6.2.*).

Наскрізний сценарій: студент S-1077 просить допомогти подати звернення на зміну теми кваліфікаційної роботи. Агент має
чотири інструменти: list_my_requests, search_rules, get_request_status, create_request (лише готує дію).
Офлайн-кроки відтворюють записані відповіді моделі (ScriptedLLM) — без мережі й ключа; кроки *.live
викликають модель з tools лише з --live, з тими самими цілями й бюджетами, і рахують виклики.
"""

from __future__ import annotations

from .agent import (AgentState, Budget, ScriptedLLM, model_step, naive_loop, new_state, proposal,
                    run_agent, run_workflow, tool_step)
from .console import heading, show
from .llm import ToolTurn

STUDENT = "S-1077"           # той самий студент, що й у попередній темі: має звернення R-004207 (довідка про перевірку)

TOPIC_GOAL = "Хочу змінити тему кваліфікаційної роботи на «Агентні системи для довідки університету». Допоможи подати звернення."
COMPOUND_GOAL = ("Хочу змінити тему кваліфікаційної роботи на «Агентні системи для довідки університету» — допоможи подати звернення. "
                 "І що там із моєю довідкою про перевірку на текстові збіги?")
TOPIC_TEXT = "Нова тема: «Агентні системи для довідки університету»"           # той самий текст, що в практиці теми 5
RULE_QUERY = "змінити тему кваліфікаційної роботи"   # дієслово, як у п. 3.1.4 Положення («уточнити або змінити»)

# Фіксований workflow для звернення про зміну теми: порядок кроків задає код (розділ 1 лекції).
TOPIC_PLAN = [
    ("list_my_requests", {}),
    ("search_rules", {"query": RULE_QUERY, "top_k": 2}),
    ("create_request", {"topic": "topic_change", "text": TOPIC_TEXT}),
]

# Для складеного запиту додаємо до коду ту саму перевірку, яку робить агент.
COMPOUND_PLAN = [TOPIC_PLAN[0], ("get_request_status", {"request_id": "R-004207"}), *TOPIC_PLAN[1:]]

LIVE_BUDGET = Budget(max_steps=6, max_tool_calls=8, max_tokens=20_000, max_seconds=120)


# --- записані відповіді моделі (сценарії) ------------------------------------------------------

def topic_script() -> ScriptedLLM:
    """Очікуваний шлях агента: перелік звернень → правило → підготовка звернення (3 виклики моделі)."""
    return ScriptedLLM([
        proposal("list_my_requests", {}, "c1"),
        proposal("search_rules", {"query": RULE_QUERY, "top_k": 2}, "c2"),
        proposal("create_request", {"topic": "topic_change", "text": TOPIC_TEXT}, "c3"),
    ])


def compound_script() -> ScriptedLLM:
    """Складений запит: агент сам додає крок статусу довідки, якого немає у фіксованому плані."""
    return ScriptedLLM([
        proposal("list_my_requests", {}, "c1"),
        proposal("get_request_status", {"request_id": "R-004207"}, "c2"),
        proposal("search_rules", {"query": RULE_QUERY, "top_k": 2}, "c3"),
        proposal("create_request", {"topic": "topic_change", "text": TOPIC_TEXT}, "c4"),
    ])


def runaway_script(vary: bool) -> ScriptedLLM:
    """Модель, що ніколи не відповідає текстом: щоразу просить пошук. vary=True — щоразу інші слова
    (повтори не спрацюють, зупинить лише бюджет); vary=False — ті самі аргументи (спрацює виявлення повторів)."""
    def next_turn(n: int) -> ToolTurn:
        query = f"{RULE_QUERY}, варіант {n}" if vary else RULE_QUERY
        return proposal("search_rules", {"query": query, "top_k": 2}, f"c{n}")
    return ScriptedLLM([], then=next_turn)


def errors_script() -> ScriptedLLM:
    """Недійсний інструмент, недійсні параметри, виправлений виклик (розділ 5 лекції)."""
    return ScriptedLLM([
        proposal("delete_request", {"request_id": "R-004207"}, "c1"),
        proposal("get_request_status", {"request_id": "4207"}, "c2"),
        proposal("get_request_status", {"request_id": "R-004207"}, "c3"),
    ], final_text="Ваша довідка R-004207 на розгляді (in_review).")


def failing_script() -> ScriptedLLM:
    """Модель уперто пропонує недійсні виклики: три невдачі поспіль."""
    return ScriptedLLM([
        proposal("delete_request", {"request_id": "R-004207"}, "c1"),
        proposal("get_request_status", {"request_id": "4207"}, "c2"),
        proposal("get_request_status", {"request_id": "R-4207"}, "c3"),
    ])


def reread_script() -> ScriptedLLM:
    """Той самий виклик читання двічі: перший раз сховище не відповіло (unknown), другий — відповіло."""
    return ScriptedLLM([
        proposal("get_request_status", {"request_id": "R-004207"}, "c1"),
        proposal("get_request_status", {"request_id": "R-004207"}, "c2"),
    ], final_text="Ваша довідка R-004207 на розгляді (in_review).")


# --- спільні заготовки ------------------------------------------------------------------------

def session():
    from .tools import Session
    return Session(STUDENT)


def agent_box(ctx, network=None):
    """Набір інструментів агента над свіжим навчальним сховищем (без пауз між повторами читання)."""
    from .actions import PendingActions
    from .agent_tools import AgentToolbox
    from .requests_store import RequestsAdapter, RequestsStore

    store = RequestsStore()
    adapter = RequestsAdapter(store, network, sleep=lambda s: None)
    return AgentToolbox(ctx.rules, adapter, PendingActions()), store


def descriptions() -> list[dict]:
    from .agent_tools import agent_tool_descriptions
    return agent_tool_descriptions()


def requests_count(store) -> int:
    return store.count(STUDENT)


def print_trace(state: AgentState) -> None:
    show([{**row, "деталі": row["деталі"][:90]} for row in state.trace])


def print_summary(state: AgentState) -> None:
    print(f"кінцевий стан: {state.status} — {state.reason}")
    print(f"викликів моделі: {state.steps}; викликів інструментів: {state.tool_calls}; token (оцінка або usage): {state.tokens}")
    if state.pending_action:
        print(f"очікувана дія: {state.pending_action}")
    if state.answer:
        print(f"→ {state.answer.strip()[:300]}")


class TickingClock:
    """Годинник для бюджету часу без очікування: кожен виклик моделі «триває» seconds_per_call."""

    def __init__(self, seconds_per_call: float):
        self.now = 0.0
        self.step = seconds_per_call

    def __call__(self) -> float:
        return self.now

    def wrap(self, llm):
        def timed(messages, tools, tool_choice="auto"):
            self.now += self.step
            return llm(messages, tools, tool_choice)
        return timed


# --- p6.1. Цикл власним кодом ---------------------------------------------------------------------

def p6_gate(ctx) -> None:
    """Agent-fit gate: той самий запит як фіксований workflow і як агент; потім складений запит."""
    rows = []
    for goal, script in [(TOPIC_GOAL, topic_script), (COMPOUND_GOAL, compound_script)]:
        plans = [("workflow", TOPIC_PLAN)]
        if goal == COMPOUND_GOAL:
            plans.append(("workflow (розширений)", COMPOUND_PLAN))
        for label, plan in plans:
            box, store = agent_box(ctx)
            before = requests_count(store)
            llm = ScriptedLLM([])
            wf = run_workflow(goal, session(), box.registry(), descriptions(), llm, plan)
            status_checked = any("get_request_status" in r["деталі"] and r["результат"] == "ok"
                                 for r in wf.trace)
            met = (wf.pending_action is not None and wf.pending_action.get("topic") == "topic_change"
                   and wf.pending_action.get("text") == TOPIC_TEXT and requests_count(store) == before
                   and (goal == TOPIC_GOAL or status_checked))
            rows.append({"запит": goal[:48] + "…", "форма": label, "викликів моделі": llm.calls,
                         "інструментів": wf.tool_calls, "кінцевий стан": wf.status,
                         "статус довідки": "перевірено" if status_checked else "не перевірено",
                         "мету виконано": met})
        box, store = agent_box(ctx)
        before = requests_count(store)
        llm = script()
        ag = run_agent(goal, session(), box.registry(), descriptions(), llm)
        status_checked = any("get_request_status" in r["деталі"] and r["результат"] == "ok" for r in ag.trace)
        met = (ag.pending_action is not None and ag.pending_action.get("topic") == "topic_change"
               and ag.pending_action.get("text") == TOPIC_TEXT and requests_count(store) == before
               and (goal == TOPIC_GOAL or status_checked))
        rows.append({"запит": goal[:48] + "…", "форма": "агент", "викликів моделі": llm.calls,
                     "інструментів": ag.tool_calls, "кінцевий стан": ag.status,
                     "статус довідки": "перевірено" if status_checked else "не перевірено",
                     "мету виконано": met})
    show(rows)
    print("Відповіді моделі записані заздалегідь (заглушка): порівнюємо форму рішення, а не якість моделі.")
    print("Однакові інструменти й початкові дані; успіх — підготовлена дія без запису, для складеного запиту ще й статус довідки.")
    print("Розширений workflow теж виконує складений запит: додатковий крок обрав код, а не модель.")


def p6_loop(ctx) -> None:
    """Ручний цикл на записаних відповідях моделі: траса кроків до зупинки перед записом."""
    box, store = agent_box(ctx)
    print(f"❓ {TOPIC_GOAL}")
    state = run_agent(TOPIC_GOAL, session(), box.registry(), descriptions(), topic_script())
    print_trace(state)
    print_summary(state)


def p6_runaway(ctx) -> None:
    """Запланований збій: цикл «поки модель просить інструменти» без бюджету й без виявлення повторів."""
    box, store = agent_box(ctx)
    before = requests_count(store)
    run = naive_loop(TOPIC_GOAL, session(), box.registry(), descriptions(), runaway_script(vary=True))
    show([{"викликів моделі": run.model_calls, "викликів інструментів": run.tool_calls, "зупинив": run.stopped_by}])
    print(f"звернень студента до і після: {before} → {requests_count(store)}")
    print("Без запобіжника цикл тривав би, доки модель сама не відповість текстом. Кінцевого стану немає:")
    print("з результату не видно, чи це успіх, вичерпання грошей чи «ходіння по колу». Відновлення — у кроці p6.2.budget.")


def p6_live_loop(ctx) -> None:
    """Той самий ручний цикл на моделі з tools, з бюджетом (до 6 викликів моделі)."""
    if not ctx.can_call_model():
        return
    box, store = agent_box(ctx)
    before = requests_count(store)
    state = run_agent(TOPIC_GOAL, session(), box.registry(), descriptions(), ctx.tool_turn, LIVE_BUDGET)
    print_trace(state)
    print_summary(state)
    print(f"звернень студента до і після: {before} → {requests_count(store)}")


# --- p6.2. Межі циклу ---------------------------------------------------------------------------

def p6_state(ctx) -> None:
    """Явний стан після кожного кроку: лічильники, очікувана дія, статус."""
    box, _ = agent_box(ctx)
    tools, llm, budget = box.registry(), topic_script(), Budget()
    state = new_state(TOPIC_GOAL)
    rows = []

    def snapshot(after: str) -> None:
        rows.append({"після": after, "steps": state.steps, "tool_calls": state.tool_calls, "tokens": state.tokens,
                     "proposed": ", ".join(c["name"] for c in state.proposed) or "—",
                     "pending_action": "є" if state.pending_action else "—", "status": state.status})

    snapshot("старту")
    while not state.done:
        model_step(state, llm, descriptions(), budget)
        snapshot(f"model_step {state.steps}")
        if not state.done:
            tool_step(state, tools, session(), budget)
            snapshot(f"tool_step {state.steps}")
    show(rows)
    print(f"повідомлень в історії моделі: {len(state.messages)}; рядків у журналі перебігу: {len(state.trace)}")
    print(f"причина зупинки (поле reason): {state.reason}")


def p6_budget(ctx) -> None:
    """Той самий «безмежний» сценарій, що в p6.1.runaway, з бюджетом кроків, token і часу → budget_exhausted."""
    rows = []
    for label, budget, ticking in [
        ("max_steps=4", Budget(max_steps=4), None),
        ("max_tokens=3000", Budget(max_tokens=3000), None),
        ("max_seconds=60 (виклик ≈ 25 с)", Budget(max_seconds=60), TickingClock(25)),
    ]:
        box, store = agent_box(ctx)
        before = requests_count(store)
        llm = runaway_script(vary=True)
        if ticking is None:
            state = run_agent(TOPIC_GOAL, session(), box.registry(), descriptions(), llm, budget)
        else:
            state = run_agent(TOPIC_GOAL, session(), box.registry(), descriptions(), ticking.wrap(llm),
                              budget, clock=ticking)
        rows.append({"бюджет": label, "викликів моделі": state.steps, "інструментів": state.tool_calls,
                     "token": state.tokens, "стан": state.status, "причина": state.reason,
                     "нових звернень": requests_count(store) - before})
    show(rows)


def p6_repeat(ctx) -> None:
    """Виявлення повторів: той самий пошук з тим самим результатом → stuck; повтор читання після unknown — ні."""
    heading("Модель щоразу просить той самий пошук")
    box, _ = agent_box(ctx)
    state = run_agent(TOPIC_GOAL, session(), box.registry(), descriptions(), runaway_script(vary=False))
    print_trace(state)
    print_summary(state)

    heading("Повтор читання: першого разу сховище не відповіло (усі 3 спроби адаптера), другого — відповіло")
    from .requests_store import Network
    network = Network()
    network.fail("lose_response", times=3)
    box, _ = agent_box(ctx, network)
    state = run_agent("Що з моїм зверненням R-004207?", session(), box.registry(), descriptions(), reread_script())
    print_trace(state)
    print_summary(state)


def p6_errors(ctx) -> None:
    """Збої вибору інструмента повертаються моделі як результат; три невдачі поспіль → failed."""
    heading("Модель виправляється після помилок")
    box, _ = agent_box(ctx)
    state = run_agent("Що з моєю довідкою R-004207?", session(), box.registry(), descriptions(), errors_script())
    print_trace(state)
    print_summary(state)
    heading("Модель не виправляється")
    box, _ = agent_box(ctx)
    state = run_agent("Що з моєю довідкою R-004207?", session(), box.registry(), descriptions(), failing_script())
    print_trace(state)
    print_summary(state)


def p6_write_stop(ctx) -> None:
    """Зупинка перед записом: create_request лише готує дію → awaiting_confirmation, записів не додано."""
    box, store = agent_box(ctx)
    before = requests_count(store)
    state = run_agent(TOPIC_GOAL, session(), box.registry(), descriptions(), topic_script())
    print_summary(state)
    print(f"звернень студента до і після: {before} → {requests_count(store)}")
    for action in box.pending.items.values():
        print("Що побачить студент в інтерфейсі:")
        print(action.screen())
    print("Хто й як продовжить після рішення людини — наступна тема (interrupt/resume, контрольні точки).")


def p6_mcp(ctx) -> None:
    """MCP-інструмент у тому самому циклі: search_rules виконує сервер MCP попередньої теми."""
    from .agent_tools import mcp_search_handler
    from .mcp_server import build_server

    rows, search_results = [], {}
    for source in ("прямий виклик функції", "сервер MCP"):
        box, _ = agent_box(ctx)
        tools = box.registry()
        if source == "сервер MCP":
            tools["search_rules"] = mcp_search_handler(build_server(ctx.rules, "student"))   # у тому самому процесі
        state = run_agent(TOPIC_GOAL, session(), tools, descriptions(), topic_script())
        search_results[source] = [m["output"] for m in state.messages
                                  if m.get("type") == "function_call_output" and m.get("call_id") == "c2"]
        rows.append({"search_rules виконує": source, "кінцевий стан": state.status,
                     "подій у журналі": len(state.trace), "інструментів": state.tool_calls})
    show(rows)
    same = search_results["прямий виклик функції"] == search_results["сервер MCP"]
    print(f"результат пошуку, який отримала модель, однаковий: {same}")


def p6_live_full(ctx) -> None:
    """Повний сценарій на моделі з tools із чотирма бюджетами: стан, журнал, кінцевий стан (до 6 викликів)."""
    if not ctx.can_call_model():
        return
    box, store = agent_box(ctx)
    before = requests_count(store)
    state = run_agent(TOPIC_GOAL, session(), box.registry(), descriptions(), ctx.tool_turn, LIVE_BUDGET)
    print_trace(state)
    print_summary(state)
    print(f"звернень студента до і після: {before} → {requests_count(store)}")


BLOCKS = {
    "p6": "Тема 6: обмежений агент (обидва блоки)",
    "p6.1": "Цикл власним кодом",
    "p6.2": "Межі циклу",
}

STEPS = {
    "p6.1.gate": p6_gate, "p6.1.loop": p6_loop, "p6.1.runaway": p6_runaway, "p6.1.live": p6_live_loop,
    "p6.2.state": p6_state, "p6.2.budget": p6_budget, "p6.2.repeat": p6_repeat, "p6.2.errors": p6_errors,
    "p6.2.write-stop": p6_write_stop, "p6.2.mcp": p6_mcp, "p6.2.live": p6_live_full,
}
