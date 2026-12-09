"""Вебчат «Кампусу» v11 і журнал обмеженого циклу агента."""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent_chat, source_chat
from .llm import has_key
from .tools import Session
from .trace import Tracer


def _local_source_demo(request: Request) -> None:
    if (
        not request.client
        or request.client.host not in {"127.0.0.1", "::1"}
        or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise HTTPException(status_code=403, detail="Демонстрація джерел доступна лише локально.")


router = APIRouter(dependencies=[Depends(_local_source_demo)])
UI_PAGE = Path(__file__).parent / "ui" / "index.html"


def mount_ui(app) -> None:
    app.mount("/ui-static", StaticFiles(directory=UI_PAGE.parent), name="chat-ui-static")


_lock = threading.Lock()
_turns: dict[str, list[dict]] = {}


class ChatRequest(BaseModel):
    session_id: str = Field("s1", min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=2000)
    demo: agent_chat.Demo | None = None


def _role(role: str) -> str:
    if role not in ("student", "staff"):
        raise HTTPException(status_code=403, detail="Невідома роль.")
    return role


def _key(session_id: str, role: str, student: str) -> str:
    return f"v11:kn-3-demo:{role}:{student}:{session_id}"


def _memory():
    from .api import _state

    return _state["memory"]


def _require_index_access(role: str) -> None:
    if role != "staff":
        raise HTTPException(status_code=403, detail="Матеріали практики КН-3 відкриті для ролі staff: оберіть її у вебчаті.")
    if not source_chat.enabled():
        raise HTTPException(status_code=503, detail="Немає індексу практики КН-3: python -m campus_rag.index --source kn-3-demo.")


def run_turn(req: ChatRequest, role: str, tracer: Tracer, student: str) -> dict:
    result = agent_chat.run(req.message, _key(req.session_id, role, student), Session(student, role),
                            _memory(), tracer, req.demo)
    return {"session_id": req.session_id, **result}


def _remember(req: ChatRequest, role: str, student: str, result: dict) -> None:
    if req.demo is None:
        turns = _turns.setdefault(_key(req.session_id, role, student), [])
        turns.append({"message": req.message, **result})
        del turns[:-20]


def _model() -> dict:
    try:
        from . import llm
        r = llm.route()
        return {"provider": r.provider, "model": r.model}
    except Exception:                      # маршрут не налаштовано: чат усе одно показує слід
        return {"provider": None, "model": None}


@router.get("/ui/v11", tags=["Технічний чат"], summary="Вебчат теми 6 (v11); вебчат теми 7 — /ui",
            include_in_schema=True)
def ui():
    if not UI_PAGE.exists():
        return HTMLResponse("<p>Сторінки технічного чату ще немає: campus_rag/ui/index.html</p>", status_code=404)
    # no-cache: після оновлення застосунку браузер перевіряє сторінку, а не показує стару копію з кешу
    return FileResponse(UI_PAGE, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/chat/config", tags=["Технічний чат"])
def chat_config() -> dict:
    return {
        "version": "v11",
        "key_configured": has_key(),
        "index_configured": source_chat.enabled(),
        "roles": ["staff", "student"],
        "students": ["S-1077", "S-2040"],
        "source_scope": source_chat.SCOPES["kn-3-demo"],
        "pipeline": agent_chat.PIPELINE,
        **_model(),
    }


def _student(x_demo_student: str) -> str:
    import re
    if not re.fullmatch(r"S-\d{4}", x_demo_student):
        raise HTTPException(status_code=422, detail="X-Demo-Student має формат S-1234")
    return x_demo_student


@router.post("/chat/sync", tags=["Технічний чат"], summary="Повідомлення → відповідь і повний слід одним JSON")
def chat_sync(req: ChatRequest, x_demo_role: str = Header(default="student"),
              x_demo_student: str = Header(default="S-1077")) -> dict:
    role, student = _role(x_demo_role), _student(x_demo_student)
    _require_index_access(role)
    with _lock:
        result = run_turn(req, role, Tracer(), student)
        _remember(req, role, student, result)
    return result


@router.post("/chat", tags=["Технічний чат"], summary="Повідомлення → потік подій SSE: етапи, потім відповідь")
def chat_stream(req: ChatRequest, x_demo_role: str = Header(default="student"),
                x_demo_student: str = Header(default="S-1077")):
    role, student = _role(x_demo_role), _student(x_demo_student)
    _require_index_access(role)
    events: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            with _lock:
                result = run_turn(req, role, Tracer(on_event=lambda e: events.put(("trace", e.to_dict()))), student)
                _remember(req, role, student, result)
            events.put(("answer", {k: v for k, v in result.items() if k != "trace"}))
        except Exception as err:                         # запасний випадок: run_turn сам ловить збої етапів
            events.put(("error", {"detail": f"{type(err).__name__}"}))
        finally:
            events.put(None)

    threading.Thread(target=work, daemon=True).start()

    def stream():
        while (item := events.get()) is not None:
            name, data = item
            yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream; charset=utf-8",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/chat/{session_id}", tags=["Технічний чат"])
def chat_history(session_id: str, x_demo_role: str = Header(default="student"),
                 x_demo_student: str = Header(default="S-1077")) -> dict:
    key = _key(session_id, _role(x_demo_role), _student(x_demo_student))
    with _lock:
        memory = _memory()
        return {"session_id": session_id, "messages": memory.all(key), "summary": memory.summary(key),
                "turns": list(_turns.get(key, []))}
