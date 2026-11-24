"""Тема 5: інструменти, обмін із моделлю, MCP і контрольована зміна стану — ендпоінти сервісу «Кампус».

Ендпоінти підключає `api.py`, тож вони працюють у тому самому сервісі, що й `/ask` теми 4:
    python -m uvicorn campus_rag.api:app --port 8501
Запити лекційної практики — requests/p5-1-tools.http, p5-2-mcp.http, p5-3-actions.http (VS Code, REST Client)
і колекція Postman; той самий перелік — на сторінці http://127.0.0.1:8501/docs. Ті самі етапи з графічним
слідом показує технічний чат /ui, версія v10 (chat_tools.py); він бере стан і функції звідси.

Обмін із моделлю — `/tools/chat` і `/tools/chat/replay`: адресу `/chat` займає технічний чат теми 4.

Хто питає, задають заголовки X-Demo-Student (типово S-1077) і X-Demo-Role (student або staff). Це навчальна
автентифікація, як X-Demo-Role в /ask: у справжньому застосунку особу визначає система входу. Модель цих даних
не бачить і передати не може.

Два рівні відповідей (лекція, розділи 1.6 і 3.4):
- `/tools/{name}/call`, `/tools/chat`, `/actions/*` повертають результат інструмента (ToolResult) з кодом 200:
  відмова інструмента — теж результат, який отримує модель;
- `/requests` — API системи звернень за адаптером (інтеграційна межа): коди HTTP 200, 201, 403, 404, 409, 503, 504.
Сховище звернень — SQLite у пам'яті процесу; `POST /demo/reset` повертає початковий стан
(R-004207 студента S-1077 і R-004211 студента S-2040). Пошук правил — на фіксовану дату еталону теми 4.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import threading
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .config import EVAL_TODAY
from .external_mcp import make_router
from .llm import MissingAPIKeyError

router = APIRouter()
router.include_router(make_router())

STUDENT = "S-1077"
TOOLS_READ = ["search_rules", "get_request_status"]
TOOLS_ALL = TOOLS_READ + ["create_request"]
T1, T2, T3, T0 = "Тема 5 · П1. Інструменти", "Тема 5 · П2. MCP", "Тема 5 · П3. Звернення й підтвердження", \
    "Тема 5 · Збої й стан"

_t5: dict = {}                         # стан теми 5: сховище, мережа, адаптер, очікувані дії, пошук правил


def _app() -> dict:
    from .api import _state            # той самий стан, що й у /ask: індекс, моделі
    return _state


def reset() -> None:
    """Початковий стан: нове сховище з двома зверненнями, справна мережа, жодної очікуваної дії."""
    from .actions import PendingActions, utc_now
    from .requests_store import Network, RequestsAdapter, RequestsStore
    from .rules import RulesSearch

    if "store" in _t5:
        _t5["store"].close()
    store, network = RequestsStore(), Network()
    _t5.update(store=store, network=network, shift=timedelta(0),
               adapter=RequestsAdapter(store, network, base_delay=0.2))
    _t5["pending"] = PendingActions(clock=lambda: utc_now() + _t5["shift"])
    s = _app()
    _t5["rules"] = RulesSearch(s["index"], s.get("reranker"), EVAL_TODAY)


def state() -> dict:
    if not _t5:
        reset()
    return _t5


def toolbox():
    from .tools import Toolbox
    st = state()
    return Toolbox(st["rules"], st["adapter"], st["pending"])


def session(x_demo_student: str = Header(STUDENT, description="Ідентифікатор студента в сесії, S-1234"),
            x_demo_role: str = Header("student", description="student або staff")):
    from .tools import Session
    if x_demo_role not in ("student", "staff"):
        raise HTTPException(status_code=403, detail="Невідома роль")
    if not re.fullmatch(r"S-\d{4}", x_demo_student):
        raise HTTPException(status_code=422, detail="X-Demo-Student має формат S-1234")
    return Session(x_demo_student, x_demo_role)


def _model() -> dict:
    from . import llm
    r = llm.route()
    return {"провайдер": r.provider, "модель": r.model}


class _ToolModel:
    """Модель з описами інструментів: рахує виклики одного запиту й переводить збій у зрозумілу помилку 502."""

    def __init__(self):
        self.calls = 0

    def __call__(self, messages, tools, tool_choice):
        self.calls += 1
        fn = _app().get("tool_chat")                 # тести підставляють заглушку
        try:
            if fn is None:
                from .llm import chat_tools as fn
            return fn(messages, tools, tool_choice)
        except MissingAPIKeyError:                   # ключа немає: 503 з поясненням (обробник у api.py)
            raise
        except Exception as err:                     # 401, 429, мережа, модель без tools
            from .llm import _redact
            raise HTTPException(status_code=502, detail=_redact(
                f"Модель недоступна: {type(err).__name__}: {str(err)[:300]}")) from err


def _result(r) -> dict:
    return r.model_dump(exclude_none=True) if hasattr(r, "model_dump") else r


def _pending_screens(results) -> list[dict]:
    out = []
    for _, r in results:
        if getattr(r, "outcome", None) == "pending":
            out.append(action_view(state()["pending"].items[r.data["action_id"]]))
    return out


def exchange_view(ex, log: list[dict], tools_sent: list[dict], calls: int) -> dict:
    """П'ять кроків обміну (лекція, 2.2) у тому порядку, у якому вони відбулися."""
    return {
        "питання": ex.question,
        "1. описи інструментів для моделі": [t["name"] for t in tools_sent],
        "2. пропозиції моделі (function_call)": [{"call_id": c.id, "name": c.name, "arguments": c.arguments}
                                                  for c in ex.proposals],
        "зупинено після пропозиції": ex.stopped_after_proposal,
        "3. журнал виконання застосунку": log,
        "4. результати для моделі (function_call_output)": [{"call_id": cid, **_result(r)} for cid, r in ex.results],
        "5. відповідь моделі": ex.answer,
        "очікувані дії": _pending_screens(ex.results),
        "викликів моделі": calls,
        **({} if calls == 0 else _model()),
    }


# --- П1. Інструменти -----------------------------------------------------------------------

@router.get("/tools", tags=[T1], summary="Описи інструментів, які отримує модель (function tool, Responses API)")
def tools_list(strict: bool = True) -> dict:
    from .tools import tool_descriptions
    return {
        "формат": "function tool, Responses API; parameters — JSON Schema з класу Pydantic",
        "інструменти": tool_descriptions(strict=strict),
        "що встановлює застосунок": {
            "search_rules": "роль — із сесії (X-Demo-Role)",
            "get_request_status": "студент — із сесії (X-Demo-Student)",
            "create_request": "студент — із сесії; звернення створюється лише після підтвердження (/actions)",
        },
    }


class ToolCallBody(BaseModel):
    arguments: dict[str, Any] | str = Field(
        description="Аргументи так, як їх повертає модель: об'єкт або рядок JSON (рядок дозволяє показати "
                    "неправильний JSON)",
        examples=[{"query": "строк подання роботи", "top_k": 3}])


@router.post("/tools/{name}/call", tags=[T1],
             summary="Виконати пропозицію виклику так, як її виконує застосунок: форма → значення → право")
def tools_call(body: ToolCallBody, name: str = Path(examples=["search_rules"]), s=Depends(session)) -> dict:
    from .tools import ToolResult
    box = toolbox()
    raw = body.arguments if isinstance(body.arguments, str) else json.dumps(body.arguments, ensure_ascii=False)
    handler = box.registry().get(name)
    result = handler(raw, s) if handler else ToolResult.failed("unknown_tool", f"Інструмента {name} немає в реєстрі")
    return {"інструмент": name, "сесія": {"student_id": s.student_id, "role": s.role},
            "аргументи від моделі": raw, "результат для моделі": _result(result),
            "журнал виконання": box.log, "очікувані дії": _pending_screens([("", result)])}


class ChatBody(BaseModel):
    question: str = Field(examples=["Коли подати остаточний примірник роботи на кафедру?"])
    tools: list[Literal["search_rules", "get_request_status", "create_request"]] = Field(
        default_factory=lambda: list(TOOLS_READ), description="Які інструменти показати моделі в цьому виклику")
    tool_choice: Literal["auto", "required", "none"] = "auto"
    stop_after_proposal: bool = Field(False, description="true — зупинитися після кроку 2: нічого не виконувати")


@router.post("/tools/chat", tags=[T1], summary="Один обмін з моделлю: пропозиція → перевірка й виконання → відповідь "
                                          "(1–2 виклики моделі)")
def chat(body: ChatBody, s=Depends(session)) -> dict:
    from .tool_calling import answer_with_tools
    from .tools import tool_descriptions
    box, model = toolbox(), _ToolModel()
    tools = tool_descriptions(list(body.tools))
    ex = answer_with_tools(body.question, s, box.registry(), tools, model, tool_choice=body.tool_choice,
                           stop_after_proposal=body.stop_after_proposal)
    return exchange_view(ex, box.log, tools, model.calls)


class Proposal(BaseModel):
    name: str
    arguments: dict[str, Any] | str
    call_id: str = "call_demo_1"


class ReplayBody(BaseModel):
    question: str = Field(examples=["Видали моє звернення R-004207"])
    proposals: list[Proposal] = Field(examples=[[{"name": "delete_request", "arguments": {"request_id": "R-004207"}}]])
    call_model: bool = Field(False, description="true — після результатів попросити модель відповісти (1 виклик)")


@router.post("/tools/chat/replay", tags=[T1],
             summary="Той самий обмін із заданою пропозицією замість моделі: відтворювані відмови без ключа")
def chat_replay(body: ReplayBody, s=Depends(session)) -> dict:
    from .llm import ToolCall, ToolTurn
    from .tool_calling import answer_with_tools
    from .tools import tool_descriptions
    box = toolbox()
    calls = [ToolCall(p.call_id, p.name, p.arguments if isinstance(p.arguments, str)
                      else json.dumps(p.arguments, ensure_ascii=False)) for p in body.proposals]
    model = _ToolModel() if body.call_model else None
    tools = tool_descriptions(TOOLS_ALL)
    ex = answer_with_tools(body.question, s, box.registry(), tools, model, first_turn=ToolTurn("", calls))
    return exchange_view(ex, box.log, tools, model.calls if model else 0)


# --- П2. MCP -------------------------------------------------------------------------------

_mcp_lock = threading.Lock()          # один сервер MCP за раз: кожен завантажує моделі пошуку в пам'ять


def _run(fn, *args):
    """Асинхронний клієнт MCP з обробника: окремий цикл подій; на Windows — Proactor (потрібен підпроцесам).
    Запити /mcp/* виконуються по черзі: два одночасні сервери з моделями пошуку не вмістяться в 8 ГБ."""
    factory = getattr(asyncio, "ProactorEventLoop", None) if sys.platform == "win32" else None
    with _mcp_lock:
        from .mcp_session import close_connections
        close_connections()  # діагностика не тримає ще одну копію моделей поруч із чат-з'єднанням
        return asyncio.run(fn(*args), loop_factory=factory)


def _params(role: str, command: str | None = None):
    from .mcp_client import server_params
    s = _app()
    return server_params(role=role, stub=bool(s.get("mcp_stub")), rerank=s.get("reranker") is not None,
                         command=command)


def _mcp_unavailable(err: Exception):
    raise HTTPException(status_code=503, detail=f"Сервер MCP недоступний: {type(err).__name__}: {str(err)[:200]}. "
                        "Host не показує моделі інструментів цього сервера.") from err


@router.get("/mcp/server", tags=[T2], summary="Host запускає сервер MCP (stdio) і читає, що той надає: "
                                               "tools, шаблони resources, prompts")
def mcp_server(role: str = Query("student", pattern="^(student|staff)$", description="Роль, з якою host запускає сервер"), missing_server: bool = Query(False, description="true — запустити неіснуючу "
                                                                                 "команду (запланований збій)")):
    from .mcp_client import describe
    params = _params(role, "campus-server-does-not-exist" if missing_server else None)
    try:
        info = _run(describe, params)
    except Exception as err:                          # OSError або група винятків anyio
        _mcp_unavailable(err)
    return {"команда запуску": f"{params.command} {' '.join(params.args)}", "CAMPUS_ROLE": role, **info}


class McpCallBody(BaseModel):
    arguments: dict[str, Any] = Field(examples=[{"query": "Коли подати остаточний примірник роботи на кафедру?", "top_k": 3}])
    role: Literal["student", "staff"] = "student"


@router.post("/mcp/tools/{name}/call", tags=[T2], summary="Виклик tool на сервері MCP (tools/call)")
def mcp_call(body: McpCallBody, name: str = Path(examples=["search_rules"])) -> dict:
    from mcp import MCPError

    from .mcp_client import call, result_text
    try:
        r = _run(call, _params(body.role), name, body.arguments)
    except MCPError as e:
        return {"tool": name, "помилка протоколу": str(e)}
    except Exception as err:
        _mcp_unavailable(err)
    found = (r.structured_content or {}).get("result") if not r.is_error else None
    return {"tool": name, "CAMPUS_ROLE": body.role, "is_error": r.is_error,
            "chunk_id": [f["chunk_id"] for f in found] if found else [], "вміст": result_text(r)[:2000]}


class CompareBody(BaseModel):
    query: str = Field("Коли подати остаточний примірник роботи на кафедру?", examples=["Що кафедра перевіряє в остаточному PDF?"])
    role: Literal["student", "staff"] = "student"
    top_k: int = Field(3, ge=1, le=5)


@router.post("/mcp/compare", tags=[T2], summary="Той самий пошук двома входами: прямий виклик функції і MCP")
def mcp_compare(body: CompareBody) -> dict:
    from .mcp_client import call
    direct = [f.chunk_id for f in state()["rules"].search(body.query, top_k=body.top_k, role=body.role)]
    try:
        r = _run(call, _params(body.role), "search_rules", {"query": body.query, "top_k": body.top_k})
    except Exception as err:
        _mcp_unavailable(err)
    via = [f["chunk_id"] for f in (r.structured_content or {}).get("result", [])]
    return {"запит": body.query, "CAMPUS_ROLE": body.role, "прямий виклик": direct, "через MCP": via,
            "збігаються": direct == via}


@router.get("/mcp/resources/{doc_id}", tags=[T2], summary="Resource сервера: campus://docs/{doc_id}")
def mcp_resource(doc_id: str = Path(examples=["repeat-defense"]), role: str = Query("student", pattern="^(student|staff)$", description="Роль, з якою host запускає сервер")) -> dict:
    from .mcp_client import read_or_error
    uri = f"campus://docs/{doc_id}"
    try:
        r = _run(read_or_error, _params(role), uri)          # відмова сервера — дані, а не 503
    except Exception as err:                                  # сервер не запустився або обірвав з'єднання
        _mcp_unavailable(err)
    if "error" in r:
        return {"uri": uri, "CAMPUS_ROLE": role, "помилка": r["error"]}
    return {"uri": uri, "CAMPUS_ROLE": role, "текст": r["text"]}


class PromptBody(BaseModel):
    topic: str = Field("повторне завантаження на перевірку", examples=["зміна теми кваліфікаційної роботи"])


@router.post("/mcp/prompts/ask_about_rule", tags=[T2], summary="Prompt сервера: шаблон, який обирає користувач "
                                                                 "(prompts/get)")
def mcp_prompt(body: PromptBody) -> dict:
    from .mcp_client import prompt
    try:
        return {"prompt": "ask_about_rule", "аргументи": {"topic": body.topic},
                "повідомлення": _run(prompt, _params("student"), "ask_about_rule", {"topic": body.topic})}
    except Exception as err:
        _mcp_unavailable(err)


class McpChatBody(BaseModel):
    question: str = Field(examples=["Коли подати остаточний примірник роботи на кафедру?"])
    role: Literal["student", "staff"] = "student"


@router.post("/mcp/chat", tags=[T2], summary="Host: перелік із сервера MCP → модель → виклик виконує сервер → "
                                              "відповідь (2 виклики моделі)")
def mcp_chat(body: McpChatBody) -> dict:
    from .mcp_client import ALLOWED_TOOLS, answer_via_mcp
    model = _ToolModel()
    try:
        ex = _run(answer_via_mcp, body.question, _params(body.role), model)
    except HTTPException:
        raise
    except Exception as err:
        if isinstance(err, ExceptionGroup) and any(isinstance(e, HTTPException) for e in err.exceptions):
            raise next(e for e in err.exceptions if isinstance(e, HTTPException)) from err
        _mcp_unavailable(err)
    return {"питання": ex.question, "CAMPUS_ROLE": body.role, "host показує моделі": sorted(ALLOWED_TOOLS),
            "пропозиції моделі": [{"call_id": c.id, "name": c.name, "arguments": c.arguments} for c in ex.proposals],
            "результати від сервера": [{"call_id": cid, **r} for cid, r in ex.results],
            "відповідь моделі": ex.answer, "викликів моделі": model.calls, **_model()}


# --- П3. Звернення й підтвердження ---------------------------------------------------------

def _requests_of(student_id: str) -> list[dict]:
    return state()["store"].rows(student_id)


HTTP_CODES = {"not_found": 404, "invalid_arguments": 422, "invalid_value": 422, "unavailable": 503,
              "timeout": 504, "idempotency_key_conflict": 409, "forbidden": 403}


def _http(result, ok_code: int = 200, extra: dict | None = None) -> JSONResponse:
    code = ok_code if result.outcome == "ok" else HTTP_CODES.get(result.error or "", 400)
    from .api import UTF8JSONResponse
    return UTF8JSONResponse(status_code=code, content={**_result(result), **(extra or {})})


@router.get("/requests", tags=[T3], summary="Мої звернення — прямо зі сховища (без адаптера й без збоїв)")
def requests_mine(s=Depends(session)) -> dict:
    rows = _requests_of(s.student_id)
    return {"student_id": s.student_id, "кількість": len(rows), "звернення": rows}


@router.get("/requests/{request_id}", tags=[T3],
            summary="Статус звернення через адаптер: обмежене очікування, повтори читання, перевірка права")
def requests_one(request_id: str = Path(examples=["R-004207"]), s=Depends(session)):
    box = toolbox()
    st = state()
    st["adapter"].delays.clear()
    r = box.get_request_status(json.dumps({"request_id": request_id}), s)
    return _http(r, extra={"паузи між повторами, с": list(st["adapter"].delays)})


class CreateBody(BaseModel):
    topic: Literal["topic_change", "recheck", "certificate"] = "recheck"
    text: str = Field("Прошу відкрити повторне завантаження роботи в Moodle: я завантажив не той файл", min_length=10, max_length=1000)


@router.post("/requests", tags=[T3], status_code=201,
             summary="Створення звернення через адаптер — один запит, без автоматичного повтору. "
                     "Заголовок Idempotency-Key необов'язковий")
def requests_create(body: CreateBody, s=Depends(session),
                    idempotency_key: str | None = Header(None, description="Ключ ідемпотентності; той самий — "
                                                                             "для повтору того самого наміру")):
    from .actions import check_can_create
    if (denied := check_can_create(s)) is not None:
        return _http(denied)
    r = state()["adapter"].create(s.student_id, body.topic, body.text, idempotency_key)
    code = 200 if r.outcome == "ok" and r.data.get("replayed") else 201
    return _http(r, ok_code=code, extra={"мої звернення": [x["request_id"] for x in _requests_of(s.student_id)]})


def action_view(a) -> dict:
    from .actions import TOPICS_UA
    return {"action_id": a.action_id, "стан": a.state, "екран": {
        "питання": "Створити звернення?", "тема": f"{a.args['topic']} ({TOPICS_UA[a.args['topic']]})",
        "текст": a.args["text"], "кнопки": ["Підтвердити", "Скасувати"]},
        "fingerprint": a.fingerprint, "діє до": a.expires_at.isoformat(timespec="seconds"),
        "ключ ідемпотентності": a.idempotency_key[:8] + "…"}


def _action(action_id: str, s):
    a = state()["pending"].get(action_id, s.student_id)
    if a is None:
        raise HTTPException(status_code=404, detail="Очікувану дію не знайдено")
    return a


@router.get("/actions/{action_id}", tags=[T3], summary="Екран підтвердження: точні аргументи й відбиток дії")
def action_get(action_id: str = Path(examples=["A-001"]), s=Depends(session)) -> dict:
    return action_view(_action(action_id, s))


class ConfirmBody(BaseModel):
    fingerprint: str = Field(description="Відбиток з екрана, який бачив користувач (GET /actions/{id})")


@router.post("/actions/{action_id}/confirm", tags=[T3],
             summary="Користувач натиснув «Підтвердити»: виконується лише дія з цим відбитком")
def action_confirm(body: ConfirmBody, action_id: str = Path(examples=["A-001"]), s=Depends(session)) -> dict:
    from .actions import execute_confirmed
    st = state()
    before = len(st["network"].log)
    r = execute_confirmed(action_id, body.fingerprint, s, st["pending"], st["adapter"])
    return {"результат для моделі": _result(r), "мережа": st["network"].log[before:],
            "мої звернення": [x["request_id"] for x in _requests_of(s.student_id)]}


@router.post("/actions/{action_id}/reject", tags=[T3], summary="Користувач натиснув «Скасувати»")
def action_reject(action_id: str = Path(examples=["A-001"]), s=Depends(session)) -> dict:
    from .actions import reject
    r = reject(action_id, s, state()["pending"])
    return {"результат для моделі": _result(r), "мої звернення": [x["request_id"] for x in _requests_of(s.student_id)]}


# --- Збої й стан ---------------------------------------------------------------------------

class NetworkBody(BaseModel):
    mode: Literal["down", "lose_response"] = Field(
        description="down — запит не доходить до сховища; lose_response — сховище виконує запит, відповідь губиться")
    times: int = Field(1, ge=1, le=10, description="Скільки наступних запитів до сховища закінчаться цим збоєм")


@router.post("/demo/network", tags=[T0], summary="Запланувати збій каналу до сховища звернень")
def network_fail(body: NetworkBody) -> dict:
    state()["network"].fail(body.mode, body.times)
    return network_get()


@router.get("/demo/network", tags=[T0], summary="Стан каналу і журнал запитів до сховища")
def network_get() -> dict:
    n = state()["network"]
    return {"збій": n.mode if n.times else "немає", "залишилось запитів зі збоєм": n.times, "журнал": n.log}


class ClockBody(BaseModel):
    minutes: int = Field(11, ge=1, le=120, description="На скільки хвилин «перевести годинник» застосунку")


@router.post("/demo/clock", tags=[T0], summary="Перевести годинник очікуваних дій (строк підтвердження — 10 хв)")
def clock(body: ClockBody) -> dict:
    st = state()
    st["shift"] += timedelta(minutes=body.minutes)
    return {"зсув годинника, хв": int(st["shift"].total_seconds() // 60)}


@router.post("/demo/reset", tags=[T0], summary="Початковий стан: сховище з двома зверненнями, без збоїв і дій")
def demo_reset() -> dict:
    reset()
    return {"звернення": state()["store"].all_rows()}
