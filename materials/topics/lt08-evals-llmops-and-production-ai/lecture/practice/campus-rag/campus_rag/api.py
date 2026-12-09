"""Сервіс «Кампус» на FastAPI. Запуск: `python -m uvicorn campus_rag.api:app --port 8801`
(або `python -m campus_rag.graph_chat --faults` — з контрольованим показом «Збій після запису»).

Тема 4: `/ask` і кроки її лекційної практики (demo_api.py).
Тема 5: інструменти, обмін із моделлю, MCP, звернення й підтвердження дій (tools_api.py).
Тема 6: обмежений агент, вебчат v11 — `/ui/v11` (chat_api.py, agent_chat.py).
Тема 7: граф LangGraph із policy, паузою й відновленням, вебчат v12 — `/ui` (graph_chat.py).
Порт 8801 — правило курсу: 8000 + тема × 100 + 1.

Автентифікація тут навчальна: роль береться із заголовка X-Demo-Role (student або staff).
У справжньому застосунку роль визначає система входу, а не запит, який може підробити будь-хто.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from .config import load_env

load_env()                         # до імпорту rag: поріг NO_ANSWER_THRESHOLD береться з .env
from .rag import (  # noqa: E402
    NO_ANSWER_TEXT, NO_ANSWER_THRESHOLD, GroundedAnswer, ask_model as _ask_model,
    verify_citations as _verify_citations,
)

_state: dict = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not _state:                                  # моделі завантажуються один раз, під час старту
        init()
    try:
        if _state.get("live_demo"):
            from anyio import to_thread
            from .chat_tools import prepare_product_connection
            await to_thread.run_sync(prepare_product_connection)
            _state["mcp_ready"] = True
        yield
    finally:
        from .graph_chat import set_runtime
        from .mcp_session import close_connections
        set_runtime(None)                         # закрити файл контрольних точок і сховище звернень теми 7
        close_connections()
        if "index" in _state:
            _state["index"].close()


class UTF8JSONResponse(JSONResponse):
    """JSON з явним charset: без нього Windows PowerShell 5.1 (Invoke-RestMethod) читає відповідь як Latin-1 і псує кирилицю."""
    media_type = "application/json; charset=utf-8"


app = FastAPI(title="Довідка «Кампус»", lifespan=lifespan, default_response_class=UTF8JSONResponse,
              description="Довідка «Кампус»: /ask (тема 4), інструменти, MCP і контрольована зміна стану (тема 5), "
                          "обмежений агент — вебчат /ui/v11 (тема 6), граф LangGraph із policy, погодженням і "
                          "відновленням — вебчат /ui (тема 7). Показ — у вебчаті; окремі запити можна надіслати "
                          "тут, у Swagger.")


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """Корінь сервісу відкриває вебчат теми 7: http://127.0.0.1:8801 → /ui. Swagger лишається на /docs."""
    return RedirectResponse(url="/ui")


def _include_practice() -> None:
    from .chat_api import mount_ui, router as chat_router   # вебчат теми 6: /ui/v11, /chat, /chat/sync, /chat/config
    from .demo_api import router                  # тема 4: /info, /demo/*, /search, /answer …
    from .graph_chat import router as graph_router  # тема 7: /ui, /graph/*, /outbox, /journal
    from .release_api import router as release_router  # тема 8: /releases*, /evals/*, /judges/*, /traces/*
    from .tools_api import router as tools_router  # тема 5: /tools, /tools/chat, /mcp/*, /requests, /actions …
    app.include_router(router)
    app.include_router(tools_router)
    app.include_router(graph_router)
    app.include_router(release_router)
    app.include_router(chat_router)
    mount_ui(app)


from .llm import MissingAPIKeyError


@app.exception_handler(MissingAPIKeyError)
async def missing_api_key(_request, exc: MissingAPIKeyError):
    return UTF8JSONResponse({"status": "error", "detail": str(exc)}, status_code=503)

_include_practice()


class AskRequest(BaseModel):
    session_id: str
    question: str


class User(BaseModel):
    name: str
    role: str


def current_user(x_demo_role: str = Header(default="student")) -> User:
    if x_demo_role not in ("student", "staff"):
        raise HTTPException(status_code=403, detail="Невідома роль")
    return User(name=f"demo-{x_demo_role}", role=x_demo_role)


def init(index=None, reranker=None, memory=None, chat=None) -> None:
    """Створює індекс, моделі й пам'ять. Тести передають сюди заглушки."""
    from .corpus import load_chunks
    from .embeddings import get_embedder
    from .index import CampusIndex
    from .memory import SQLiteMemory
    from .rag import default_chat
    from .rerank import Reranker
    from .mcp_session import close_connections

    close_connections()                           # новий стан не використовує клієнта попереднього запуску

    _state["live_demo"] = index is None
    _state["mcp_ready"] = False
    _state["index"] = index or CampusIndex(load_chunks("headings"), get_embedder("e5"))
    if reranker is None and os.getenv("CAMPUS_NO_RERANK") != "1":
        reranker = Reranker()
    _state["reranker"] = reranker
    _state["memory"] = memory or SQLiteMemory()
    _state["chat"] = chat or default_chat
    from . import tools_api
    tools_api._t5.clear()                          # стан теми 5 будується заново над новим індексом


# Тонкі обгортки, щоб обробник нижче читався так само, як у тексті лекції.

def rewrite_query(memory, session_id, question):
    from .memory import rewrite_query as _rewrite

    return _rewrite(memory, session_id, question, _state["chat"])


def hybrid_search(query, role, today, k=20):
    return _state["index"].hybrid_search(query, role, today, k)


def rerank(query, candidate_ids, top=3):
    from .rerank import rerank as _rerank

    if _state["reranker"] is None:                     # полегшений режим без повторного ранжування
        return [(cid, 1.0) for cid in candidate_ids[:top]]
    return _rerank(_state["reranker"], query, candidate_ids, _state["index"].chunk_by_id, top)


def ask_model(question, chunk_ids, history=()):
    return _ask_model(question, chunk_ids, history,
                      chunk_by_id=_state["index"].chunk_by_id, chat=_state["chat"])


def verify_citations(answer, context_ids):
    return _verify_citations(answer, context_ids, _state["index"].chunk_by_id)


def build_history(memory, session_id):
    from .memory import build_history as _build

    return _build(memory, session_id)[:-1]               # без щойно доданого питання


@app.post("/ask", tags=["Тема 4 · П4. Пам'ять і сервіс"], summary="Повний запит до довідки: пам'ять, пошук, відповідь із перевіреними цитатами")
def ask(req: AskRequest, user: User = Depends(current_user)) -> GroundedAnswer:
    memory = _state["memory"]
    memory.add(req.session_id, "user", req.question)
    query = rewrite_query(memory, req.session_id, req.question)            # розділ 5
    candidates = hybrid_search(query, role=user.role, today=date.today())  # розділ 3
    top = rerank(query, [cid for cid, _ in candidates], top=3)
    if not top or top[0][1] < NO_ANSWER_THRESHOLD:                         # розділ 4
        answer = GroundedAnswer(status="no_answer", answer=NO_ANSWER_TEXT)
    else:
        ids = [cid for cid, _ in top]
        try:
            answer = ask_model(req.question, ids, history=build_history(memory, req.session_id))
        except ValueError:                             # відповідь моделі не відповідає схемі
            answer = GroundedAnswer(status="no_answer", answer=NO_ANSWER_TEXT)
        if not verify_citations(answer, ids):
            answer = GroundedAnswer(status="no_answer", answer=NO_ANSWER_TEXT)
    memory.add(req.session_id, "assistant", answer.answer)
    from .memory import update_summary

    update_summary(memory, req.session_id, _state["chat"])
    return answer
