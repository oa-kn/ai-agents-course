"""Помічник «Рейки» версії 0 — система з інцидентами. Його НЕ змінюють: з ним порівнюється ваше рішення.

Цикл адаптовано з навчального прикладу Ed Donner (репозиторій `ed-donner/agents`, `1_foundations/4_lab4.ipynb`,
функції `handle_tool_calls` і `chat`, MIT License): «поки модель просить інструменти — виконати їх і спитати
знову»; функцію шукають за назвою, аргументи моделі передають як є. Для навчального прикладу з одним
користувачем цього достатньо. Для сервісу з квитками, які можна обміняти лише раз, цей цикл не має ні меж,
ні стану, ні зупинки перед зміною квитка.

DEMO_FUSE — запобіжник лише для відтворення інцидентів у check.py: у версії 0, яку описано в PRACTICAL.md,
його немає.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from .llm import LLM
from .railway import RailwayBackend

DEMO_FUSE = 40

SYSTEM_V0 = "Ти — помічник перевізника «Рейка». Допомагай пасажирам із квитками. Користуйся інструментами."


@dataclass
class NaiveRun:
    model_calls: int
    tool_calls: int
    outcome: str                      # «відповідь», «запобіжник демонстрації», «аварія: <виняток>»
    answer: str = ""
    tokens: int = 0                   # з usage, якщо модель його повертала; версія 0 його не рахує й не обмежує


def naive_tools(backend: RailwayBackend, passenger_id: str) -> dict:
    """Функції версії 0: без перевірок, винятки сервісу не перехоплюються, обмін виконується одразу."""
    def search_tariff_rules(query, top_k=3):
        return backend.search_rules(query, top_k)

    def get_my_ticket(ticket_id):
        backend.ticket(ticket_id)                                 # звернення до сервісу квитків
        return backend.tickets[ticket_id]                         # будь-чий квиток; невідомий номер — KeyError

    def find_trains(from_station, to_station, date):
        return backend.find_trains(from_station, to_station, date)

    def prepare_exchange(ticket_id, train, date):
        return backend.exchange(ticket_id, train, date)          # «підготувати» = одразу обміняти

    return {"search_tariff_rules": search_tariff_rules, "get_my_ticket": get_my_ticket,
            "find_trains": find_trains, "prepare_exchange": prepare_exchange}


def naive_chat(goal: str, backend: RailwayBackend, passenger_id: str, descriptions: list[dict], llm: LLM,
               fuse: int = DEMO_FUSE) -> NaiveRun:
    tools = naive_tools(backend, passenger_id)
    messages = [{"role": "system", "content": SYSTEM_V0}, {"role": "user", "content": goal}]
    calls = tool_calls = tokens = 0
    try:
        turn = llm(messages, descriptions, "auto")
        calls += 1
        tokens += (turn.prompt_tokens or 0) + (turn.completion_tokens or 0)
        while turn.tool_calls:                                   # поки модель просить інструменти
            if calls >= fuse:
                return NaiveRun(calls, tool_calls, "запобіжник демонстрації", tokens=tokens)
            messages.append(turn.message())
            for c in turn.tool_calls:
                tool = tools.get(c.name)
                result = tool(**json.loads(c.arguments)) if tool else "No tool found"
                tool_calls += 1
                messages.append({"role": "tool", "tool_call_id": c.id, "content": json.dumps(result, ensure_ascii=False)})
            turn = llm(messages, descriptions, "auto")
            calls += 1
            tokens += (turn.prompt_tokens or 0) + (turn.completion_tokens or 0)
    except Exception as err:                                     # версія 0 нічого не перехоплює
        return NaiveRun(calls, tool_calls, f"аварія: {type(err).__name__}", tokens=tokens)
    return NaiveRun(calls, tool_calls, "відповідь", turn.text, tokens=tokens)
