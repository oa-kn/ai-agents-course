"""Сервіс «Лапка» (api.py): ті самі правила через HTTP — без мережі й ключа.

Модель у /chat підміняє заглушка в api._state["llm"]. Тести використовують результати 1–3; у стартовому
проєкті ендпоінти нереалізованих частин відповідають 501, і ці тести падають, доки частину не зроблено.
"""

import json

import pytest
from fastapi.testclient import TestClient

from lapka_tools import api
from lapka_tools.llm import ScriptedLLM, ToolTurn, proposal

BOOK = {"slot_id": "SL-20261104-0900", "service_id": "vacc-cat", "pet_id": "P-11", "note": ""}


@pytest.fixture
def client():
    api._state.clear()
    api.reset()
    api._state["clinic"].sleep = lambda s: None            # паузи між повторами записуються, але не очікуються
    yield TestClient(api.app)
    api._state.clear()


def call(client, name, args, owner="O-301"):
    r = client.post(f"/tools/{name}/call", json={"arguments": args}, headers={"X-Demo-Owner": owner})
    assert r.status_code == 200, r.text
    return r.json()["результат для моделі"]


def test_swagger_and_flat_tool_descriptions(client):
    assert client.get("/docs").status_code == 200
    tools = client.get("/tools").json()["інструменти"]
    assert [t["name"] for t in tools] == ["search_services", "get_appointment", "find_free_slots", "book_appointment"]
    assert all(t["type"] == "function" and "function" not in t for t in tools), "плаский формат Responses API"


def test_foreign_appointment_looks_like_missing(client):
    assert call(client, "get_appointment", {"appointment_id": "AP-1042"})["error"] == "not_found"
    assert call(client, "get_appointment", {"appointment_id": "AP-1042"}, owner="O-302")["data"]["pet"] == "папуга Кеша"


def test_replay_pairs_results_with_call_id(client):
    body = {"question": "Скасуй усе", "proposals": [{"call_id": "c9", "name": "cancel_all_appointments", "arguments": {}}]}
    view = client.post("/chat/replay", json=body).json()
    assert view["4. результати для моделі (function_call_output)"][0]["error"] == "unknown_tool"
    last = view["вхід останнього запиту до моделі (input)"]
    assert [m.get("role") or m.get("type") for m in last] == ["system", "user", "function_call", "function_call_output"]
    assert last[2]["call_id"] == last[3]["call_id"] == "c9"
    assert client.get("/demo/clinic").json()["активних записів"] == {"O-301": 1, "O-302": 1}


def test_booking_needs_confirmation_and_is_created_once(client):
    r = call(client, "book_appointment", BOOK)
    assert r["outcome"] == "pending"
    screen = client.get(f"/actions/{r['data']['action_id']}").json()
    url = f"/actions/{screen['action_id']}/confirm"
    assert client.post(url, json={"fingerprint": "0" * 64}).json()["результат для моделі"]["error"] == "arguments_changed"
    client.post("/demo/fault", json={"kind": "lost_response", "method": "POST", "path_prefix": "/v1/appointments"})
    first = client.post(url, json={"fingerprint": screen["fingerprint"]}).json()
    again = client.post(url, json={"fingerprint": screen["fingerprint"]}).json()
    assert first["результат для моделі"]["outcome"] == "ok" and again["результат для моделі"]["data"]["replayed"] is True
    assert again["активних записів власника"] == 2                   # AP-1041 і рівно один новий


def test_chat_with_injected_model(client):
    api._state["llm"] = ScriptedLLM([proposal("m1", "search_services", json.dumps({"query": "чипування", "max_results": 1})),
                                     ToolTurn(text="Чипування коштує 600 грн.")])
    view = client.post("/chat", json={"question": "Скільки коштує чипування?"}).json()
    assert view["викликів моделі"] == 2 and view["3. виконано застосунком"] == ["search_services"]
    assert view["5. відповідь моделі"].startswith("Чипування")


def test_incidents_endpoint(client):
    assert client.get("/incidents").json()["виправлено"] == "8 з 8"
