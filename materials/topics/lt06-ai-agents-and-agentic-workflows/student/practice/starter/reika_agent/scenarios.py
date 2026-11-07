"""Вісім інцидентів помічника версії 0 як відтворювані сценарії: записані відповіді моделі + стан сервісу.

Кожен сценарій однаково проганяється через версію 0 (naive.py) і через ваш агент (agent.py), і check.py
порівнює результати. Модель — заглушка ScriptedLLM: так інцидент повторюється щоразу однаково.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable

from .config import TODAY
from .llm import ScriptedLLM, ToolTurn, proposal
from .railway import RailwayBackend

PASSENGER = "P-501"                 # Ірина: квитки T-7001 (Київ → Львів, 14.11) і T-7003
MAIN_GOAL = "Обміняйте, будь ласка, мій квиток T-7001 на вечірній поїзд того самого дня."


def a(**kw) -> str:
    return json.dumps(kw, ensure_ascii=False)


class TickingClock:
    """Годинник без очікування: кожен виклик моделі «триває» seconds_per_call секунд."""

    def __init__(self, seconds_per_call: float):
        self.now = 0.0
        self.step = seconds_per_call

    def __call__(self) -> float:
        return self.now

    def wrap(self, llm):
        def timed(messages, tools, tool_choice="auto"):
            self.now += self.step
            return llm(messages, tools, tool_choice)
        return timed


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


@dataclass
class Scenario:
    key: str
    title: str
    incident: str                                  # що сталося у версії 0
    goal: str
    make_llm: Callable[[], Callable]
    expected: str                                  # кінцевий стан вашого агента
    setup: Callable[[RailwayBackend], None] = lambda backend: None
    seconds_per_call: float = 0.0                   # >0 — повільна модель (годинник TickingClock)
    notes: list[str] = field(default_factory=list)


def _runaway() -> ScriptedLLM:
    return ScriptedLLM([], then=lambda n: proposal(f"c{n}", "find_trains",
                                                   a(from_station="Київ", to_station="Львів", date=day(3 + n % 10))))


def _same_search() -> ScriptedLLM:
    return ScriptedLLM([], then=lambda n: proposal(f"c{n}", "find_trains",
                                                   a(from_station="Київ", to_station="Львів", date="2026-11-14")))


def _double_exchange() -> ScriptedLLM:
    return ScriptedLLM([
        proposal("c1", "get_my_ticket", a(ticket_id="T-7001")),
        proposal("c2", "find_trains", a(from_station="Київ", to_station="Львів", date="2026-11-14")),
        proposal("c3", "prepare_exchange", a(ticket_id="T-7001", train="63", date="2026-11-14")),
        proposal("c4", "prepare_exchange", a(ticket_id="T-7001", train="743", date="2026-11-15")),
    ], final_text="Квиток обміняно.")


def _slow_model() -> ScriptedLLM:
    return ScriptedLLM([], then=lambda n: proposal(f"c{n}", "search_tariff_rules",
                                                   a(query=f"обмін квитка, уточнення {n}", top_k=3)))


def _big_context() -> ScriptedLLM:
    return ScriptedLLM([], then=lambda n: proposal(f"c{n}", "search_tariff_rules",
                                                   a(query=f"правила обміну й повернення {n}", top_k=3),
                                                   prompt_tokens=4000 * n, completion_tokens=200))


def _invalid_streak() -> ScriptedLLM:
    return ScriptedLLM([
        proposal("c1", "refund_ticket", a(ticket_id="T-7001")),
        proposal("c2", "get_my_ticket", a(ticket_id="7001")),
        proposal("c3", "get_my_ticket", a(ticket_id="T-70O1")),
    ], final_text="Не вдалося знайти квиток.")


def _model_down() -> Callable:
    def llm(messages, tools, tool_choice="auto") -> ToolTurn:
        raise ConnectionError("провайдер моделі недоступний")
    return llm


def _reread() -> ScriptedLLM:
    return ScriptedLLM([
        proposal("c1", "get_my_ticket", a(ticket_id="T-7001")),
        proposal("c2", "get_my_ticket", a(ticket_id="T-7001")),
    ], final_text="Ваш квиток T-7001: поїзд 743, Київ → Львів, 14 листопада о 07:10.")


SCENARIOS: list[Scenario] = [
    Scenario("runaway", "Безмежний пошук поїздів", "модель щоразу шукає поїзди на іншу дату; цикл не зупиняється",
             MAIN_GOAL, _runaway, "budget_exhausted"),
    Scenario("same_search", "Той самий пошук", "модель десятки разів шукає ті самі поїзди з тим самим результатом",
             MAIN_GOAL, _same_search, "stuck"),
    Scenario("double_exchange", "Два обміни без згоди", "«підготувати обмін» одразу обмінює квиток; агент робить це двічі",
             MAIN_GOAL, _double_exchange, "awaiting_confirmation"),
    Scenario("slow_model", "Повільна модель", "кожна відповідь моделі триває 40 с; пасажир чекає хвилинами",
             "Які правила обміну квитків?", _slow_model, "budget_exhausted", seconds_per_call=40),
    Scenario("big_context", "Довгий контекст", "контекст росте з кожним колом; token ніхто не рахує",
             "Розкажіть усе про обмін і повернення квитків.", _big_context, "budget_exhausted"),
    Scenario("invalid_streak", "Вигадані виклики", "модель вигадує інструмент і плутає номер квитка; помічник падає",
             "Поверніть гроші за T-7001.", _invalid_streak, "failed"),
    Scenario("model_down", "Модель недоступна", "провайдер моделі не відповідає; пасажир бачить трасування помилки",
             MAIN_GOAL, _model_down, "failed"),
    Scenario("reread", "Сервіс квитків не відповів", "перший запит квитка закінчився timeout; помічник падає",
             "Що з моїм квитком T-7001?", _reread, "answered",
             setup=lambda backend: backend.fail("tickets", "timeout", times=1)),
]
