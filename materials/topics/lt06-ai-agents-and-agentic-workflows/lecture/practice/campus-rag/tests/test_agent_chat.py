from fastapi.testclient import TestClient

from campus_rag import agent_chat, api
from campus_rag.agent import ScriptedLLM, proposal


def test_agent_prepares_action_in_same_chat(monkeypatch, index, reranker, memory, tmp_path):
    monkeypatch.setenv("CAMPUS_SOURCE_INDEX_ROOT", str(tmp_path))
    monkeypatch.setenv("CAMPUS_SOURCE_SCOPE", "university")
    monkeypatch.setattr(api, "_state", {})
    api.init(index=index, reranker=reranker, memory=memory, chat=lambda _: "так")
    turn = proposal("create_request", {"topic": "certificate", "text": "Прошу надати довідку"}, "call_1")
    monkeypatch.setattr(agent_chat, "chat_tools", ScriptedLLM([turn]))
    client = TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    req = {"session_id": "topic6-test", "message": "/агент Підготуй звернення про довідку"}
    response = client.post("/chat/sync", json=req)
    assert response.status_code == 200
    result = response.json()
    assert result["pipeline"] == "agent" and result["status"] == "pending"
    assert any(e["stage"] == "agent.stop" for e in result["trace"])
    action = result["answer"]["actions"][0]
    decision = {"session_id": req["session_id"], "decision": "confirm", "fingerprint": action["fingerprint"]}
    confirmed = client.post(f"/chat/actions/{action['action_id']}", json=decision)
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "created"
    history = client.get(f"/chat/{req['session_id']}").json()
    assert [t["status"] for t in history["turns"]] == ["pending", "created"]


def test_web_agent_has_four_tools_and_reports_checked_facts():
    assert agent_chat.REQUEST_TOOLS == ["list_my_requests", "search_rules", "get_request_status", "create_request"]
    messages = [
        {"type": "function_call_output", "call_id": "c1",
         "output": '{"outcome": "ok", "data": [{"request_id": "R-120001", "topic": "certificate", "status": "received"}]}'},
        {"type": "function_call_output", "call_id": "c2", "output": '{"outcome": "pending", "data": {"action_id": "A-001"}}'},
    ]
    answer = agent_chat.pending_answer(messages)
    assert "R-120001 (received)" in answer and "не подано" in answer
