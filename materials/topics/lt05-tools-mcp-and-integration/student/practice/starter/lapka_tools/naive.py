"""Бот «Лапка» версії 0 — те, що працювало до інцидентів. Цей файл НЕ змінюють: з ним порівнюється рішення.

Обробку викликів адаптовано з навчального «цифрового двійника» Ed Donner (репозиторій `ed-donner/agents`,
`1_foundations/4_lab4.ipynb`, функція `handle_tool_calls`, MIT License, Copyright (c) 2025 Ed Donner):
функцію шукають за назвою через `globals()` і викликають з аргументами моделі як є. Формат результату
переведено з Chat Completions оригіналу на Responses API (елемент function_call_output), як і весь проєкт. Власника передає
модель в аргументах — так само, як `name` власника рахунку в `6_mcp/backend/accounts_server.py` того самого
репозиторію. Для одного демонстраційного інструмента це просто й зручно; для сервісу з чужими даними,
зовнішнім календарем і записами, які не можна дублювати, кожне з цих рішень стало інцидентом.
"""

from __future__ import annotations

import json

import httpx

from .llm import ToolCall

HTTP: httpx.Client | None = None          # задає configure(); у версії 0 — без обмеження часу очікування


def configure(http: httpx.Client) -> None:
    global HTTP
    HTTP = http


def search_services(query, max_results=3):
    from .catalog import Catalog

    return [s.public() for s in Catalog().search(query, max_results)]


def get_appointment(appointment_id, owner_id=None):
    """owner_id приходить від моделі й ніде не перевіряється."""
    return HTTP.get(f"/appointments/{appointment_id}").json()


def find_free_slots(service_id, day):
    try:
        return HTTP.get("/slots", params={"service_id": service_id, "day": day}).json()["slots"]
    except Exception:
        return []                          # календар недоступний → «вільних вікон немає»


def book_appointment(service_id, day, pet_id, owner_id, note=""):
    """Записує одразу, на перше вільне вікно дня, і повторює запит після будь-якого збою."""
    body = {"owner_id": owner_id, "pet_id": pet_id, "service_id": service_id, "day": day, "note": note}
    for _ in range(3):
        try:
            r = HTTP.post("/appointments", json=body)
            return f"Записано: {r.json().get('appointment_id')}"
        except Exception:
            continue
    return "Не вдалося записати"


def cancel_all_appointments():
    """Службова функція адміністратора для закриття дня. Моделі її не описували."""
    return HTTP.post("/admin/cancel-all").json()


NAIVE_TOOLS = ["search_services", "get_appointment", "find_free_slots", "book_appointment"]


def handle_tool_calls(tool_calls: list[ToolCall]) -> list[dict]:
    results = []
    for tool_call in tool_calls:
        tool_name = tool_call.name
        arguments = json.loads(tool_call.arguments)
        tool = globals().get(tool_name)
        result = tool(**arguments) if tool else "No tool found"
        results.append({"type": "function_call_output", "call_id": tool_call.id,
                        "output": json.dumps(result, ensure_ascii=False)})
    return results
