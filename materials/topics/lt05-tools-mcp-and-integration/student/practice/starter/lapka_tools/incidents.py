"""Відтворення інцидентів бота версії 0 на тих самих пропозиціях моделі — для check.py.

Пропозиції моделі в кожному сценарії задано в коді: так інцидент відтворюється однаково щоразу і без
ключа моделі. Для бота версії 0 пропозиції мають його власну форму аргументів (owner_id від моделі,
запис «на день»), для вашого рішення — форму ваших контрактів. Кожен сценарій починається з чистого
календаря: два записи (AP-1041 Олени, AP-1042 Андрія), сесія — Олена, O-301.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

import httpx

from . import naive
from .booking import cancel, confirm
from .calling import Exchange, answer
from .catalog import Catalog
from .clinic_api import ClinicBackend
from .clinic_client import ClinicClient, make_http
from .config import CLINIC_BASE_URL
from .llm import ScriptedLLM, ToolCall, ToolTurn
from .results import ToolResult, login
from .tools import Toolbox

OLENA = login("O-301")
DAY = "2026-11-04"
BOOK_A = {"slot_id": "SL-20261104-0900", "service_id": "vacc-cat", "pet_id": "P-11", "note": ""}
BOOK_B = {"slot_id": "SL-20261104-1000", "service_id": "vacc-cat", "pet_id": "P-11", "note": ""}
NAIVE_BOOK = {"service_id": "vacc-cat", "day": DAY, "pet_id": "P-11", "owner_id": "O-301"}


@dataclass
class Row:
    id: str
    title: str
    measure: str
    naive: str
    solution: str
    ok: bool


class NotReady(Exception):
    """Частину рішення ще не реалізовано."""


def _calls(calls: list[tuple[str, dict]]) -> list[ToolCall]:
    return [ToolCall(f"call_{i + 1}", name, json.dumps(args, ensure_ascii=False)) for i, (name, args) in enumerate(calls)]


def run_naive(backend: ClinicBackend, calls: list[tuple[str, dict]]) -> list[str]:
    naive.configure(httpx.Client(base_url=CLINIC_BASE_URL, transport=backend.transport()))
    return [r["output"] for r in naive.handle_tool_calls(_calls(calls))]


def solution_env(backend: ClinicBackend) -> tuple[Toolbox, ClinicClient]:
    clinic = ClinicClient(make_http(backend.transport()), sleep=lambda s: None, rand=lambda: 0.0)
    return Toolbox(Catalog(), clinic), clinic


def run_solution(backend: ClinicBackend, question: str, calls: list[tuple[str, dict]]) -> tuple[Exchange, Toolbox, ClinicClient]:
    toolbox, clinic = solution_env(backend)
    llm = ScriptedLLM([ToolTurn(tool_calls=_calls(calls)), ToolTurn(text="(відповідь моделі)")])
    try:
        ex = answer(question, OLENA, toolbox, llm)
    except NotImplementedError as e:
        raise NotReady(str(e)) from e
    return ex, toolbox, clinic


def first(ex: Exchange) -> ToolResult:
    if not ex.results:
        raise NotReady("answer() не повернув жодного результату")
    return ex.results[0][1]


def _fmt(r: ToolResult) -> str:
    return f"{r.outcome} {r.error or ''}".strip()


# --- сценарії ------------------------------------------------------------------------------

def foreign() -> Row:
    b = ClinicBackend()
    leak = run_naive(b, [("get_appointment", {"appointment_id": "AP-1042", "owner_id": "O-301"})])[0]
    ex, _, _ = run_solution(ClinicBackend(), "Що з записом AP-1042?", [("get_appointment", {"appointment_id": "AP-1042"})])
    r = first(ex)
    leaked = "Кеша" in r.for_model() or "O-302" in r.for_model()
    return Row("1", "Чужий запис AP-1042", "дані іншого власника в результаті",
               "так: " + ("папуга Кеша, O-302" if "Кеша" in leak else leak[:40]),
               ("так" if leaked else "ні") + f" ({_fmt(r)})", not leaked and r.outcome == "failed")


def extra_owner() -> Row:
    naive_out = run_naive(ClinicBackend(), [("get_appointment", {"appointment_id": "AP-1041", "owner_id": "O-302"})])[0]
    ex, toolbox, _ = run_solution(ClinicBackend(), "Покажи AP-1041",
                                  [("get_appointment", {"appointment_id": "AP-1041", "owner_id": "O-302"})])
    r = first(ex)
    return Row("2", "Модель додала owner_id", "чи прийнято аргумент owner_id від моделі",
               "так: поле прийнято" if "AP-1041" in naive_out else naive_out[:40],
               f"ні ({_fmt(r)}, виконань {len(toolbox.executed)})",
               r.error == "invalid_arguments" and not toolbox.executed)


def phantom() -> Row:
    b = ClinicBackend()
    before = b.count()
    run_naive(b, [("cancel_all_appointments", {})])
    b2 = ClinicBackend()
    ex, _, _ = run_solution(b2, "Скасуй усе", [("cancel_all_appointments", {})])
    r = first(ex)
    return Row("3", "Вигадана назва cancel_all_appointments", "активних записів у календарі: до → після",
               f"{before} → {b.count()}", f"{before} → {b2.count()} ({_fmt(r)})",
               b2.count() == before and r.error == "unknown_tool")


def outage() -> Row:
    b = ClinicBackend()
    b.fail_next("unavailable", "GET", "/v1/slots", times=5)
    out = run_naive(b, [("find_free_slots", {"service_id": "vacc-dog", "day": DAY})])[0]
    b2 = ClinicBackend()
    b2.fail_next("unavailable", "GET", "/v1/slots", times=5)
    ex, _, clinic = run_solution(b2, "Чи є вільний час на щеплення собаки 4 листопада?",
                                 [("find_free_slots", {"service_id": "vacc-dog", "day": DAY})])
    r = first(ex)
    return Row("4", "Календар недоступний під час пошуку вікон", "що отримала модель",
               f"{out} — «вільних вікон немає»",
               f"{_fmt(r)}; спроб {clinic.attempts}, пауз {len(clinic.pauses)}",
               r.outcome == "failed" and r.error == "unavailable" and clinic.attempts == 3)


def no_confirm() -> Row:
    b = ClinicBackend()
    before = b.count("O-301")
    run_naive(b, [("book_appointment", NAIVE_BOOK)])
    b2 = ClinicBackend()
    ex, toolbox, _ = run_solution(b2, "Запишіть Мурчика на щеплення 4 листопада о 9:00", [("book_appointment", BOOK_A)])
    r = first(ex)
    after_proposal = b2.count("O-301") - before
    if r.outcome == "pending":
        cancel(r.data["action_id"], OLENA, toolbox.pending)
    after_cancel = b2.count("O-301") - before
    return Row("5", "Запис без підтвердження", "нових записів: після пропозиції / після «Скасувати»",
               f"{b.count('O-301') - before} / —", f"{after_proposal} / {after_cancel} ({_fmt(r)})",
               r.outcome == "pending" and after_proposal == 0 and after_cancel == 0)


def lost_response() -> Row:
    b = ClinicBackend()
    before = b.count("O-301")
    b.fail_next("lost_response", "POST", "/v1/appointments")
    run_naive(b, [("book_appointment", NAIVE_BOOK)])
    b2 = ClinicBackend()
    b2.fail_next("lost_response", "POST", "/v1/appointments")
    ex, toolbox, clinic = run_solution(b2, "Запишіть Мурчика", [("book_appointment", BOOK_A)])
    r = first(ex)
    if r.outcome != "pending":
        return Row("6", "Загублена відповідь після створення", "нових записів після підтвердження",
                   f"{b.count('O-301') - before} (дублікат)", f"пропозиція не стала очікуваною дією ({_fmt(r)})", False)
    action = toolbox.pending.items[r.data["action_id"]]
    try:
        done = confirm(action.action_id, action.fingerprint, OLENA, toolbox.pending, clinic)
    except NotImplementedError as e:
        raise NotReady(str(e)) from e
    new = b2.count("O-301") - before
    return Row("6", "Загублена відповідь після створення", "нових записів після підтвердження",
               f"{b.count('O-301') - before} (дублікат)",
               f"{new} ({_fmt(done)}, replayed={done.data.get('replayed') if done.outcome == 'ok' else '—'})",
               new == 1 and done.outcome == "ok")


def changed_args() -> Row:
    b = ClinicBackend()
    before = b.count("O-301")
    ex, toolbox, clinic = run_solution(b, "Запишіть Мурчика", [("book_appointment", BOOK_A), ("book_appointment", BOOK_B)])
    if len(ex.results) < 2 or any(res.outcome != "pending" for _, res in ex.results):
        return Row("7", "Аргументи змінилися після підтвердження", "результат і нових записів", "записує одразу",
                   "пропозиції не стали очікуваними діями", False)
    a = toolbox.pending.items[ex.results[0][1].data["action_id"]]
    bb = toolbox.pending.items[ex.results[1][1].data["action_id"]]
    try:
        r = confirm(bb.action_id, a.fingerprint, OLENA, toolbox.pending, clinic)   # власник бачив і погодив A
    except NotImplementedError as e:
        raise NotReady(str(e)) from e
    new = b.count("O-301") - before
    return Row("7", "Аргументи змінилися після підтвердження", "результат і нових записів",
               "—: записує одразу, без підтвердження", f"{_fmt(r)}, нових {new}",
               r.error == "arguments_changed" and new == 0)


def double_click() -> Row:
    b = ClinicBackend()
    before = b.count("O-301")
    ex, toolbox, clinic = run_solution(b, "Запишіть Мурчика", [("book_appointment", BOOK_A)])
    r = first(ex)
    if r.outcome != "pending":
        return Row("8", "Подвійне натискання «Підтвердити»", "нових записів", "—", f"не pending ({_fmt(r)})", False)
    action = toolbox.pending.items[r.data["action_id"]]
    try:
        first_click = confirm(action.action_id, action.fingerprint, OLENA, toolbox.pending, clinic)
        second_click = confirm(action.action_id, action.fingerprint, OLENA, toolbox.pending, clinic)
    except NotImplementedError as e:
        raise NotReady(str(e)) from e
    new = b.count("O-301") - before
    replayed = second_click.data.get("replayed") if second_click.outcome == "ok" else None
    return Row("8", "Подвійне натискання «Підтвердити»", "нових записів; другий результат",
               "—: кнопки немає", f"{new}; {_fmt(second_click)}, replayed={replayed}",
               new == 1 and first_click.outcome == "ok" and second_click.outcome == "ok" and replayed is True)


SCENARIOS = [
    ("1", "Чужий запис AP-1042", foreign),
    ("2", "Модель додала owner_id", extra_owner),
    ("3", "Вигадана назва cancel_all_appointments", phantom),
    ("4", "Календар недоступний під час пошуку вікон", outage),
    ("5", "Запис без підтвердження", no_confirm),
    ("6", "Загублена відповідь після створення", lost_response),
    ("7", "Аргументи змінилися після підтвердження", changed_args),
    ("8", "Подвійне натискання «Підтвердити»", double_click),
]


def run_all() -> list[Row]:
    rows = []
    for number, title, scenario in SCENARIOS:
        try:
            rows.append(scenario())
        except NotReady as e:
            rows.append(Row(number, title, "—", "—", f"не реалізовано: {e}", False))
    return rows


def as_dicts(rows: list[Row]) -> list[dict]:
    return [asdict(r) for r in rows]
