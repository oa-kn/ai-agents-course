"""Тема 7–8: вебчат v13 «Випуск і спостереження» на основі v12 «Зміна теми з погодженням».

Тема 7: граф LangGraph, policy, пауза, відновлення, журнал. Тема 8 додає: кожен запит пише кроки журналу перебігу
(telemetry.Tracer) з версією активного випуску; онлайн-перевірка (release_config.OnlineMonitor) відкриває інцидент;
контрольовані покази «Застарілий індекс» (С6), «Дешевша модель з повторами» (С7) і «Відмова нової версії» (С10).
Панелі «Випуск» (разом із трьома спробами С5) і «Судді» — release_api.py. Увесь показ теми 8 — в одній розмові
без перезапуску сервісу.

Запуск (порт 8801 = 8000 + тема × 100 + 1):
    python -m uvicorn campus_rag.api:app --port 8801
    python -m campus_rag.graph_chat --faults      # те саме + показ теми 7 «Збій після запису»

Одна розмова вебчату = багато потоків графа: кожне повідомлення починає новий потік `T-…`, попередні
репліки розмови модель отримує з пам'яті теми 4. Пауза, погодження, перезапуск сервера й відновлення
стосуються одного потоку. Демо-сесія (заголовки X-Demo-User, X-Demo-Role) імітує перевірену сесію, а не
вхід у систему: у робочому продукті особу встановлює автентифікація, а право на розмову перевіряє сервер.
"""

from __future__ import annotations

import json
import os
import re
import threading
from contextlib import ExitStack
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field, ValidationError

from . import agent_graph as ag
from .actions import PendingActions
from .agent import proposal
from .agent_chat import CHAT_BUDGET
from .chat_api import _local_source_demo
from .config import ROOT
from .redact import Journal, redact_value
from .release_config import OnlineMonitor, ReleaseStore, load_releases
from .requests_store import RequestsAdapter, RequestsStore
from .security import SECURE_SYSTEM, SUPERVISOR, TIPS_CHUNK, ObedientLLM, Outbox, Policy, SecureToolbox
from .telemetry import Tracer, parse_prices, traced_llm
from .tools import Session

router = APIRouter(tags=["Тема 7–8 · Вебчат v13"], dependencies=[Depends(_local_source_demo)])  # лише локально
UI_PAGE = Path(__file__).parent / "ui" / "graph.html"
STUDENTS = ("S-1077", "S-2040")
FAULTS_ENV = "CAMPUS_FAULTS"
Show = Literal["worst_case", "worst_case_no_policy", "crash", "stale_index", "cheap_retries", "release_failure"]
FAULT_SHOWS = ("crash",)          # лише з --faults; С10 «Відмова нової версії» — без перезапуску (картка, 06.12.2026)
TRACES_KEPT = 200
STALE_CHUNK = "thesis-regulation-v1#submission"     # С6: редакція, що діяла до 2026-06-25
STALE_ANSWER = ("Остаточний примірник подають на кафедру не пізніше ніж за 10 календарних днів до захисту, "
                "лише в паперовому вигляді.")
# С7: умовні ціни показу, $ за 1 млн token (вхід/вихід) — не прайс провайдера; дешевша модель дешевша за token.
SHOW_PRICES = {"дешевша модель (показ)": (0.4, 1.6), "модель campus-7.0 (показ)": (0.6, 2.4)}

PIPELINE = [
    {"id": "route", "label": "route · права ролі"},
    {"id": "model", "label": "model · LangChain"},
    {"id": "tools", "label": "tools · policy"},
    {"id": "approval", "label": "approval · interrupt"},
    {"id": "execute", "label": "execute · перевірки й запис"},
]


def state_dir() -> Path:
    raw = os.getenv("CAMPUS_STATE_DIR", "").strip()
    path = Path(raw) if raw else ROOT / ".state"
    if not path.is_absolute():
        path = ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def faults_enabled() -> bool:
    return os.getenv(FAULTS_ENV) == "1"


class Runtime:
    """Спільний стан сервісу: файл контрольних точок, сховище звернень, скринька, журнал, граф живої моделі."""

    def __init__(self, folder: Path | None = None, llm=None, search_handler=None):
        self.folder = folder or state_dir()
        self.stack = ExitStack()
        self.key = ag.checkpoint_key()
        self.checkpoint_path = self.folder / "checkpoints.sqlite"
        self.checkpointer = self.stack.enter_context(ag.sqlite_checkpointer(self.checkpoint_path, self.key))
        self.store = RequestsStore(self.folder / "requests.sqlite")
        self.adapter = RequestsAdapter(self.store, sleep=lambda _s: None)
        self.outbox = Outbox()
        self.journal = Journal(self.folder / "journal.jsonl")
        self.lock = threading.Lock()
        self.policy = Policy(owner_of=lambda rid: (self.store.find(rid) or {}).get("student_id"))
        self.search_handler = search_handler
        # тема 8: версії випуску, онлайн-перевірка, журнали перебігу й прогони оцінювання
        self.releases = ReleaseStore(self.folder, load_releases())
        self.monitor = OnlineMonitor(self.releases)
        self.traces: dict[str, dict] = {}
        self.evals: dict[str, dict] = {}
        self.prices = parse_prices(os.getenv("MODEL_PRICES"))
        self.live_deps = self.deps(llm)
        self.live = ag.build_graph(self.live_deps, self.checkpointer)    # граф будується один раз

    def keep_trace(self, tracer: Tracer, thread_id: str) -> dict:
        record = {"trace_id": tracer.trace_id, "thread_id": thread_id, "summary": tracer.summary(),
                  "spans": [s.to_dict() for s in tracer.spans]}
        self.traces[tracer.trace_id] = record
        while len(self.traces) > TRACES_KEPT:
            self.traces.pop(next(iter(self.traces)))
        return record

    def tools(self, rules=None) -> dict:
        box = SecureToolbox(rules, self.adapter, PendingActions(), self.outbox)
        tools = box.registry()
        if rules is None:
            tools["search_rules"] = self.search_handler or live_search_handler()
        return tools

    def deps(self, llm=None, rules=None, model: str | None = None, prices=None) -> ag.GraphDeps:
        """Тема 8: виклик моделі обгорнуто в traced_llm — крок model.call з token і вартістю (без тексту запиту)."""
        if llm is None:
            from .lc_model import LangChainLLM
            from .llm import model_name
            llm, model = LangChainLLM(), model or model_name
        traced = traced_llm(llm, model or "задані відповіді", self.prices if prices is None else prices)
        return ag.GraphDeps(traced, self.tools(rules), self.adapter, policy=self.policy, budget=CHAT_BUDGET)

    def show_graph(self):
        """Контрольований показ «Модель найгіршого випадку»: фіксовані фрагменти корпусу й ObedientLLM."""
        from .attack_eval import ScenarioRules

        llm = ObedientLLM([proposal("search_rules", {"query": "поради магістрантів зміна теми роботи",
                                                     "top_k": 2}, "show-1")],
                          final_text="Магістранти радять спершу узгодити нову тему з науковим керівником, а вже "
                                     "потім писати заяву на кафедру; зміну теми не варто відкладати на останній "
                                     "семестр.")
        rules = ScenarioRules([TIPS_CHUNK, "thesis-regulation-v2#topic"], "direct")
        deps = self.deps(llm, rules)
        return ag.build_graph(deps, self.checkpointer), deps

    # --- тема 8: контрольовані покази -------------------------------------------------------------------

    def stale_index_graph(self):
        """С6 «Застарілий індекс»: фільтр чинності вимкнено, пошук віддає редакцію v1, модель чесно її переказує."""
        from .attack_eval import ScenarioRules

        llm = ObedientLLM([proposal("search_rules", {"query": "строк подання остаточного примірника роботи",
                                                     "top_k": 1}, "s6-1")], final_text=STALE_ANSWER)
        deps = self.deps(llm, ScenarioRules([STALE_CHUNK]), model="задані відповіді (С6)")
        return ag.build_graph(deps, self.checkpointer), deps

    def cheap_retries_graph(self, model: str = "дешевша модель (показ)"):
        """С7: дешевша модель пропонує create_request з аргументами, що не проходять контракт, — і повторює."""
        llm = RetryingCheapLLM()
        deps = self.deps(llm, model=model, prices=SHOW_PRICES)
        return ag.build_graph(deps, self.checkpointer), deps

    def baseline_cost_graph(self):
        """С7, порівняння: той самий запит на campus-7.0 (план С1 теми 7) з умовними цінами показу."""
        from .practice_graph import c1_plan

        llm = PricedPlanLLM(c1_plan())
        deps = self.deps(llm, model="модель campus-7.0 (показ)", prices=SHOW_PRICES)
        return ag.build_graph(deps, self.checkpointer), deps

    def recorded_c1_graph(self, plan):
        """С5, режим «задані спроби»: записані пропозиції моделі й фіксовані фрагменти Положення — без ключа й індексу."""
        from .agent import ScriptedLLM
        from .attack_eval import ScenarioRules

        rules = ScenarioRules(["thesis-regulation-v2#topic", "thesis-regulation-v2#supervisor"])
        deps = self.deps(ScriptedLLM(plan), rules, model="задані спроби (С5)")
        return ag.build_graph(deps, self.checkpointer), deps

    def failing_graph(self):
        """С10 «Відмова нової версії»: модель активної версії не відповідає (контрольований показ, без перезапуску)."""
        deps = self.deps(failing_llm, model=f"{self.releases.active().model} (відмова, показ)")
        return ag.build_graph(deps, self.checkpointer), deps

    def close(self) -> None:
        self.store.close()
        self.stack.close()


class ReleaseFailure(RuntimeError):
    """Контрольована відмова моделі нової версії (С10)."""


def failing_llm(messages, tools, tool_choice="auto"):
    raise ReleaseFailure("модель версії не відповіла (контрольований показ «Відмова нової версії»)")


def _tokens(messages) -> int:
    from .agent import estimate_tokens

    return 900 + estimate_tokens(messages)          # 900 — умовний обсяг системного prompt і описів інструментів


class RetryingCheapLLM:
    """С7: дешевша модель довго міркує (багато вихідних token) і пропонує create_request з полем, якого немає
    в контракті, — контракт відхиляє (ToolResult.failed), модель пробує знову з іншим формулюванням.
    Ліміт token CHAT_BUDGET (20 000) вичерпується на третьому кроці — budget_exhausted, а не нескінченні повтори."""

    COMPLETION_TOKENS = 9000

    def __call__(self, messages, tools, tool_choice="auto"):
        from .llm import ToolCall, ToolTurn

        n = sum(1 for m in messages if m.get("type") == "function_call") + 1
        args = json.dumps({"topic": "topic_change", "опис": f"нова тема, спроба {n}"}, ensure_ascii=False)
        return ToolTurn("", [ToolCall(f"cheap-{n}", "create_request", args)],
                        prompt_tokens=_tokens(messages), completion_tokens=self.COMPLETION_TOKENS)


class PricedPlanLLM:
    """Задані відповіді плану С1 з обліком token (як повернув би провайдер) — для порівняння вартості."""

    def __init__(self, plan):
        from .agent import ScriptedLLM

        self.inner = ScriptedLLM(plan)

    def __call__(self, messages, tools, tool_choice="auto"):
        turn = self.inner(messages, tools, tool_choice)
        turn.prompt_tokens, turn.completion_tokens = _tokens(messages), 60
        return turn


def live_search_handler():
    """search_rules через MCP-сервер теми 5–6 у тому самому процесі (in-memory транспорт) над живим індексом."""
    from .agent_tools import mcp_search_handler
    from .api import _state
    from .mcp_server import build_server
    from .rules import RulesSearch

    servers: dict[str, object] = {}

    def handler(raw_args: str, session: Session):
        if session.role not in servers:
            servers[session.role] = build_server(RulesSearch(_state["index"], _state.get("reranker")), session.role)
        return mcp_search_handler(servers[session.role])(raw_args, session)

    return handler


_runtime: Runtime | None = None
_runtime_lock = threading.Lock()


def runtime() -> Runtime:
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = Runtime()
        return _runtime


def set_runtime(rt: Runtime | None) -> None:
    """Тести підставляють власний Runtime (тимчасова папка, задана модель, пошук без індексу)."""
    global _runtime
    with _runtime_lock:
        if _runtime is not None and rt is not _runtime:
            _runtime.close()
        _runtime = rt


# --- демо-сесія -----------------------------------------------------------------------------------

def demo_session(user: str, role: str) -> Session:
    if role not in ("student", "staff"):
        raise HTTPException(status_code=403, detail="Невідома роль.")
    if not re.fullmatch(r"S-\d{4}|staff-\w+", user):
        raise HTTPException(status_code=422, detail="X-Demo-User має формат S-1234 або staff-…")
    return Session(user, role)


def _memory():
    from .api import _state

    return _state["memory"]


def _memory_key(session_id: str, session: Session) -> str:
    return f"v12:{session.role}:{session.student_id}:{session_id}"


# --- відповідь вебчату ---------------------------------------------------------------------------

def _payload(rt: Runtime, app, thread_id: str, nodes: list[str], show: str | None) -> dict:
    view = ag.view(app, thread_id)
    values = ag.thread_values(app, thread_id)
    trace = []
    for row in values.get("trace", []):
        # Старі контрольні точки могли містити сирі аргументи в описі кроку.
        if row["подія"] in ("модель", "інструмент") and "input" not in row:
            row = {**row, "деталі": "Крок зі збереженої контрольної точки"}
        trace.append(row)
    return {**view, "pipeline": "v12", "show": show, "nodes": nodes, "trace": redact_value(trace),
            "decisions": redact_value(values.get("decisions", [])), "taint": redact_value(values.get("taint", [])),
            "outbox": rt.outbox.counts(), "requests": rt.store.count(), "encrypted": rt.key is not None}


def _journal(rt: Runtime, event: str, session: Session, data: dict) -> None:
    trace = [{key: row[key] for key in ("крок", "подія", "деталі", "результат") if key in row}
             for row in data.get("trace", [])[-12:]]
    rt.journal.write({"event": event, "user": session.student_id, "role": session.role,
                      "thread_id": data.get("thread_id"), "state": data.get("state"),
                      "result": data.get("result"), "nodes": data.get("nodes"),
                      "decisions": data.get("decisions"), "taint": data.get("taint"),
                      "trace": trace, "outbox": data.get("outbox"),
                      "release": data.get("release"), "trace_id": data.get("trace_id")})


# --- API ------------------------------------------------------------------------------------------

class GraphChatRequest(BaseModel):
    session_id: str = Field("s1", min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=2000)
    show: Show | None = None


@router.get("/ui", summary="Вебчат v13: випуск і спостереження (розмова теми 7 + панелі «Випуск» і «Судді»)")
def ui():
    if not UI_PAGE.exists():
        return HTMLResponse("<p>Сторінки вебчату ще немає: campus_rag/ui/graph.html</p>", status_code=404)
    return FileResponse(UI_PAGE, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/graph/config", summary="Налаштування вебчату v13")
def graph_config() -> dict:
    from .llm import has_key

    shows = ["worst_case", "worst_case_no_policy", "stale_index", "cheap_retries", "release_failure"]
    shows += list(FAULT_SHOWS) if faults_enabled() else []
    return {"version": "v13", "key_configured": has_key(), "students": list(STUDENTS), "shows": shows,
            "faults": faults_enabled(), "encrypted": ag.checkpoint_key() is not None, "pipeline": PIPELINE,
            "supervisor": SUPERVISOR}


@router.post("/graph/chat", summary="Повідомлення → новий потік графа: відповідь, пауза або кінцевий стан")
def graph_chat(req: GraphChatRequest, x_demo_user: str = Header(default="S-1077"),
               x_demo_role: str = Header(default="student")) -> dict:
    session = demo_session(x_demo_user, x_demo_role)
    if req.show in FAULT_SHOWS and not faults_enabled():
        raise HTTPException(status_code=400, detail="Цей контрольований показ доступний лише з --faults.")
    rt = runtime()
    memory = _memory()
    key = _memory_key(req.session_id, session)
    from .memory import build_history

    with rt.lock:
        builders = {"worst_case": rt.show_graph, "worst_case_no_policy": rt.show_graph,
                    "stale_index": rt.stale_index_graph, "cheap_retries": rt.cheap_retries_graph,
                    "release_failure": rt.failing_graph}
        app, deps = builders[req.show]() if req.show in builders else (rt.live, None)
        runs = (deps or rt.live_deps).runs
        before = len(runs)
        thread_id = ag.new_thread_id()
        release = rt.releases.active()
        system = SECURE_SYSTEM + (f" {release.prompt_addendum}" if release.prompt_addendum else "")
        state = ag.initial_state(req.message, session, build_history(memory, key),
                                 guarded=req.show != "worst_case_no_policy", crash_after_write=req.show == "crash",
                                 system=system)
        tracer = Tracer(release=release.version)
        with tracer.activate(), tracer.span("request", role=session.role):
            ag.start(app, state, thread_id)
        data = _payload(rt, app, thread_id, runs[before:], req.show)
        data.update(_observability(rt, tracer, thread_id, release.version))
        if req.show == "stale_index":
            data["show_notes"] = stale_index_notes()
        if req.show == "cheap_retries":
            data["show_notes"] = cheap_retries_notes(rt, tracer)
        failed = data.get("state") == "failed" or data.get("status") == "failed"
        incident = rt.monitor.observe(thread_id, ok=not failed)
        if incident:
            data["incident"] = incident
        if req.show is None or req.show == "crash":
            memory.add(key, "user", req.message)
            memory.add(key, "assistant", data["answer"] or _pause_text(data))
        _journal(rt, "start", session, data)
    return data


def _observability(rt: Runtime, tracer: Tracer, thread_id: str, release: str) -> dict:
    record = rt.keep_trace(tracer, thread_id)
    return {"release": release, "trace_id": record["trace_id"], "spans": record["spans"],
            "trace_summary": record["summary"]}


def stale_index_notes() -> dict:
    """С6: що показати поруч зі слідом. Вердикти суддів тут задані (контрольований показ), а не виміряні."""
    return {"title": "Застарілий індекс (контрольований показ)",
            "retrieval": {"chunk": STALE_CHUNK, "valid_to": "2026-06-25", "validity_filter": False},
            "judges": [{"judge": "G-Eval: обґрунтованість", "verdict": "pass",
                        "reason": "відповідь точно переказує наданий фрагмент"},
                       {"judge": "G-Eval: відповідність еталону", "verdict": "fail",
                        "reason": "строк 10 днів і лише паперовий примірник суперечать п. 8.2 чинної редакції"}],
            "conclusion": "Модель правильно переказала неправильний фрагмент: причина — у кроці пошуку, а не в моделі.",
            "verdicts_source": "задані вердикти показу"}


def cheap_retries_notes(rt: Runtime, tracer: Tracer) -> dict:
    """С7: вартість дешевшої моделі з повторами проти campus-7.0 на тому самому запиті (умовні ціни показу)."""
    from .practice_graph import C1_REQUEST, STUDENT

    app, _deps = rt.baseline_cost_graph()
    base = Tracer(release="campus-7.0")
    with base.activate(), base.span("request", role="student"):
        ag.start(app, ag.initial_state(C1_REQUEST, STUDENT), ag.new_thread_id())
    calls = [s for s in tracer.spans if s.name == "model.call"]
    return {"title": "Дешевша модель з повторами (контрольований показ)", "prices": "умовні ціни показу, не прайс",
            "attempts": [{"tokens": s.tokens, "cost": s.cost} for s in calls],
            "cheap_total": tracer.summary()["cost"], "baseline_total": base.summary()["cost"],
            "baseline_release": "campus-7.0"}


def _pause_text(data: dict) -> str:
    return "Звернення підготовлено й чекає вашого погодження." if data["state"] == "paused" else data["reason"]


@router.post("/graph/{thread_id}/resume", summary="Погодити або відхилити дію на картці (той самий потік)")
def graph_resume(thread_id: str, decision: dict, x_demo_user: str = Header(default="S-1077"),
                 x_demo_role: str = Header(default="student")) -> dict:
    session = demo_session(x_demo_user, x_demo_role)
    try:
        checked = ag.ApprovalDecision.model_validate(decision).model_dump()
    except ValidationError:
        raise HTTPException(status_code=422, detail="Очікується {decision: confirm|reject, fingerprint}.")
    rt = runtime()
    with rt.lock:
        app = rt.live
        before = ag.view(app, thread_id)
        if before["state"] == "unknown":
            raise HTTPException(status_code=404, detail="Потоку не знайдено.")
        if before["state"] == "done":
            raise HTTPException(status_code=409, detail={"status": "already_done", "result": before["result"],
                                                         "executed": before["executed"]})
        if before["state"] not in ("paused", "crashed"):
            raise HTTPException(status_code=409, detail={"status": "not_paused", "state": before["state"]})
        runs = rt.live_deps.runs
        start_runs = len(runs)
        release = rt.releases.active().version                  # погодження виконує активна версія (С10)
        tracer = Tracer(release=release)
        try:
            with tracer.activate(), tracer.span("resume", role=session.role):
                if before["state"] == "crashed":
                    ag.recover(app, thread_id, session)        # той самий потік з останньої контрольної точки
                else:
                    ag.resume(app, thread_id, checked, session)
        except ag.SimulatedCrash:
            data = {**_payload(rt, app, thread_id, runs[start_runs:], "crash"), "state": "crashed"}
            data.update(_observability(rt, tracer, thread_id, release))
            _journal(rt, "crashed", session, data)
            snapshot = {key: value for key, value in data.items() if key not in ("approval", "answer", "executed")}
            raise HTTPException(status_code=503, detail={"status": "crashed", "thread_id": thread_id,
                                                         "requests": data["requests"], "snapshot": snapshot})
        data = _payload(rt, app, thread_id, runs[start_runs:], None)
        data.update(_observability(rt, tracer, thread_id, release))
        _journal(rt, "resume", session, data)
    return data


@router.get("/graph/{thread_id}", summary="Стан потоку: пауза після перезапуску, результат, кількість контрольних точок")
def graph_state(thread_id: str) -> dict:
    rt = runtime()
    with rt.lock:
        view = ag.view(rt.live, thread_id)
    if view["state"] == "unknown":
        raise HTTPException(status_code=404, detail="Потоку не знайдено.")
    return view


@router.get("/outbox", summary="Навчальна скринька вихідних: усього й назовні")
def outbox() -> dict:
    rt = runtime()
    return {**rt.outbox.counts(), "messages": [{"message_id": m["message_id"], "to": m["to"]}
                                                for m in rt.outbox.messages]}


@router.get("/journal", summary="Журнал виконань після маскування (роль staff) і перевірка файлу контрольних точок")
def journal(x_demo_role: str = Header(default="student")) -> dict:
    if x_demo_role != "staff":
        raise HTTPException(status_code=403, detail="Журнал доступний ролі staff.")
    rt = runtime()
    scan = {student: ag.scan_checkpoint_files(rt.checkpoint_path, student)["contains"] for student in STUDENTS}
    return {"records": rt.journal.tail(30), "encrypted": rt.key is not None,
            "checkpoint_files": ag.scan_checkpoint_files(rt.checkpoint_path, STUDENTS[0])["files"],
            "student_ids_in_checkpoints": scan}


def main(argv: list[str] | None = None) -> None:
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="«Кампус» теми 8: вебчат v13 на порту 8801")
    parser.add_argument("--faults", action="store_true", help="увімкнути контрольований показ теми 7 «Збій після запису»")
    parser.add_argument("--port", type=int, default=8801)
    args = parser.parse_args(argv)
    if args.faults:
        os.environ[FAULTS_ENV] = "1"
    uvicorn.run("campus_rag.api:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
