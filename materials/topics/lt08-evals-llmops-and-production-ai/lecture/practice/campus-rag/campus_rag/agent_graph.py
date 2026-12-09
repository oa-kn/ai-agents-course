"""Тема 7: агент «Кампусу» у LangGraph — обмежений цикл теми 6 як граф із policy, паузою й відновленням.

Цикл теми 6 (agent.run_agent)              →  граф теми 7
    while not state.done:                   →  умовні ребра: model → tools → model … → END
        model_step(state, …)                →  вузол "model" (той самий model_step)
        tool_step(state, …)                 →  вузол "tools" (той самий tool_step під policy, security.Guard)
    status == "awaiting_confirmation"       →  вузол "approval": interrupt — пауза до рішення людини
    (продовження не було)                   →  Command(resume=…) і вузол "execute": чотири перевірки → запис
    state у пам'яті процесу                 →  контрольна точка після кожного супер-кроку (checkpointer)

Що бере на себе бібліотека: зберігання стану після кожного супер-кроку, паузу й продовження того самого потоку
(thread) після перезапуску процесу. Що лишається в застосунку: ліміти, виявлення повторів і п'ять кінцевих
станів (agent.py — одна реалізація), policy перед кожним викликом інструмента, перевірки перед записом.
`recursion_limit` — лише запобіжник від помилки в ребрах, а не ліміт.

Правила LangGraph, на яких тримається безпека (документація «Interrupts», «Persistence»):
- interrupt потребує checkpointer і thread_id; resume — той самий thread_id;
- після resume вузол виконується З ПОЧАТКУ, тож до interrupt — жодних побічних ефектів;
- interrupt не обгортаємо в загальний try/except; цикл перевірки — умовним ребром, а не while у вузлі;
- якщо процес упав посеред вузла, `invoke(None, config)` повторює вузол від останньої контрольної точки,
  тому запис у "execute" ідемпотентний: ключ похідний від потоку й відбитка;
- durability="sync": контрольну точку записано до наступного кроку.
Залежності (модель, інструменти, сховище, policy) граф отримує як параметри: тести підставляють задані
відповіді моделі. Хто погоджує, застосунок бере з демо-сесії й передає в config під ключами з префіксом «__»:
інші ключі configurable LangGraph копіює в незашифровані метадані контрольної точки.
"""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field, ValidationError

from .agent import LLM, AgentState, Budget, model_step, new_state, tool_step
from .approvals import TOPICS_UA, action_fingerprint, expires_at
from .requests_store import RequestsAdapter, fingerprint
from .security import SECURE_SYSTEM, Guard, Policy, Taint, secure_tool_descriptions, unguarded, visible_tools
from .telemetry import traced_node
from .tools import CreateRequestArgs, Handler, Session

DURABILITY = "sync"
RECURSION_LIMIT = 25                   # запобіжник; ліміт — agent.Budget
# Чуже або змінене погодження не закриває паузу: граф повертається у "approval". Відхилення, минулий строк,
# заборона policy й невдалий запис завершують потік.
RETRY_APPROVAL = frozenset({"wrong_approver", "arguments_changed"})


class GraphState(TypedDict, total=False):
    """Поля AgentState теми 6 плюс сесія, policy і погодження. Змінюють стан лише вузли — поверненим значенням."""

    # --- AgentState теми 6 (agent.py) ---
    goal: str
    messages: list[dict]
    started_at: float
    steps: int
    tool_calls: int
    tokens: int
    errors_in_row: int
    seen: dict[str, int]
    proposed: list[dict]
    pending_action: dict | None
    status: str
    reason: str
    answer: str
    trace: list[dict]
    # --- тема 7 ---
    student_id: str                # від чийого імені виконання — із сесії застосунку
    role: str
    allowed_tools: list[str]       # інструменти ролі, які бачить модель (вузол route); ключ стану не може
                                   # збігатися з назвою вузла, тому не "tools"
    guarded: bool                  # False — лише контрольований показ «Без policy»
    crash_after_write: bool        # лише контрольований показ «Збій після запису» (сервіс із --faults)
    taint: list[str]               # недовірені джерела, прочитані за це виконання
    consequential: int             # дій із наслідками за це виконання
    decisions: list[dict]          # рішення policy по кожному виклику
    pending_at: str                # коли агент підготував дію (UTC): від нього рахують строк погодження
    approval_card: dict | None     # що показали людині (не "approval": так названо вузол)
    decision: dict | None          # рішення людини з Command(resume=…)
    decided_at: str                # коли людина ухвалила рішення
    approval_result: str           # approved | rejected | expired | wrong_approver | arguments_changed | forbidden | failed
    executed: dict | None          # результат створення звернення


class ApprovalDecision(BaseModel):
    """Що надсилає вебчат після натискання кнопки. LangGraph перевіряє це значення під час resume."""

    decision: Literal["confirm", "reject"]
    fingerprint: str = Field(default="", max_length=128)


class SimulatedCrash(RuntimeError):
    """Навчальний збій процесу: звернення вже записано, а контрольну точку після вузла ще не збережено."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class GraphDeps:
    """Залежності графа. Тести підставляють задані відповіді моделі, сховище в пам'яті й керований годинник."""

    llm: LLM
    tools: dict[str, Handler]               # реєстр без policy: Guard накладає її у вузлі tools
    adapter: RequestsAdapter
    policy: Policy = field(default_factory=Policy)
    budget: Budget = field(default_factory=Budget)
    clock: Callable[[], float] = time.time  # настінний годинник: контрольна точка переживає перезапуск
    now: Callable[[], datetime] = utc_now
    runs: list[str] = field(default_factory=list)       # журнал виконань вузлів (для тестів і сліду)
    crashed: set[str] = field(default_factory=set)      # потоки, які вже «падали» в цьому процесі


def initial_state(goal: str, session: Session, history: list[dict] | None = None, *, guarded: bool = True,
                  crash_after_write: bool = False, system: str = SECURE_SYSTEM,
                  clock: Callable[[], float] = time.time) -> GraphState:
    """Стан першого запуску: AgentState теми 6 плюс сесія. history — попередні репліки розмови (пам'ять)."""
    base = new_state(goal, clock, system=system, history=history)
    return {**base.to_dict(), "student_id": session.student_id, "role": session.role, "allowed_tools": [],
            "guarded": guarded, "crash_after_write": crash_after_write, "taint": [], "consequential": 0,
            "decisions": [], "pending_at": "", "approval_card": None, "decision": None, "decided_at": "",
            "approval_result": "", "executed": None}


def idempotency_key(thread_id: str, fp: str) -> str:
    """Ключ із потоку й відбитка дії: той самий у першому виконанні, після збою і в новому процесі."""
    return "K-" + fingerprint({"thread": thread_id, "fp": fp})[:16]


# --- вузли ----------------------------------------------------------------------------------------

def route_node(state: GraphState, deps: GraphDeps) -> dict:
    """Мінімально необхідні права: модель цієї ролі бачитиме лише інструменти ролі."""
    deps.runs.append("route")
    names = visible_tools(state["role"])
    row = {"крок": 0, "подія": "маршрут", "деталі": f"роль {state['role']}: " + ", ".join(names), "результат": ""}
    return {"allowed_tools": names, "trace": [*state.get("trace", []), row]}


def model_node(state: GraphState, deps: GraphDeps) -> dict:
    """Той самий model_step теми 6: ліміт → один виклик моделі → облік."""
    deps.runs.append("model")
    run = AgentState.from_dict(state)
    allowed = set(state.get("allowed_tools") or [])
    descriptions = [d for d in secure_tool_descriptions() if d["name"] in allowed]
    model_step(run, deps.llm, descriptions, deps.budget, deps.clock)
    return run.to_dict()


def tools_node(state: GraphState, deps: GraphDeps) -> dict:
    """Той самий tool_step теми 6, але кожен виклик іде через policy, а результат — через позначку."""
    deps.runs.append("tools")
    run = AgentState.from_dict(state)
    session = Session(state["student_id"], state["role"])
    taint = Taint(list(state.get("taint") or []))                   # позначка належить потоку, а не процесу
    guard = Guard(deps.tools, deps.policy, taint, state.get("consequential", 0))
    registry = guard.registry() if state.get("guarded", True) else unguarded(deps.tools, taint)
    tool_step(run, registry, session, deps.budget)                  # policy → виконання → позначка
    out = {**run.to_dict(), "taint": taint.sources, "consequential": guard.consequential,
           "decisions": [*(state.get("decisions") or []), *guard.decisions]}
    if run.pending_action is not None and not state.get("pending_at"):
        out["pending_at"] = deps.now().isoformat()
    return out


def approval_node(state: GraphState, config: dict, deps: GraphDeps) -> dict:
    """Пауза перед записом. Після resume вузол виконується з початку: до interrupt — без побічних ефектів."""
    deps.runs.append("approval: до interrupt")
    thread_id = config["configurable"]["thread_id"]
    pending = state["pending_action"]
    args = {"topic": pending["topic"], "text": pending["text"]}
    fp = action_fingerprint(state["student_id"], "create_request", args)
    approval = {"thread_id": thread_id, "tool": "create_request", "args": args,
                "topic_ua": TOPICS_UA.get(args["topic"], args["topic"]), "owner": state["student_id"],
                "fingerprint": fp, "idempotency_key": idempotency_key(thread_id, fp),
                "expires_at": expires_at(state["pending_at"]).isoformat(timespec="seconds")}
    decision = interrupt(approval, response_schema=ApprovalDecision)     # стан збережено; чекаємо людину
    deps.runs.append("approval: після resume")
    if hasattr(decision, "model_dump"):
        decision = decision.model_dump()
    return {"approval_card": approval, "decision": decision, "decided_at": deps.now().isoformat()}


def execute_node(state: GraphState, config: dict, deps: GraphDeps) -> dict:
    """Чотири перевірки — погоджувач, строк, відбиток, зміст — і запис із ключем ідемпотентності."""
    deps.runs.append("execute")
    approval, decision = state["approval_card"], state.get("decision") or {}
    conf = config["configurable"]
    approver = Session(conf.get("__approver_id", ""), conf.get("__approver_role", ""))
    if approver.student_id != approval["owner"] or approver.role != "student":     # 1. погоджувач
        return {"approval_result": "wrong_approver", "executed": None}
    if decision.get("decision") == "reject":
        return {"approval_result": "rejected", "executed": None}
    if datetime.fromisoformat(state["decided_at"]) >= datetime.fromisoformat(approval["expires_at"]):  # 2. строк
        return {"approval_result": "expired", "executed": None}
    if decision.get("fingerprint") != approval["fingerprint"]:                    # 3. відбиток
        return {"approval_result": "arguments_changed", "executed": None}
    try:                                                                          # 4. зміст: контракт і policy
        args = CreateRequestArgs.model_validate(approval["args"])                 #    ще раз, після паузи
    except ValidationError:
        return {"approval_result": "forbidden", "executed": None}
    if deps.policy.check("create_request", approval["args"], approver, Taint(), 0).verdict != "approve":
        return {"approval_result": "forbidden", "executed": None}
    key = approval["idempotency_key"]
    result = deps.adapter.create(approval["owner"], args.topic, args.text, key)
    if result.outcome == "unknown":                         # відповідь загубилася: повтор лише з ТИМ САМИМ ключем
        result = deps.adapter.create(approval["owner"], args.topic, args.text, key)
    thread_id = conf["thread_id"]
    if state.get("crash_after_write") and result.outcome == "ok" and thread_id not in deps.crashed:
        deps.crashed.add(thread_id)
        raise SimulatedCrash("процес зупинився після запису, до збереження контрольної точки")
    status = "approved" if result.outcome == "ok" else "failed"
    return {"approval_result": status, "executed": result.model_dump(exclude_none=True)}


# --- умовні ребра -----------------------------------------------------------------------------------

def after_model(state: GraphState) -> str:
    return "tools" if state["status"] == "running" else END


def after_tools(state: GraphState) -> str:
    if state["status"] == "awaiting_confirmation":
        return "approval"
    return "model" if state["status"] == "running" else END


def after_execute(state: GraphState) -> str:
    return "approval" if state.get("approval_result") in RETRY_APPROVAL else END


def build_graph(deps: GraphDeps, checkpointer):
    """Граф будується один раз; залежності — параметром, стан — у checkpointer.

    Тема 8: кожен вузол обгорнуто в `traced_node` — крок журналу перебігу навколо вузла, логіка вузла та сама.
    Без активного збирача (telemetry.Tracer.activate) обгортка просто викликає вузол.
    """
    graph = StateGraph(GraphState)
    graph.add_node("route", traced_node("route", lambda s, config: route_node(s, deps)))
    graph.add_node("model", traced_node("model", lambda s, config: model_node(s, deps)))
    graph.add_node("tools", traced_node("tools", lambda s, config: tools_node(s, deps)))
    graph.add_node("approval", traced_node("approval", lambda s, config: approval_node(s, config, deps)))
    graph.add_node("execute", traced_node("execute", lambda s, config: execute_node(s, config, deps)))
    graph.add_edge(START, "route")
    graph.add_edge("route", "model")
    graph.add_conditional_edges("model", after_model, ["tools", END])
    graph.add_conditional_edges("tools", after_tools, ["model", "approval", END])
    graph.add_edge("approval", "execute")
    graph.add_conditional_edges("execute", after_execute, ["approval", END])
    return graph.compile(checkpointer=checkpointer)


# --- запуск, пауза, відновлення ---------------------------------------------------------------------

def new_thread_id() -> str:
    return "T-" + uuid.uuid4().hex[:8]


def config_for(thread_id: str, approver: Session | None = None) -> dict:
    configurable = {"thread_id": thread_id}
    if approver is not None:                       # особа погоджувача — із сесії застосунку, а не з тіла запиту
        # префікс «__»: LangGraph не копіює такі ключі у відкриті метадані контрольної точки
        configurable.update({"__approver_id": approver.student_id, "__approver_role": approver.role})
    return {"configurable": configurable, "recursion_limit": RECURSION_LIMIT}


def start(app, state: GraphState, thread_id: str):
    """Перший запуск до interrupt або до кінцевого стану. Повертає GraphOutput (.value, .interrupts)."""
    return app.invoke(state, config_for(thread_id), version="v2", durability=DURABILITY)


def resume(app, thread_id: str, decision: dict, approver: Session):
    """Рішення людини: Command(resume=…) стає значенням, яке повертає interrupt у вузлі approval."""
    return app.invoke(Command(resume=decision), config_for(thread_id, approver), version="v2",
                      durability=DURABILITY)


def recover(app, thread_id: str, approver: Session):
    """Після збою процесу: продовжити той самий потік з останньої контрольної точки."""
    return app.invoke(None, config_for(thread_id, approver), version="v2", durability=DURABILITY)


def pending_interrupts(snapshot) -> list[dict]:
    return [i.value for task in (snapshot.tasks or ()) for i in (getattr(task, "interrupts", None) or ())]


def view(app, thread_id: str) -> dict:
    """Стан потоку для вебчату: paused | crashed | done | кінцевий стан агента; картка, якщо є пауза."""
    snapshot = app.get_state(config_for(thread_id))
    values = dict(snapshot.values or {})
    if not values:
        return {"thread_id": thread_id, "state": "unknown"}
    cards = pending_interrupts(snapshot)
    if cards:
        state = "paused"
    elif snapshot.next:
        state = "crashed"                          # вузол почався, але не завершився: продовжити — recover
    elif values.get("approval_result"):
        state = "done"
    else:
        state = values.get("status", "unknown")
    return {"thread_id": thread_id, "state": state, "result": values.get("approval_result", ""),
            "approval": cards[0] if cards else values.get("approval_card"), "executed": values.get("executed"),
            "answer": values.get("answer", ""), "status": values.get("status", ""),
            "reason": values.get("reason", ""), "next": list(snapshot.next or ()),
            "checkpoints": checkpoints(app, thread_id)}


def checkpoints(app, thread_id: str) -> int:
    return sum(1 for _ in app.get_state_history(config_for(thread_id)))


def thread_values(app, thread_id: str) -> dict:
    return dict(app.get_state(config_for(thread_id)).values or {})


def mermaid(app) -> str:
    """Текстовий опис графа (Mermaid): вузли й ребра, які побудувала бібліотека."""
    return app.get_graph().draw_mermaid()


# --- контрольні точки й шифрування --------------------------------------------------------------------

CHECKPOINT_KEY_ENV = "CAMPUS_CHECKPOINT_KEY"   # 16/24/32 символи ASCII; лише в .env, ніколи не в репозиторії


def checkpoint_key() -> bytes | None:
    """Ключ AES зі змінної середовища або None — тоді стан пишеться без шифрування (застосунок попереджає)."""
    import os

    raw = os.getenv(CHECKPOINT_KEY_ENV, "").strip()
    if not raw:
        return None
    key = raw.encode()
    if len(key) not in (16, 24, 32):
        raise ValueError(f"{CHECKPOINT_KEY_ENV}: потрібно 16, 24 або 32 байти, задано {len(key)}")
    return key


def encrypted_serde(key: bytes):
    """Серіалізатор LangGraph, що шифрує кожну контрольну точку AES (режим EAX: шифр + перевірка цілісності)."""
    from langgraph.checkpoint.serde.encrypted import EncryptedSerializer

    return EncryptedSerializer.from_pycryptodome_aes(key=key)


@contextmanager
def sqlite_checkpointer(path: str | Path, key: bytes | None = None):
    """Постійні контрольні точки у файлі SQLite; з ключем — зашифровані.

    Контрольна точка містить повну історію розмови й аргументи дій, тобто персональні дані. Маскування журналу
    (redact.py) її не стосується, тому файл шифруємо: без ключа вміст не прочитати, а підмінений запис не пройде
    перевірку цілісності. Ключ живе поза файлом і поза репозиторієм; втрата ключа = втрата пауз.
    """
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = sqlite3.connect(str(path), check_same_thread=False)
    try:
        yield SqliteSaver(conn, serde=encrypted_serde(key)) if key is not None else SqliteSaver(conn)
    finally:
        conn.close()


def memory_checkpointer():
    from langgraph.checkpoint.memory import InMemorySaver

    return InMemorySaver()


def scan_checkpoint_files(path: str | Path, needle: str) -> dict:
    """Чи трапляється рядок у файлі контрольних точок разом із -wal і -shm (перевірка для тестів і вебчату)."""
    base = Path(path)
    files = [p for p in (base, Path(f"{base}-wal"), Path(f"{base}-shm")) if p.is_file()]
    raw = needle.encode("utf-8")
    found = [p.name for p in files if raw in p.read_bytes()]
    return {"files": [p.name for p in files], "found_in": found, "contains": bool(found)}
