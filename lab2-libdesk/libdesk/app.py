"""HTTP-сервіс «Абонемент» (FastAPI, порт 8510).

    python -m libdesk.app                                   # OpenRouter, модель з config.PROVIDERS
    python -m libdesk.app --provider openai
    python -m libdesk.app --model <id>                      # заміна моделі параметром запуску
    python -m libdesk.app --llm scripted                    # підготовлені відповіді (mock, без ключа)
    python -m libdesk.app --base-url http://127.0.0.1:9/v1  # модель недоступна (для --expect-degraded)
    python -m libdesk.app --db var/verify.sqlite            # окрема порожня база для lab2_verify.py
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import config
from .actions import ActionError, Actions
from .assistant import Assistant
from .loans import LoanIn, RuleError, Store
from .rag import answer_question
from .search_service import SearchService
from .tools import Session, ToolHost

STATIC = Path(__file__).parent / "static"


@dataclass
class Services:
    search: SearchService
    llm: Any
    store: Store
    actions: Actions
    host: ToolHost
    assistant: Assistant
    notes: list[str] = field(default_factory=list)
    mcp: dict[str, Any] = field(default_factory=dict)
    today: Any = date.today


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    mode: str = config.DEFAULT_MODE


class AssistantIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class ConfirmIn(BaseModel):
    fingerprint: str = Field(min_length=1, max_length=128)


def err(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message, **extra})


def create_app(svc: Services) -> FastAPI:
    app = FastAPI(title="Абонемент — сервіс видач бібліотеки", version="0.1.0")

    def session(x_demo_user: str | None = Header(None), x_demo_role: str | None = Header(None)) -> Session:
        """НАВЧАЛЬНА заміна автентифікації: у продукті роль бере сервер із входу користувача."""
        return Session(user=x_demo_user or "", role=x_demo_role or "")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/status")
    def status():
        r = svc.search.retriever
        return {"llm": getattr(svc.llm, "label", "?"), "embedder": getattr(r.embedder, "name", None),
                "reranker": getattr(r.reranker, "name", None), "notes": svc.notes,
                "chunks": len(r.chunks), "loans": svc.store.count()}

    # --- видачі (ручне створення й перегляд) ---
    @app.get("/loans")
    def list_loans(reader_id: str | None = Query(None)):
        return {"loans": svc.store.list_loans(reader_id)}

    @app.post("/loans", status_code=201)
    def create_loan(body: LoanIn, x_demo_role: str | None = Header(None), x_demo_user: str | None = Header(None)):
        if x_demo_role is not None and x_demo_role != "librarian":
            raise err(403, "forbidden", "Оформлювати видачі може лише бібліотекар")
        try:
            loan, _ = svc.store.create_loan(body, created_by=x_demo_user or "desk")
        except RuleError as e:
            raise err(409, e.code, e.message, source=e.source)
        return loan

    # --- довідка ---
    @app.post("/ask")
    def ask(body: AskIn, s: Session = Depends(session)):
        if body.mode not in config.MODES:
            raise err(422, "unknown_mode", f"mode має бути одним з {config.MODES}")
        return answer_question(svc.search, svc.llm, body.question, s.role, svc.today(), body.mode)

    # --- помічник і підтвердження ---
    @app.post("/assistant")
    def assistant(body: AssistantIn, s: Session = Depends(session)):
        return svc.assistant.run(body.message, s)

    @app.get("/assistant/history")
    def history(s: Session = Depends(session)):
        return {"messages": svc.store.recent_messages(s.user, 50)}

    @app.get("/actions")
    def actions(s: Session = Depends(session)):
        return {"actions": svc.actions.list_for(s.user)}

    @app.post("/actions/{action_id}/confirm")
    def confirm(action_id: str, body: ConfirmIn, s: Session = Depends(session)):
        try:
            loan, replayed = svc.actions.confirm(action_id, body.fingerprint, s.user, s.role)
        except ActionError as e:
            raise err(e.status, e.code, e.message)
        if not replayed:   # підтверджений результат стає частиною історії розмови
            svc.store.add_message(s.user, "assistant",
                                  f"Видачу {loan['loan_id']} підтверджено: «{loan['title']}», "
                                  f"читач {loan['reader_id']}, повернути до {loan['due_on']}.")
        return {"loan": loan, "replayed": replayed}

    @app.post("/actions/{action_id}/cancel")
    def cancel(action_id: str, s: Session = Depends(session)):
        try:
            return svc.actions.cancel(action_id, s.user)
        except ActionError as e:
            raise err(e.status, e.code, e.message)

    # --- доказ роботи MCP без моделі ---
    @app.get("/mcp/{server}/tools")
    def mcp_tools(server: str, role: str = "reader"):
        client = svc.mcp.get(server)
        if server == "rules":
            client = svc.host.rules_server(role)
        if client is None:
            raise err(404, "unknown_server", server)
        try:
            return client.list_tools()
        except Exception as e:
            return JSONResponse({"server": server, "error": f"{type(e).__name__}: {e}"}, status_code=503)

    return app


# --- збирання сервісу ----------------------------------------------------------------------------

def build_services(args) -> Services:
    from dotenv import load_dotenv

    from .llm import DisabledLLM, build_live_adapter
    from .mcp_clients import (MCPHub, StdioServer, catalog_server_params, filesystem_server_params,
                              rules_server_params)
    from .scripted import ScriptedLLM
    from .search_service import build_search_service

    config.load_env()
    search, notes = build_search_service(load_models=not args.no_models)
    if args.llm == "scripted":
        llm = ScriptedLLM()
    elif args.llm == "off":
        llm = DisabledLLM()
    else:
        llm = build_live_adapter(args.provider, args.model, args.base_url)

    config.VAR_DIR.mkdir(exist_ok=True)
    store = Store(args.db)
    actions = Actions(store)
    hub = MCPHub()
    rules: dict[str, StdioServer] = {}

    def rules_server(role: str) -> StdioServer:          # окремий процес на роль (роль — при запуску)
        if role not in rules:
            rules[role] = StdioServer(hub, f"libdesk-rules[{role}]", rules_server_params(role),
                                      {"search_rules"}, prefix="mcp")
        return rules[role]

    fs = StdioServer(hub, "filesystem", filesystem_server_params(config.EDITIONS_DIR), {"read_text_file"},
                     prefix="fs", call_timeout=10, start_timeout=30)
    catalog = StdioServer(hub, "libdesk-catalog", catalog_server_params(args.catalog_url), {"search_books"},
                          prefix="external", call_timeout=config.EXTERNAL_TIMEOUT_S, start_timeout=30)
    def warm_up():   # запускаємо MCP-сервери правил заздалегідь, щоб перший запит не чекав на моделі
        for role in ("librarian", "reader"):
            try:
                rules_server(role).list_tools()
            except Exception as e:
                print(f"[libdesk] MCP rules[{role}] не стартував: {e}", file=sys.stderr)
    import threading
    threading.Thread(target=warm_up, daemon=True).start()
    host = ToolHost(store, actions, rules_server, fs, catalog)
    return Services(search, llm, store, actions, host, Assistant(llm, host, store), notes,
                    {"filesystem": fs, "catalog": catalog})


def main() -> None:
    import uvicorn

    p = argparse.ArgumentParser(description="Абонемент (ЛР 2)")
    p.add_argument("--provider", choices=sorted(config.PROVIDERS), default="openrouter")
    p.add_argument("--model", default=None, help="ідентифікатор моделі (інакше — з config.PROVIDERS)")
    p.add_argument("--base-url", default=None, help="інша адреса API (напр. недоступна — для деградації)")
    p.add_argument("--llm", choices=["live", "scripted", "off"], default="live")
    p.add_argument("--db", default=str(config.VAR_DIR / "libdesk.sqlite"))
    p.add_argument("--no-models", action="store_true", help="не завантажувати моделі HF (лише BM25)")
    p.add_argument("--catalog-url", default=None, help="інша адреса Open Library (для контрольованого збою)")
    p.add_argument("--port", type=int, default=config.PORT)
    args = p.parse_args()
    if args.no_models:
        import os
        os.environ["LIBDESK_NO_MODELS"] = "1"   # те саме бачить і дочірній сервер MCP
    svc = build_services(args)
    print(f"[libdesk] LLM: {getattr(svc.llm, 'label', '?')}; моделі: {svc.notes or 'ok'}", file=sys.stderr)
    uvicorn.run(create_app(svc), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()