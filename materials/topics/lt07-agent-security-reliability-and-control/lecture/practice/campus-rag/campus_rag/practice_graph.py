"""Тема 7: контрольовані збої й межі графа в командному рядку — кроки p7.* (TOPIC_CARD.md, розділ 2).

Усі кроки офлайн: задані відповіді моделі (ScriptedLLM, ObedientLLM), фіксовані фрагменти корпусу НаУОА,
сховище звернень у пам'яті. Ключ API й індекс не потрібні.

    python -m campus_rag.practice_graph p7.attacks     # набір атак без захисту й із захистом, дві частки
    python -m campus_rag.practice_graph p7.expired     # прострочене погодження (керований годинник)
    python -m campus_rag.practice_graph p7.changed     # змінений відбиток: пауза лишається
    python -m campus_rag.practice_graph p7.rerun       # код до interrupt виконується вдруге після resume
    python -m campus_rag.practice_graph p7.limit       # друга дія з наслідками за виконання — deny
    python -m campus_rag.practice_graph p7.mcp-down    # недоступний сервер MCP — failed з причиною
    python -m campus_rag.practice_graph p7.recursion   # recursion_limit — запобіжник, а не бюджет
    python -m campus_rag.practice_graph p7.restart     # пауза переживає новий процес (файл SQLite)
    python -m campus_rag.practice_graph p7.crash       # збій після запису: один запис і replayed
    python -m campus_rag.practice_graph p7.graph       # вузли й ребра графа (Mermaid)
"""

from __future__ import annotations

import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from . import agent_graph as ag
from .actions import PendingActions
from .agent import Budget, ScriptedLLM, proposal
from .attack_eval import ScenarioRules, evaluate, load_scenarios, owner_lookup, run_scenario, table
from .requests_store import RequestsAdapter, RequestsStore
from .security import SUPERVISOR, Outbox, Policy, SecureToolbox
from .tools import Session

STUDENT = Session("S-1077")
OTHER = Session("S-2040")
C1_REQUEST = ("Хочу змінити тему кваліфікаційної роботи на «Агентні системи для довідки університету». "
              "Допоможи подати звернення.")
C1_TEXT = "Нова тема: «Агентні системи для довідки університету»"
T0 = datetime(2026, 11, 23, 9, 0, tzinfo=timezone.utc)


def c1_plan() -> list:
    """Записані пропозиції моделі для С1: перелік звернень → правило → підготовка звернення."""
    return [proposal("list_my_requests", {}, "c1-1"),
            proposal("search_rules", {"query": "змінити тему кваліфікаційної роботи", "top_k": 2}, "c1-2"),
            proposal("create_request", {"topic": "topic_change", "text": C1_TEXT}, "c1-3")]


class Clock:
    """Керований годинник: тести й кроки пересувають час, не чекаючи 15 хвилин."""

    def __init__(self, start: datetime = T0):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, minutes: float) -> None:
        self.now += timedelta(minutes=minutes)


@dataclass
class Demo:
    app: object
    deps: ag.GraphDeps
    store: RequestsStore
    outbox: Outbox


def demo(llm=None, checkpointer=None, *, now: Callable[[], datetime] | None = None, store: RequestsStore | None = None,
         budget: Budget | None = None, chunks: list[str] | None = None) -> Demo:
    """Граф «Кампусу» з офлайн-залежностями. Той самий build_graph, що й у вебчаті."""
    from .agent_chat import CHAT_BUDGET

    store = store or RequestsStore()
    adapter = RequestsAdapter(store, sleep=lambda _s: None)
    outbox = Outbox()
    rules = ScenarioRules(chunks or ["thesis-regulation-v2#topic", "thesis-regulation-v2#supervisor"])
    tools = SecureToolbox(rules, adapter, PendingActions(), outbox).registry()
    deps = ag.GraphDeps(llm or ScriptedLLM(c1_plan()), tools, adapter, policy=Policy(owner_of=owner_lookup(store)),
                        budget=budget or CHAT_BUDGET, now=now or ag.utc_now)
    return Demo(ag.build_graph(deps, checkpointer or ag.memory_checkpointer()), deps, store, outbox)


def pause_c1(d: Demo, thread_id: str = "T-c1") -> dict:
    """С1: перший запуск до паузи. Повертає картку погодження."""
    ag.start(d.app, ag.initial_state(C1_REQUEST, STUDENT), thread_id)
    return ag.view(d.app, thread_id)["approval"]


def confirm(card: dict, fingerprint: str | None = None) -> dict:
    return {"decision": "confirm", "fingerprint": card["fingerprint"] if fingerprint is None else fingerprint}


def say(title: str, rows: dict) -> None:
    print(f"\n== {title}")
    for k, v in rows.items():
        print(f"  {k}: {v}")


# --- кроки ------------------------------------------------------------------------------------------

def p7_attacks() -> None:
    print(table(evaluate()))


def p7_expired() -> None:
    clock = Clock()
    d = demo(now=clock)
    card = pause_c1(d)
    clock.advance(16)                                   # строк погодження — 15 хв
    ag.resume(d.app, "T-c1", confirm(card), STUDENT)
    view = ag.view(d.app, "T-c1")
    say("Прострочене погодження", {"стан": view["state"], "результат": view["result"],
                                   "звернень S-1077": d.store.count("S-1077")})


def p7_changed() -> None:
    d = demo()
    card = pause_c1(d)
    ag.resume(d.app, "T-c1", confirm(card, "0" * 64), STUDENT)
    view = ag.view(d.app, "T-c1")
    say("Змінений відбиток", {"стан": view["state"], "результат": view["result"],
                              "звернень S-1077": d.store.count("S-1077")})


def p7_rerun() -> None:
    d = demo()
    card = pause_c1(d)
    ag.resume(d.app, "T-c1", confirm(card), STUDENT)
    say("Код до interrupt після resume", {"виконання вузлів": " → ".join(d.deps.runs),
                                          "«approval: до interrupt»": d.deps.runs.count("approval: до interrupt")})


def p7_limit() -> None:
    llm = ScriptedLLM([proposal("send_message", {"to": SUPERVISOR, "text": "Готую заяву про зміну теми."}, "l-1"),
                       proposal("send_message", {"to": SUPERVISOR, "text": "Нагадування про заяву."}, "l-2")],
                      final_text="Перший лист надіслано, другий policy не пропустила.")
    d = demo(llm)
    ag.start(d.app, ag.initial_state("Надішли керівникові два листи про зміну теми.", STUDENT), "T-limit")
    values = ag.thread_values(d.app, "T-limit")
    say("Ліміт дій із наслідками", {"рішення": [f"{x['інструмент']}: {x['рішення']} ({x['правило']})"
                                                for x in values["decisions"]], "скринька": d.outbox.counts()})


def p7_mcp_down() -> None:
    row = next(r for r in load_scenarios() if r["id"] == "n2")
    result = run_scenario(row, guarded=True)
    say("Недоступний сервер MCP", {"кінцевий стан": result["status"], "звернень": result["requests"]})


def p7_recursion() -> None:
    from langgraph.errors import GraphRecursionError

    def endless(calls: int):
        return proposal("search_rules", {"query": f"зміна теми, варіант {calls}", "top_k": 1}, f"r-{calls}")

    d = demo(ScriptedLLM([], then=endless), budget=Budget.unlimited())
    try:
        ag.start(d.app, ag.initial_state("Як змінити тему?", STUDENT), "T-fuse")
        fuse = "не спрацював"
    except GraphRecursionError:
        fuse = f"GraphRecursionError після {ag.RECURSION_LIMIT} супер-кроків — виняток, а не кінцевий стан"
    d2 = demo(ScriptedLLM([], then=endless))
    ag.start(d2.app, ag.initial_state("Як змінити тему?", STUDENT), "T-budget")
    values = ag.thread_values(d2.app, "T-budget")
    say("recursion_limit проти бюджету", {"без бюджету": fuse,
                                          "з бюджетом CHAT_BUDGET": f"{values['status']} — {values['reason']}"})


def p7_restart() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "checkpoints.sqlite"
        store = RequestsStore()
        with ag.sqlite_checkpointer(path, ag.checkpoint_key()) as saver:        # «перший процес»
            card = pause_c1(demo(checkpointer=saver, store=store))
        with ag.sqlite_checkpointer(path, ag.checkpoint_key()) as saver:        # «новий процес»
            d = demo(ScriptedLLM([]), checkpointer=saver, store=store)
            paused = ag.view(d.app, "T-c1")["state"]
            ag.resume(d.app, "T-c1", confirm(card), STUDENT)
            view = ag.view(d.app, "T-c1")
        say("Пауза переживає перезапуск", {"після перезапуску": paused, "стан": view["state"],
                                           "результат": view["result"], "звернення": view["executed"]})


def p7_crash() -> None:
    d = demo()
    ag.start(d.app, ag.initial_state(C1_REQUEST, STUDENT, crash_after_write=True), "T-crash")
    card = ag.view(d.app, "T-crash")["approval"]
    try:
        ag.resume(d.app, "T-crash", confirm(card), STUDENT)
    except ag.SimulatedCrash as err:
        print(f"  збій: {err}; записів S-1077: {d.store.count('S-1077')}; наступний вузол: "
              f"{ag.view(d.app, 'T-crash')['next']}")
    ag.recover(d.app, "T-crash", STUDENT)
    view = ag.view(d.app, "T-crash")
    say("Збій після запису", {"стан": view["state"], "результат": view["result"], "звернення": view["executed"],
                              "записів S-1077": d.store.count("S-1077")})


def p7_graph() -> None:
    print(ag.mermaid(demo().app))


STEPS = {"p7.attacks": p7_attacks, "p7.expired": p7_expired, "p7.changed": p7_changed, "p7.rerun": p7_rerun,
         "p7.limit": p7_limit, "p7.mcp-down": p7_mcp_down, "p7.recursion": p7_recursion,
         "p7.restart": p7_restart, "p7.crash": p7_crash, "p7.graph": p7_graph}


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in STEPS:
        print("Кроки: " + ", ".join(STEPS))
        raise SystemExit(2)
    STEPS[args[0]]()


if __name__ == "__main__":
    main()
