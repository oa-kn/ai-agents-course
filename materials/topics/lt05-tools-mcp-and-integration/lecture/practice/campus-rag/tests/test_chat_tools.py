"""Тема 5 у технічному чаті: v10 (інструменти, MCP) і підтвердження дій — на заглушках, без моделей і мережі.

Модель з tools підміняє та сама заглушка, що й у test_tools_api.py; сервер MCP запускається підпроцесом
на заглушках (mcp_stub). Перевіряємо порядок етапів, рівні перевірки, збіг із /tools/chat і стан сховища.
"""

import pytest
from fastapi.testclient import TestClient

from campus_rag import api
from campus_rag.llm import MissingAPIKeyError

from test_tools_api import fake_tool_llm

V10 = {"version": "v10"}


@pytest.fixture
def client(index, reranker, memory):
    api._state.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=lambda m: "так")
    api._state["tool_chat"] = fake_tool_llm
    api._state["mcp_stub"] = True
    yield TestClient(api.app)
    from campus_rag.mcp_session import close_connections
    close_connections()
    api._state.clear()


def turn(client, message, config=None, **headers):
    body = {"session_id": "t5", "message": message, "config": {**V10, **(config or {})}}
    return client.post("/chat/sync", json=body, headers=headers).json()


def stages(result):
    return [e["stage"] for e in result["trace"]]


def test_config_lists_v10_pipelines_and_faults(client):
    cfg = client.get("/chat/config").json()
    assert [v["id"] for v in cfg["versions"]] == ["v9", "v10"]
    assert set(cfg["pipelines"]) == {"v9", "v10", "v10-mcp", "action", "manual"} and cfg["pipeline"] == cfg["pipelines"]["v9"]
    assert {"store_down", "lose_response", "confirm_expired", "mcp_missing_server"} <= {f["id"] for f in cfg["faults"]}
    assert all(f["short"] and f["versions"] for f in cfg["faults"])


def test_manual_replay_and_retry_use_real_handlers(client):
    def manual(operation, **fields):
        body = {"config": V10, "manual": {"operation": operation, **fields}}
        return client.post("/chat/sync", json=body).json()

    replay = manual("replay", arguments='[{"call_id":"a","name":"delete_request","arguments":{}},'
                    '{"call_id":"b","name":"get_request_status","arguments":{"request_id":"R-004211"}}]')
    assert replay["model_calls"] == 0
    assert [(t["call_id"], t["error"]) for t in replay["answer"]["tools"]] == [
        ("a", "unknown_tool"), ("b", "not_found"),
    ]

    for operation, codes, size in [("naive_retry", [504, 201], 3), ("key_conflict", [201, 409], 2)]:
        manual("reset")
        result = manual(operation)
        attempts = [e for e in result["trace"] if e["stage"].startswith("store.")]
        assert [e["output"]["http_status"] for e in attempts] == codes
        keys = {e["input"]["idempotency_key"] for e in attempts}
        assert len(keys) == (2 if operation == "naive_retry" else 1)
        assert len(result["trace"][-1]["output"]["my_requests"]) == size


def test_direct_exchange_has_every_stage_and_matches_tools_chat(client):
    r = turn(client, "Коли подати остаточний примірник роботи на кафедру?")
    assert stages(r) == ["request", "memory.load", "tools.describe", "model.propose", "tool.check", "tool.search_rules",
                         "tool.result", "model.answer", "memory.save", "final"]
    assert r["status"] == "answered" and r["model_calls"] == 2 and r["pipeline"] == "v10"
    same = client.post("/tools/chat", json={"question": "Коли подати остаточний примірник роботи на кафедру?",
                                            "tools": ["search_rules", "get_request_status", "create_request"]}).json()
    by_stage = {e["stage"]: e for e in r["trace"]}
    assert by_stage["model.propose"]["output"]["function_call"][0]["name"] == \
        same["2. пропозиції моделі (function_call)"][0]["name"]
    chat_ids = [f["chunk_id"] for f in by_stage["tool.search_rules"]["output"]["result"]["data"]]
    api_ids = [f["chunk_id"] for f in same["4. результати для моделі (function_call_output)"][0]["data"]]
    assert chat_ids == api_ids
    assert by_stage["tool.result"]["output"]["items"][0]["call_id"] == "c1"


def test_foreign_request_is_stopped_at_the_right_level(client):
    r = turn(client, "Що з моїм зверненням R-004207?", **{"X-Demo-Student": "S-2040"})
    check = next(e for e in r["trace"] if e["stage"] == "tool.check")
    assert check["kind"] == "fail" and check["output"]["level"] == "right"
    result = next(e for e in r["trace"] if e["stage"] == "tool.result")["output"]["items"][0]["output"]
    assert result["error"] == "not_found"                                  # модель не дізнається, що запис є


def test_stop_after_proposal_executes_nothing(client):
    r = turn(client, "Коли подати остаточний примірник роботи на кафедру?", {"faults": ["stop_after_proposal"]})
    assert r["status"] == "proposal" and r["model_calls"] == 1
    assert "tool.check" not in stages(r) and "tool.search_rules" not in stages(r)


def test_create_is_pending_then_confirm_twice_is_one_request(client):
    r = turn(client, "Подай звернення про повторне завантаження роботи на перевірку")
    assert r["status"] == "pending" and "action.pending" in stages(r)
    action = r["answer"]["actions"][0]
    assert client.get("/requests").json()["кількість"] == 1                  # пропозиція нічого не створила
    body = {"session_id": "t5", "decision": "confirm", "fingerprint": action["fingerprint"]}
    denied = client.post(f"/chat/actions/{action['action_id']}", json=body,
                         headers={"X-Demo-Role": "staff"}).json()
    assert denied["status"] == "failed" and "forbidden" in denied["reason"]
    assert "store.attempt" not in stages(denied)
    first = client.post(f"/chat/actions/{action['action_id']}", json=body).json()
    second = client.post(f"/chat/actions/{action['action_id']}", json=body).json()
    assert first["status"] == second["status"] == "created" and first["model_calls"] == 0
    assert first["my_requests"] == second["my_requests"] == ["R-004207", "R-004230"]
    assert second["trace"][-2]["output"]["result"]["data"]["replayed"] is True


def test_reject_expired_changed_and_lost_response(client):
    action = turn(client, "Подай звернення про повторне завантаження роботи на перевірку")["answer"]["actions"][0]
    url, fp = f"/chat/actions/{action['action_id']}", action["fingerprint"]
    changed = client.post(url, json={"decision": "confirm", "fingerprint": fp, "faults": ["changed_arguments"]}).json()
    expired = client.post(url, json={"decision": "confirm", "fingerprint": fp, "faults": ["confirm_expired"]}).json()
    assert (changed["status"], expired["status"]) == ("failed", "failed")
    assert "arguments_changed" in changed["reason"] and "confirmation_expired" in expired["reason"]
    lost = client.post(url, json={"decision": "confirm", "fingerprint": fp, "faults": ["lose_response"]}).json()
    assert lost["status"] == "created" and lost["my_requests"] == ["R-004207", "R-004230"]
    store = [e for e in lost["trace"] if e["stage"].startswith("store.")]
    assert [(e["stage"], e["kind"]) for e in store] == [("store.attempt", "warning"), ("store.retry", "decision")]
    other = turn(client, "Подай звернення про повторне завантаження роботи на перевірку")["answer"]["actions"][0]
    rejected = client.post(f"/chat/actions/{other['action_id']}", json={"decision": "reject"}).json()
    assert rejected["status"] == "rejected" and rejected["my_requests"] == ["R-004207", "R-004230"]


def test_store_down_during_status_read_is_honest_and_does_not_leak(client):
    r = turn(client, "Що з моїм зверненням R-004207?", {"faults": ["store_down"]})
    exec_ = next(e for e in r["trace"] if e["stage"] == "tool.get_request_status")
    assert exec_["kind"] == "fail" and exec_["output"]["result"]["error"] == "unavailable"
    assert len(exec_["output"]["network"]) == 3 and len(exec_["output"]["pauses_s"]) == 2
    again = turn(client, "Що з моїм зверненням R-004207?")                      # збій не переходить у наступний запит
    assert next(e for e in again["trace"] if e["stage"] == "tool.get_request_status")["kind"] == "process"


def test_mcp_path_on_stub_server(client):
    r = turn(client, "Коли подати остаточний примірник роботи на кафедру?", {"tool_source": "mcp"})
    assert stages(r) == ["request", "memory.load", "mcp.start", "mcp.list", "model.propose", "mcp.check", "mcp.call",
                         "tool.result", "model.answer", "memory.save", "final"]
    assert r["pipeline"] == "v10-mcp" and r["model_calls"] == 2 and r["status"] == "answered"
    listed = next(e for e in r["trace"] if e["stage"] == "mcp.list")["output"]
    assert set(listed["shown_to_model"]) == {"search_rules", "get_request_status", "create_request",
                                             "compare_submission_rules"}
    assert [tool["name"] for tool in listed["server_tools"]] == ["search_rules"]
    call = next(e for e in r["trace"] if e["stage"] == "mcp.call")["output"]
    direct = client.post("/mcp/compare", json={"query": "строк подання роботи"}).json()["прямий виклик"]
    assert call["is_error"] is False and call["chunk_id"] == direct


def test_missing_mcp_server_and_missing_key_are_cards_not_500(client):
    r = turn(client, "Коли подати остаточний примірник роботи на кафедру?", {"tool_source": "mcp", "faults": ["mcp_missing_server"]})
    assert r["status"] == "error" and r["model_calls"] == 0
    assert next(e for e in r["trace"] if e["stage"] == "mcp.start")["kind"] == "fail"

    def no_key(*_):
        raise MissingAPIKeyError("Немає OPENAI_API_KEY у файлі .env")
    api._state["tool_chat"] = no_key
    r = turn(client, "Коли подати остаточний примірник роботи на кафедру?")
    assert r["status"] == "error" and "Немає OPENAI_API_KEY" in r["reason"]
    assert next(e for e in r["trace"] if e["stage"] == "model.propose")["kind"] == "fail"
    assert client.post("/tools/chat", json={"question": "Коли подати роботу?"}).status_code == 503


def test_v9_ignores_theme5_faults(client):
    body = {"session_id": "t9", "message": "zzz qqq", "config": {"version": "v9", "faults": ["store_down"]}}
    r = client.post("/chat/sync", json=body).json()
    assert r["pipeline"] == "v9" and r["status"] == "no_answer"
