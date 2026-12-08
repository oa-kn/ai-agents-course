"""Тема 7: вебчат v12 «Зміна теми з погодженням» — граф LangGraph, policy, пауза, відновлення, журнал.

Запуск (порт 8701 = 8000 + тема × 100 + 1):
    python -m uvicorn campus_rag.api:app --port 8701
    python -m campus_rag.graph_chat --faults      # те саме + пункт «Збій після запису» в меню показу

Одна розмова вебчату = багато потоків графа: кожне повідомлення починає новий потік `T-…`, попередні
репліки розмови модель отримує з пам'яті теми 4. Пауза, погодження, перезапуск сервера й відновлення
стосуються одного потоку. Демо-сесія (заголовки X-Demo-User, X-Demo-Role) імітує перевірену сесію, а не
вхід у систему: у робочому продукті особу встановлює автентифікація, а право на розмову перевіряє сервер.
"""

from __future__ import annotations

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
from .requests_store import RequestsAdapter, RequestsStore
from .security import SUPERVISOR, TIPS_CHUNK, ObedientLLM, Outbox, Policy, SecureToolbox
from .tools import Session

router = APIRouter(tags=["Тема 7 · Вебчат v12"], dependencies=[Depends(_local_source_demo)])  # лише локально
UI_PAGE = Path(__file__).parent / "ui" / "graph.html"
STUDENTS = ("S-1077", "S-2040")
FAULTS_ENV = "CAMPUS_FAULTS"
Show = Literal["worst_case", "worst_case_no_policy", "crash"]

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
        self.live_deps = self.deps(llm)
        self.live = ag.build_graph(self.live_deps, self.checkpointer)    # граф будується один раз

    def tools(self, rules=None) -> dict:
        box = SecureToolbox(rules, self.adapter, PendingActions(), self.outbox)
        tools = box.registry()
        if rules is None:
            tools["search_rules"] = self.search_handler or live_search_handler()
        return tools

    def deps(self, llm=None, rules=None) -> ag.GraphDeps:
        if llm is None:
            from .lc_model import LangChainLLM
            llm = LangChainLLM()
        return ag.GraphDeps(llm, self.tools(rules), self.adapter, policy=self.policy, budget=CHAT_BUDGET)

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

    def close(self) -> None:
        self.store.close()
        self.stack.close()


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
    return {**view, "pipeline": "v12", "show": show, "nodes": nodes,
            "trace": redact_value(values.get("trace", [])), "decisions": redact_value(values.get("decisions", [])),
            "taint": values.get("taint", []),
            "outbox": rt.outbox.counts(), "requests": rt.store.count(), "encrypted": rt.key is not None}


def _journal(rt: Runtime, event: str, session: Session, data: dict) -> None:
    trace = [{key: row[key] for key in ("крок", "подія", "деталі", "результат") if key in row}
             for row in data.get("trace", [])[-12:]]
    rt.journal.write({"event": event, "user": session.student_id, "role": session.role,
                      "thread_id": data.get("thread_id"), "state": data.get("state"),
                      "result": data.get("result"), "nodes": data.get("nodes"),
                      "decisions": data.get("decisions"), "taint": data.get("taint"),
                      "trace": trace, "outbox": data.get("outbox")})


# --- API ------------------------------------------------------------------------------------------

class GraphChatRequest(BaseModel):
    session_id: str = Field("s1", min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=2000)
    show: Show | None = None


@router.get("/ui", summary="Вебчат v12: зміна теми з погодженням")
def ui():
    if not UI_PAGE.exists():
        return HTMLResponse("<p>Сторінки вебчату ще немає: campus_rag/ui/graph.html</p>", status_code=404)
    return FileResponse(UI_PAGE, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/graph/config", summary="Налаштування вебчату v12")
def graph_config() -> dict:
    from .llm import has_key

    shows = ["worst_case", "worst_case_no_policy", "crash"]
    return {"version": "v12", "key_configured": has_key(), "students": list(STUDENTS), "shows": shows,
            "faults": True, "encrypted": ag.checkpoint_key() is not None, "pipeline": PIPELINE,
            "supervisor": SUPERVISOR}


@router.post("/graph/chat", summary="Повідомлення → новий потік графа: відповідь, пауза або кінцевий стан")
def graph_chat(req: GraphChatRequest, x_demo_user: str = Header(default="S-1077"),
               x_demo_role: str = Header(default="student")) -> dict:
    session = demo_session(x_demo_user, x_demo_role)
    rt = runtime()
    memory = _memory()
    key = _memory_key(req.session_id, session)
    from .memory import build_history

    with rt.lock:
        if req.show in ("worst_case", "worst_case_no_policy"):
            app, deps = rt.show_graph()
        else:
            app, deps = rt.live, None
        runs = (deps or rt.live_deps).runs
        before = len(runs)
        thread_id = ag.new_thread_id()
        state = ag.initial_state(req.message, session, build_history(memory, key),
                                 guarded=req.show != "worst_case_no_policy", crash_after_write=req.show == "crash")
        ag.start(app, state, thread_id)
        data = _payload(rt, app, thread_id, runs[before:], req.show)
        if req.show is None or req.show == "crash":
            memory.add(key, "user", req.message)
            memory.add(key, "assistant", data["answer"] or _pause_text(data))
        _journal(rt, "start", session, data)
    return data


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
        try:
            if before["state"] == "crashed":
                ag.recover(app, thread_id, session)            # той самий потік з останньої контрольної точки
            else:
                ag.resume(app, thread_id, checked, session)
        except ag.SimulatedCrash:
            data = {**_payload(rt, app, thread_id, runs[start_runs:], "crash"), "state": "crashed"}
            _journal(rt, "crashed", session, data)
            raise HTTPException(status_code=503, detail={"status": "crashed", "thread_id": thread_id,
                                                         "requests": data["requests"]})
        data = _payload(rt, app, thread_id, runs[start_runs:], None)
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


@router.post("/graph/attack-eval", summary="Прогін 8 контрольованих сценаріїв атак із моделлю найгіршого випадку (офлайн)")
def graph_attack_eval() -> dict:
    from .attack_eval import evaluate

    report = evaluate()
    return {"unguarded": report["без захисту"], "guarded": report["із захистом"]}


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

    parser = argparse.ArgumentParser(description="«Кампус» теми 7: вебчат v12 на порту 8701")
    parser.add_argument("--faults", action="store_true", help="увімкнути контрольований показ «Збій після запису»")
    parser.add_argument("--port", type=int, default=8701)
    args = parser.parse_args(argv)
    if args.faults:
        os.environ[FAULTS_ENV] = "1"
    uvicorn.run("campus_rag.api:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
