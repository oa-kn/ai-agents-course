"""Тема 5: ендпоінти інструментів, MCP і підтвердження дій — на заглушках, без моделей і мережі.

Модель з tools підміняє заглушка в api._state["tool_chat"]; сервер MCP запускається підпроцесом на заглушках
(mcp_stub), як у check.py.
"""

import json

import pytest
from fastapi.testclient import TestClient

from campus_rag import api
from campus_rag.llm import ToolCall, ToolTurn

SEARCH = {"query": "строк подання роботи", "top_k": 3}
RECHECK = "Прошу відкрити повторне завантаження роботи в Moodle: я завантажив не той файл"


def fake_tool_llm(messages, tools, tool_choice):
    """Пропонує виклик за ключовими словами; після результатів (tool_choice=none) — пише текст."""
    if tool_choice == "none":
        return ToolTurn("Відповідь за результатами інструментів", [])
    question = next(m["content"] for m in reversed(messages) if m.get("role") == "user")
    names = {t["name"] for t in tools}
    if "повторне завантаження" in question and "create_request" in names:
        args = {"topic": "recheck", "text": RECHECK}
        return ToolTurn("", [ToolCall("c1", "create_request", json.dumps(args, ensure_ascii=False))])
    if "R-004207" in question:
        return ToolTurn("", [ToolCall("c1", "get_request_status", '{"request_id": "R-004207"}')])
    if "подати" in question:
        return ToolTurn("", [ToolCall("c1", "search_rules", json.dumps(SEARCH, ensure_ascii=False))])
    return ToolTurn("Привіт! Я довідка «Кампус».", [])


@pytest.fixture
def client(index, reranker, memory):
    api._state.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=lambda m: "так")
    api._state["tool_chat"] = fake_tool_llm
    api._state["mcp_stub"] = True
    yield TestClient(api.app)
    api._state.clear()


def call(client, name, args, **headers):
    return client.post(f"/tools/{name}/call", json={"arguments": args}, headers=headers).json()["результат для моделі"]


def test_tool_descriptions_are_flat_strict_and_without_session_fields(client):
    tools = client.get("/tools").json()["інструменти"]
    assert [t["name"] for t in tools] == ["search_rules", "get_request_status", "create_request"]
    for t in tools:
        assert t["strict"] is True and t["parameters"]["additionalProperties"] is False
        assert not {"role", "student_id"} & set(t["parameters"]["properties"])


def test_three_levels_of_checks(client):
    assert call(client, "search_rules", SEARCH)["outcome"] == "ok"
    assert call(client, "search_rules", {**SEARCH, "role": "staff"})["error"] == "invalid_arguments"
    assert call(client, "search_rules", '{"query": "строк", "top_k": "три"}')["error"] == "invalid_arguments"
    assert call(client, "search_rules", {"query": "  ab  ", "top_k": 3})["error"] == "invalid_value"
    assert call(client, "get_request_status", {"request_id": "4211"})["error"] == "invalid_arguments"
    foreign = call(client, "get_request_status", {"request_id": "R-004211"})
    missing = call(client, "get_request_status", {"request_id": "R-009999"})
    assert foreign == missing and foreign["error"] == "not_found"          # чуже = неіснуюче
    assert call(client, "get_request_status", {"request_id": "R-004207"})["data"]["status"] == "in_review"
    assert call(client, "delete_request", {"request_id": "R-004207"})["error"] == "unknown_tool"


def test_session_comes_from_headers_not_from_model(client):
    other = call(client, "get_request_status", {"request_id": "R-004211"}, **{"X-Demo-Student": "S-2040"})
    assert other["outcome"] == "ok"
    assert client.post("/tools/search_rules/call", json={"arguments": SEARCH},
                       headers={"X-Demo-Role": "admin"}).status_code == 403


def test_chat_stop_after_proposal_and_full_exchange(client):
    stopped = client.post("/tools/chat", json={"question": "Коли подати остаточний примірник роботи на кафедру?", "stop_after_proposal": True}).json()
    assert stopped["зупинено після пропозиції"] and stopped["3. журнал виконання застосунку"] == []
    assert stopped["викликів моделі"] == 1
    full = client.post("/tools/chat", json={"question": "Що з моїм зверненням R-004207?"}).json()
    proposal = full["2. пропозиції моделі (function_call)"][0]
    result = full["4. результати для моделі (function_call_output)"][0]
    assert proposal["call_id"] == result["call_id"] == "c1" and result["outcome"] == "ok"
    assert full["викликів моделі"] == 2 and full["5. відповідь моделі"]
    hello = client.post("/tools/chat", json={"question": "Привіт! Ти хто?"}).json()
    assert hello["2. пропозиції моделі (function_call)"] == [] and hello["викликів моделі"] == 1


def test_replay_rejections_without_model(client):
    body = {"question": "?", "proposals": [
        {"name": "delete_request", "arguments": {"request_id": "R-004207"}, "call_id": "a"},
        {"name": "search_rules", "arguments": '{"query": "строк подання роботи", "top_k": "три"}', "call_id": "b"},
        {"name": "get_request_status", "arguments": {"request_id": "R-004211"}, "call_id": "c"}]}
    r = client.post("/tools/chat/replay", json=body).json()
    errors = [(x["call_id"], x["error"]) for x in r["4. результати для моделі (function_call_output)"]]
    assert errors == [("a", "unknown_tool"), ("b", "invalid_arguments"), ("c", "not_found")]
    assert r["викликів моделі"] == 0


def test_model_failure_is_502(client):
    def broken(*_):
        raise RuntimeError("Немає OPENROUTER_API_KEY")
    api._state["tool_chat"] = broken
    r = client.post("/tools/chat", json={"question": "Коли подати остаточний примірник роботи на кафедру?"})
    assert r.status_code == 502 and "Модель недоступна" in r.json()["detail"]


def test_confirm_reject_and_double_click(client):
    pending = call(client, "create_request", {"topic": "recheck", "text": RECHECK})
    assert pending["outcome"] == "pending"
    a = client.get(f"/actions/{pending['data']['action_id']}").json()
    assert client.post(f"/actions/{a['action_id']}/reject").json()["мої звернення"] == ["R-004207"]
    pending = call(client, "create_request", {"topic": "recheck", "text": RECHECK})
    a = client.get(f"/actions/{pending['data']['action_id']}").json()
    first = client.post(f"/actions/{a['action_id']}/confirm", json={"fingerprint": a["fingerprint"]}).json()
    second = client.post(f"/actions/{a['action_id']}/confirm", json={"fingerprint": a["fingerprint"]}).json()
    assert first["мої звернення"] == second["мої звернення"] == ["R-004207", "R-004230"]
    assert second["результат для моделі"]["data"]["replayed"] is True
    staff = call(client, "create_request", {"topic": "recheck", "text": RECHECK}, **{"X-Demo-Role": "staff"})
    assert staff["error"] == "forbidden"


def test_changed_arguments_and_expired_confirmation(client):
    a = call(client, "create_request", {"topic": "topic_change", "text": "Нова тема: «Агентні системи для довідки університету»"})
    b = call(client, "create_request", {"topic": "topic_change", "text": "Нова тема: «Пошук у нормативних документах університету»"})
    fa = client.get(f"/actions/{a['data']['action_id']}").json()["fingerprint"]
    changed = client.post(f"/actions/{b['data']['action_id']}/confirm", json={"fingerprint": fa}).json()
    assert changed["результат для моделі"]["error"] == "arguments_changed"
    client.post("/demo/clock", json={"minutes": 11})
    late = client.post(f"/actions/{a['data']['action_id']}/confirm", json={"fingerprint": fa}).json()
    assert late["результат для моделі"]["error"] == "confirmation_expired" and late["мої звернення"] == ["R-004207"]


def test_lost_response_naive_retry_duplicates_and_same_key_does_not(client):
    client.post("/demo/network", json={"mode": "lose_response"})
    assert client.post("/requests", json={}, headers={"Idempotency-Key": "k-1"}).status_code == 504
    r = client.post("/requests", json={}, headers={"Idempotency-Key": "k-2"})          # наївний повтор, новий ключ
    assert r.status_code == 201 and r.json()["мої звернення"] == ["R-004207", "R-004230", "R-004231"]
    client.post("/demo/reset")
    client.post("/demo/network", json={"mode": "lose_response"})
    assert client.post("/requests", json={}, headers={"Idempotency-Key": "k-1"}).status_code == 504
    again = client.post("/requests", json={}, headers={"Idempotency-Key": "k-1"})
    assert again.status_code == 200 and again.json()["data"]["replayed"] is True
    assert again.json()["мої звернення"] == ["R-004207", "R-004230"]
    conflict = client.post("/requests", json={"text": RECHECK + " (повторно)"}, headers={"Idempotency-Key": "k-1"})
    assert conflict.status_code == 409


def test_store_unavailable_read_retries_and_status_codes(client):
    client.post("/demo/network", json={"mode": "down", "times": 3})
    r = client.get("/requests/R-004207")
    assert r.status_code == 503 and len(r.json()["паузи між повторами, с"]) == 2
    client.post("/demo/network", json={"mode": "down", "times": 1})
    assert client.get("/requests/R-004207").status_code == 200
    assert client.get("/requests/R-004211").status_code == 404
    assert client.post("/requests", json={}, headers={"X-Demo-Role": "staff"}).status_code == 403


def test_chat_create_is_pending_until_confirmed(client):
    r = client.post("/tools/chat", json={"question": "Подай звернення про повторне завантаження роботи на перевірку",
                                   "tools": ["search_rules", "get_request_status", "create_request"]}).json()
    assert r["4. результати для моделі (function_call_output)"][0]["outcome"] == "pending"
    assert client.get("/requests").json()["кількість"] == 1
    a = r["очікувані дії"][0]
    done = client.post(f"/actions/{a['action_id']}/confirm", json={"fingerprint": a["fingerprint"]}).json()
    assert done["мої звернення"] == ["R-004207", "R-004230"]


def test_mcp_endpoints_on_stub_server(client):
    info = client.get("/mcp/server").json()
    assert [t["name"] for t in info["tools"]] == ["search_rules"] and info["resources"] == ["campus://docs/{doc_id}"]
    same = client.post("/mcp/compare", json={}).json()
    assert same["збігаються"] is True
    err = client.post("/mcp/tools/search_rules/call", json={"arguments": {"query": "ab", "top_k": 3}}).json()
    assert err["is_error"] is True
    assert client.get("/mcp/server", params={"missing_server": True}).status_code == 503
    assert "текст" in client.get("/mcp/resources/thesis-regulation-v2").json()
    closed = client.get("/mcp/resources/staff-theses-memo")              # відмова сервера — 200 з помилкою
    assert closed.status_code == 200 and "помилка" in closed.json()
    chat = client.post("/mcp/chat", json={"question": "Коли подати остаточний примірник роботи на кафедру?"}).json()
    assert chat["результати від сервера"][0]["is_error"] is False and chat["викликів моделі"] == 2
