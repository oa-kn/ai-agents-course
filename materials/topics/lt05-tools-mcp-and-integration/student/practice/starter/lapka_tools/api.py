"""Сервіс «Лапка» на FastAPI: інструменти, один обмін із моделлю, календар, підтвердження запису й MCP — через HTTP.

Запуск (з теки проєкту):
    python -m uvicorn lapka_tools.api:app --port 8502
Сторінка Swagger — http://127.0.0.1:8502/docs. Запити — requests/*.http (VS Code, REST Client) і колекція
Postman requests/lapka.postman_collection.json; задачі VS Code — .vscode/tasks.json. Порт 8502 — правило
курсу: 8000 + тема × 100 + номер застосунку (лекційний «Кампус» — 8501, практична «Лапка» — 8502).

Цей файл готовий, його не змінюють: ендпоінти лише викликають ваші функції з tools.py, calling.py,
clinic_client.py, booking.py, mcp_server.py і mcp_host.py. Якщо функцію ще не реалізовано, ендпоінт
повертає 501 з назвою функції й номером результату — так видно, що саме лишилося зробити.

Хто питає, задає заголовок X-Demo-Owner: O-301 (Олена, типово) або O-302 (Андрій). Це навчальна заміна входу
в застосунок: у справжньому продукті власника визначає система входу. Модель цього заголовка не бачить.

Відмова інструмента — теж результат, який отримує модель, тому /tools/{name}/call, /chat*, /actions/*
відповідають 200 з полем «результат для моделі». Календар клініки — навчальна імітація в пам'яті процесу
(clinic_api.py): POST /demo/reset повертає початковий стан, POST /demo/fault планує збій.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import threading
from datetime import date, timedelta
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .booking import PendingActions, cancel, confirm, utc_now
from .calling import answer
from .catalog import Catalog
from .clinic_api import OWNERS, ClinicBackend
from .clinic_client import ClinicClient, make_http
from .llm import ScriptedLLM, ToolCall, ToolTurn
from .results import Session, ToolResult, login
from .tools import Toolbox, tool_descriptions

PORT = 8502
T0, T1, T2, T3, T4 = ("0. Стан, збої й інциденти", "1. Контракти й три рівні перевірки",
                      "2. Один обмін і адаптер календаря", "3. Запис лише після підтвердження", "4. MCP")


class UTF8JSONResponse(JSONResponse):
    """JSON з явним charset: без нього Windows PowerShell 5.1 читає відповідь як Latin-1 і псує кирилицю."""
    media_type = "application/json; charset=utf-8"


app = FastAPI(title="Помічник ветклініки «Лапка»", default_response_class=UTF8JSONResponse,
              description="Практична робота теми 5: інструменти, один обмін із моделлю, адаптер календаря, запис "
                          "із підтвердженням і сервер MCP. Запити — requests/*.http і колекція Postman. "
                          "Хто питає — заголовок X-Demo-Owner (O-301 або O-302).")


@app.exception_handler(NotImplementedError)
def not_implemented(_request: Request, exc: NotImplementedError) -> JSONResponse:
    """Незавершена частина рішення: 501 і назва функції, а не 500 зі стеком."""
    return UTF8JSONResponse(status_code=501, content={"detail": f"Не реалізовано: {exc}"})


# --- стан сервісу ----------------------------------------------------------------------------

_state: dict = {}          # backend (календар), clinic (адаптер), toolbox, shift (зсув годинника), llm


def reset() -> None:
    """Початковий стан: календар із двома записами (AP-1041 Олени, AP-1042 Андрія), без збоїв і очікуваних дій."""
    backend = ClinicBackend()
    clinic = ClinicClient(make_http(backend.transport()))       # справжні паузи між повторами читання
    _state.update(backend=backend, clinic=clinic, shift=timedelta(0))
    pending = PendingActions(clock=lambda: utc_now() + _state["shift"])
    _state["toolbox"] = Toolbox(Catalog(), clinic, pending)


def state() -> dict:
    if "toolbox" not in _state:
        reset()
    return _state


def session(x_demo_owner: str = Header("O-301", description="Власник у сесії: O-301 (Олена) або O-302 (Андрій)")) -> Session:
    if x_demo_owner not in OWNERS:
        raise HTTPException(status_code=403, detail="Невідомий власник: X-Demo-Owner — O-301 або O-302")
    return login(x_demo_owner)


class _Model:
    """Модель для одного запиту: рахує виклики й переводить збій провайдера в зрозумілу помилку 502."""

    def __init__(self, llm=None):
        self.llm = llm
        self.calls = 0
        self.provider = getattr(llm, "provider", None)
        self.model = getattr(llm, "model", None)

    def __call__(self, messages, tools, tool_choice):
        self.calls += 1
        try:
            if self.llm is None:
                from .llm import make_llm
                self.llm = _state.get("llm") or make_llm()            # тести підставляють заглушку в _state["llm"]
                self.provider, self.model = self.llm.provider, self.llm.model
            return self.llm(messages, tools, tool_choice)
        except NotImplementedError:
            raise
        except Exception as err:                                      # немає ключа, 401, 429, мережа
            text = re.sub(r"(sk|key)-[A-Za-z0-9_\-*.]{6,}", r"\1-…", str(err)[:300])
            raise HTTPException(status_code=502, detail=f"Модель недоступна: {type(err).__name__}: {text}") from err


def _result(r: ToolResult) -> dict:
    return r.model_dump(exclude_none=True)


def action_view(action, s: Session) -> dict:
    """Екран підтвердження: точні аргументи очікуваної дії й відбиток, який має повернути «Підтвердити»."""
    return {"action_id": action.action_id, "стан": action.state,
            "екран": action.screen(s.pets.get(action.args.get("pet_id"), action.args.get("pet_id"))).split("\n"),
            "fingerprint": action.fingerprint, "діє до": action.expires_at.isoformat(timespec="seconds"),
            "ключ ідемпотентності": action.idempotency_key[:8] + "…"}


def _screens(results, s: Session) -> list[dict]:
    pending = state()["toolbox"].pending
    return [action_view(pending.items[r.data["action_id"]], s) for _, r in results
            if r.outcome == "pending" and r.data and r.data.get("action_id") in pending.items]


def exchange_view(ex, s: Session, model: _Model, executed: list[str], last_input: list[dict] | None) -> dict:
    """П'ять кроків обміну в тому порядку, у якому вони відбулися, і що отримала модель на останньому кроці."""
    view = {
        "питання": ex.question,
        "1. описи інструментів для моделі": [t["name"] for t in tool_descriptions()],
        "2. пропозиції моделі (function_call)": [{"call_id": c.id, "name": c.name, "arguments": c.arguments}
                                                  for c in ex.proposals],
        "3. виконано застосунком": executed,
        "4. результати для моделі (function_call_output)": [{"call_id": cid, **_result(r)} for cid, r in ex.results],
        "5. відповідь моделі": ex.answer,
        "очікувані дії": _screens(ex.results, s),
        "викликів моделі": model.calls,
    }
    if last_input is not None:
        view["вхід останнього запиту до моделі (input)"] = last_input
    if model.provider not in (None, "scripted"):
        view.update({"провайдер": model.provider, "модель": model.model})
    return view


# --- 0. Стан, збої й інциденти ----------------------------------------------------------------

@app.post("/demo/reset", tags=[T0], summary="Початковий стан: два записи в календарі, без збоїв і очікуваних дій")
def demo_reset() -> dict:
    reset()
    return demo_clinic()


@app.get("/demo/clinic", tags=[T0], summary="Що зараз у календарі: записи, заплановані збої, журнал запитів")
def demo_clinic() -> dict:
    b = state()["backend"]
    return {"записи": [{k: a[k] for k in ("appointment_id", "owner_id", "pet_id", "service_id", "starts_at", "status")}
                       for a in b.appointments.values()],
            "активних записів": {o: b.count(o) for o in OWNERS},
            "заплановані збої": [vars(f) for f in b.faults], "журнал календаря": b.journal}


class FaultBody(BaseModel):
    kind: Literal["connect", "unavailable", "lost_response"] = Field(
        description="connect — запит не дійшов; unavailable — відповідь 503; lost_response — календар виконав "
                    "запит, але відповідь загубилася")
    method: Literal["GET", "POST"] = "GET"
    path_prefix: str = Field("/v1/slots", examples=["/v1/slots", "/v1/appointments"],
                             description="Початок шляху запитів до календаря, яких стосується збій")
    times: int = Field(1, ge=1, le=10, description="Скільки наступних таких запитів закінчаться збоєм")
    retry_after: int | None = Field(None, ge=1, le=600, description="Для unavailable: заголовок Retry-After, секунд")


@app.post("/demo/fault", tags=[T0], summary="Запланувати збій календаря для наступних запитів")
def demo_fault(body: FaultBody) -> dict:
    state()["backend"].fail_next(body.kind, body.method, body.path_prefix, body.times, body.retry_after)
    return demo_clinic()


class ClockBody(BaseModel):
    minutes: int = Field(11, ge=1, le=120, description="На скільки хвилин «перевести годинник» застосунку")


@app.post("/demo/clock", tags=[T0], summary="Перевести годинник очікуваних дій (строк підтвердження — 10 хв)")
def demo_clock(body: ClockBody) -> dict:
    st = state()
    st["shift"] += timedelta(minutes=body.minutes)
    return {"зсув годинника, хв": int(st["shift"].total_seconds() // 60)}


@app.get("/incidents", tags=[T0], summary="Вісім інцидентів версії 0 проти вашого рішення (те саме, що check.py)")
def incidents_table() -> dict:
    from . import incidents
    rows = incidents.run_all()
    return {"виправлено": f"{sum(r.ok for r in rows)} з {len(rows)}", "інциденти": incidents.as_dicts(rows)}


# --- 1. Контракти й три рівні перевірки -------------------------------------------------------

@app.get("/tools", tags=[T1], summary="Описи інструментів, які отримує модель (function tool, Responses API)")
def tools_list() -> dict:
    return {"формат": "function tool Responses API: type, name, description, parameters (JSON Schema з класу "
                      "Pydantic), strict",
            "інструменти": tool_descriptions(),
            "що встановлює застосунок": "власника й список його тварин — із сесії (X-Demo-Owner), не з аргументів"}


class ToolCallBody(BaseModel):
    arguments: dict[str, Any] | str = Field(
        description="Аргументи так, як їх пропонує модель: об'єкт або рядок JSON (рядок дозволяє показати "
                    "неправильний JSON)", examples=[{"query": "щеплення для кота", "max_results": 2}])


@app.post("/tools/{name}/call", tags=[T1],
          summary="Виконати пропозицію так, як її виконує застосунок: реєстр → форма → значення → право")
def tools_call(body: ToolCallBody, name: str = Path(examples=["search_services"]), s: Session = Depends(session)) -> dict:
    box = state()["toolbox"]
    before = len(box.executed)
    raw = body.arguments if isinstance(body.arguments, str) else json.dumps(body.arguments, ensure_ascii=False)
    handler = box.registry().get(name)                          # лише реєстр: жодного пошуку функції за назвою
    result = handler(raw, s) if handler else ToolResult.failed("unknown_tool", f"Інструмента {name} немає")
    return {"інструмент": name, "власник": s.owner_id, "аргументи від моделі": raw,
            "результат для моделі": _result(result), "виконано застосунком": box.executed[before:],
            "очікувані дії": _screens([("", result)], s)}


# --- 2. Один обмін і адаптер календаря -------------------------------------------------------

class ProposalBody(BaseModel):
    name: str = Field(examples=["search_services"])
    arguments: dict[str, Any] | str = Field(examples=[{"query": "щеплення для кота", "max_results": 1}])
    call_id: str = Field("call_demo_1", description="Ідентифікатор пропозиції (call_id)")


class ReplayBody(BaseModel):
    question: str = Field(examples=["Скільки коштує щеплення для кота?"])
    proposals: list[ProposalBody] = Field(description="Що «запропонувала модель» на кроці 2")
    final: str = Field("(відповідь моделі на кроці 5)", description="Що «відповість модель» на кроці 5")


@app.post("/chat/replay", tags=[T2],
          summary="Той самий обмін із заданими пропозиціями замість моделі: відтворювано, без ключа")
def chat_replay(body: ReplayBody, s: Session = Depends(session)) -> dict:
    calls = [ToolCall(p.call_id, p.name, p.arguments if isinstance(p.arguments, str)
                      else json.dumps(p.arguments, ensure_ascii=False)) for p in body.proposals]
    scripted = ScriptedLLM([ToolTurn(tool_calls=calls), ToolTurn(text=body.final)])
    model, box = _Model(scripted), state()["toolbox"]
    before = len(box.executed)
    ex = answer(body.question, s, box, model)
    last = scripted.requests[-1]["messages"] if len(scripted.requests) > 1 else None
    return exchange_view(ex, s, model, box.executed[before:], last)


class ChatBody(BaseModel):
    question: str = Field(examples=["Скільки коштує щеплення для кота?"])


@app.post("/chat", tags=[T2], summary="Один обмін зі справжньою моделлю (1–2 виклики моделі)")
def chat(body: ChatBody, s: Session = Depends(session)) -> dict:
    model, box = _Model(), state()["toolbox"]
    before = len(box.executed)
    ex = answer(body.question, s, box, model)
    return exchange_view(ex, s, model, box.executed[before:], None)


@app.get("/clinic/slots", tags=[T2], summary="Адаптер календаря напряму: вільні вікна, спроби й паузи повторів")
def clinic_slots(service_id: str = Query("vacc-dog", examples=["vacc-dog"]),
                 day: date = Query(date(2026, 11, 4), description="День, YYYY-MM-DD")) -> dict:
    st = state()
    before = len(st["backend"].journal)
    r = st["clinic"].free_slots(service_id, day)
    return {"результат адаптера": _result(r), "спроб": st["clinic"].attempts, "паузи між повторами, с":
            [round(p, 2) for p in st["clinic"].pauses], "запити до календаря": st["backend"].journal[before:]}


# --- 3. Запис лише після підтвердження -------------------------------------------------------

def _action(action_id: str, s: Session):
    action = state()["toolbox"].pending.get(action_id, s)
    if action is None:
        raise HTTPException(status_code=404, detail="Очікувану дію не знайдено")
    return action


@app.get("/actions/{action_id}", tags=[T3], summary="Екран підтвердження: точні аргументи й відбиток дії")
def action_get(action_id: str = Path(examples=["A-001"]), s: Session = Depends(session)) -> dict:
    return action_view(_action(action_id, s), s)


class ConfirmBody(BaseModel):
    fingerprint: str = Field(description="Відбиток з екрана, який бачив власник (GET /actions/{action_id})")


@app.post("/actions/{action_id}/confirm", tags=[T3],
          summary="Власник натиснув «Підтвердити»: створюється лише запис із цим відбитком, з ключем дії")
def action_confirm(body: ConfirmBody, action_id: str = Path(examples=["A-001"]), s: Session = Depends(session)) -> dict:
    st = state()
    before = len(st["backend"].journal)
    r = confirm(action_id, body.fingerprint, s, st["toolbox"].pending, st["clinic"])
    return {"результат для моделі": _result(r), "запити до календаря": st["backend"].journal[before:],
            "активних записів власника": st["backend"].count(s.owner_id)}


@app.post("/actions/{action_id}/cancel", tags=[T3], summary="Власник натиснув «Скасувати»")
def action_cancel(action_id: str = Path(examples=["A-001"]), s: Session = Depends(session)) -> dict:
    st = state()
    r = cancel(action_id, s, st["toolbox"].pending)
    return {"результат для моделі": _result(r), "активних записів власника": st["backend"].count(s.owner_id)}


# --- 4. MCP ----------------------------------------------------------------------------------

_mcp_lock = threading.Lock()


def _run(fn, *args):
    """Асинхронний клієнт MCP з обробника: окремий цикл подій; на Windows — Proactor (потрібен підпроцесам)."""
    factory = getattr(asyncio, "ProactorEventLoop", None) if sys.platform == "win32" else None
    with _mcp_lock:
        return asyncio.run(fn(*args), loop_factory=factory)


def _mcp_unavailable(err: BaseException):
    """Збій сервера MCP — 503. Але 501 (не реалізовано) і 502 (модель недоступна) з групи винятків anyio
    піднімаємо як є: інакше «не реалізовано execute_call» виглядало б як недоступний сервер."""
    found = [err]
    while found:
        e = found.pop(0)
        if isinstance(e, (HTTPException, NotImplementedError)):
            raise e from err
        found.extend(getattr(e, "exceptions", ()))
    raise HTTPException(status_code=503, detail=f"Сервер MCP недоступний: {type(err).__name__}: {str(err)[:200]}. "
                        "Host не показує моделі інструментів цього сервера.") from err


@app.get("/mcp/server", tags=[T4], summary="Host запускає сервер MCP підпроцесом (stdio) і читає перелік: "
                                          "tools, шаблони resources, prompts")
def mcp_server(s: Session = Depends(session)) -> dict:
    from .mcp_host import ALLOWED_TOOLS, describe, server_params
    params = server_params(s.owner_id)
    try:
        info = _run(describe, params)
    except Exception as err:
        _mcp_unavailable(err)
    return {"команда запуску": f"{params.command} {' '.join(params.args)}", "LAPKA_OWNER_ID": s.owner_id,
            "host показує моделі": sorted(ALLOWED_TOOLS), **info}


class McpCallBody(BaseModel):
    arguments: dict[str, Any] | str = Field(description="Аргументи так, як їх пропонує модель: об'єкт або рядок JSON",
                                            examples=[{"query": "чипування", "max_results": 1}])


@app.post("/mcp/tools/{name}/call", tags=[T4],
          summary="Пропозиція виконується через host: перевірки host (дозволені назви, JSON) → tools/call на сервері")
def mcp_call(body: McpCallBody, name: str = Path(examples=["search_services"]), s: Session = Depends(session)) -> dict:
    from .mcp_host import connect, execute_call, server_params
    raw = body.arguments if isinstance(body.arguments, str) else json.dumps(body.arguments, ensure_ascii=False)

    async def run():
        async with connect(server_params(s.owner_id)) as client:
            return await execute_call(client, ToolCall("mcp_demo_1", name, raw))

    try:
        text, is_error = _run(run)
    except Exception as err:
        _mcp_unavailable(err)
    return {"tool": name, "LAPKA_OWNER_ID": s.owner_id, "аргументи від моделі": raw, "is_error": is_error,
            "вміст для моделі": text[:2000]}


@app.post("/mcp/chat", tags=[T4], summary="Host: перелік із сервера MCP → модель → виклик виконує сервер → "
                                         "відповідь (2 виклики моделі)")
def mcp_chat(body: ChatBody, s: Session = Depends(session)) -> dict:
    from .mcp_host import answer_via_mcp, server_params
    model = _Model()
    try:
        ex = _run(answer_via_mcp, body.question, server_params(s.owner_id), model)
    except Exception as err:
        _mcp_unavailable(err)
    return {"питання": ex.question,
            "2. пропозиції моделі (function_call)": [{"call_id": c.id, "name": c.name, "arguments": c.arguments}
                                                      for c in ex.proposals],
            "результати сервера MCP": [{"call_id": cid, **r} for cid, r in ex.results],
            "5. відповідь моделі": ex.answer, "викликів моделі": model.calls,
            "провайдер": model.provider, "модель": model.model}

# Готовий файловий сервер: окрема папка навчальних прайсів.
from .external_mcp import make_router as _external_router

app.include_router(_external_router())


@app.post("/files/catalog-compare", tags=["Готовий Filesystem MCP"])
async def compare_price_catalog():
    import asyncio
    from .external_mcp import inspect_files, compare_catalog, FilesystemFailure
    try:
        report = await asyncio.wait_for(inspect_files(), timeout=30)
        prices = {service.service_id: service.price_uah for service in Catalog().services}
        report["catalog_alignment"] = compare_catalog(report["current_values"], prices)
        return report
    except NotImplementedError:
        raise
    except FilesystemFailure as exc:
        return JSONResponse(status_code=503, content={"status": "unavailable", "error": str(exc)})
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable", "error": "server_failure"})
