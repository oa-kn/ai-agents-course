"""Наскрізний продукт: уточнення, MCP, скасування, новий текст, згода й статус без введення ID."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from campus_rag import api, chat_api
from campus_rag.llm import ToolCall, ToolTurn
from campus_rag.mcp_session import close_connections


FIRST = "Я завантажив не той файл кваліфікаційної роботи. Чи можна подати його повторно?"
FOLLOWUP = "А які саме умови?"
DRAFT = "Прошу дозволити повторне завантаження правильної версії кваліфікаційної роботи."


@pytest.fixture
def client(index, reranker, memory):
    api._state.clear()
    chat_api._turns.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=lambda _: "так")
    api._state["mcp_stub"] = True
    captured = []

    def model(messages, tools, tool_choice):
        captured.append(messages)
        question = next(m["content"] for m in reversed(messages) if m.get("role") == "user")
        if tool_choice == "none":
            payload = json.loads(messages[-1]["output"])
            if payload.get("outcome") == "pending":
                return ToolTurn("Звернення підготовлено. Перевірте текст і натисніть «Підтвердити».", [])
            if payload.get("outcome") == "ok":
                return ToolTurn(json.dumps(payload["data"], ensure_ascii=False), [])
            return ToolTurn("Умови містяться у знайдених правилах НаУОА.", [])
        if question == "Так":
            return ToolTurn("Підтвердьте точний текст кнопкою на картці.", [])
        if question == FOLLOWUP:
            assert any(m.get("content") == FIRST for m in messages[:-1])
        if "статус" in question:
            previous = "\n".join(m.get("content", "") for m in messages[:-1])
            number = re.findall(r"R-\d{6}", previous)[-1]
            name, arguments = "get_request_status", {"request_id": number}
        elif "строки" in question:
            name, arguments = "compare_submission_rules", {}
        elif "Підготуй" in question:
            if "Уточнення" in question:
                context = "\n".join(m.get("content", "") for m in messages[:-1])
                assert DRAFT in context and '"state": "rejected"' in context
            name, arguments = "create_request", {"topic": "recheck", "text": DRAFT + (" Правильний файл готовий до надання." if "Уточнення" in question else "")}
        else:
            name, arguments = "search_rules", {"query": "Умови повторного завантаження кваліфікаційної роботи на перевірку", "top_k": 3}
        return ToolTurn("", [ToolCall("call-product", name, json.dumps(arguments, ensure_ascii=False))])

    api._state["tool_chat"] = model
    test_client = TestClient(api.app)
    test_client.captured = captured
    yield test_client
    close_connections()
    api._state.clear()


def say(client, message, *, sid="product", student="S-1077", role="student", source="mcp"):
    response = client.post("/chat/sync", headers={"X-Demo-Student": student, "X-Demo-Role": role},
                           json={"session_id": sid, "message": message,
                                 "config": {"version": "v10", "tool_source": source}})
    assert response.status_code == 200
    result = response.json()
    assert result["status"] != "error", result
    return result


def decide(client, action, decision, *, faults=()):
    return client.post(f"/chat/actions/{action['action_id']}",
                       json={"session_id": "product", "decision": decision,
                             "fingerprint": action["fingerprint"], "faults": list(faults)}).json()


@pytest.mark.parametrize("web_available", [True, False])
def test_combined_question_keeps_local_rag_and_calls_web_mcp(client, monkeypatch, web_available):
    from campus_rag import university_web

    source = university_web.PAGES["regulations"][1]
    checked = []

    def read_page(key):
        checked.append(key)
        if not web_available:
            raise OSError("Сайт недоступний")
        title, url = university_web.PAGES[key]
        lines = ["Положення про запобігання академічному плагіату"] if key == "regulations" else []
        return title, url, lines

    def model(messages, tools, choice):
        if choice == "auto":
            assert {"search_rules", "search_university_website"} <= {tool["name"] for tool in tools}
            return ToolTurn("", [
                ToolCall("call-local", "search_rules", '{"query":"Перевірка кваліфікаційної роботи","top_k":3}'),
                ToolCall("call-web", "search_university_website", '{"query":"запобігання академічному плагіату"}'),
            ])
        outputs = {item["call_id"]: json.loads(item["output"])
                   for item in messages if item.get("type") == "function_call_output"}
        assert not outputs["call-local"]["is_error"]
        if web_available:
            assert outputs["call-web"]["data"]["fragments"][0]["url"] == source
        else:
            assert outputs["call-web"]["error"] == "web_unavailable"
        return ToolTurn("Локальне правило перевірено.", [])

    monkeypatch.setattr(university_web, "_read_page", read_page)
    api._state["tool_chat"] = model
    result = say(client, "Що в довідці й на сайті НаУОА сказано про перевірку на плагіат?")
    stages = {event["stage"]: event for event in result["trace"]}
    assert "mcp.call" in stages
    assert stages["web.search"]["kind"] == ("process" if web_available else "fail")
    assert sorted(checked) == sorted(university_web.PAGES)


def test_whole_dialogue_uses_one_chat_and_no_user_supplied_request_number(client):
    first = say(client, FIRST)
    follow = say(client, FOLLOWUP)
    assert first["pipeline"] == follow["pipeline"] == "v10-mcp"
    assert next(e for e in first["trace"] if e["stage"] == "mcp.start")["output"]["reused"] is False
    assert next(e for e in follow["trace"] if e["stage"] == "mcp.start")["output"]["reused"] is True
    assert next(e for e in follow["trace"] if e["stage"] == "memory.load")["output"]["messages"] == 2

    pending = say(client, "Підготуй звернення про повторне завантаження")
    assert pending["status"] == "pending"
    assert any(e["stage"] == "tool.create_request" for e in pending["trace"])
    assert not any(e["stage"] == "mcp.call" for e in pending["trace"])
    old = pending["answer"]["actions"][0]
    rejected = decide(client, old, "reject")
    assert rejected["status"] == "rejected"

    revised = say(client, "Підготуй новий текст. Уточнення: остаточний файл уже готовий")
    action = revised["answer"]["actions"][0]
    assert action["fingerprint"] != old["fingerprint"]
    before = client.get("/requests").json()["кількість"]
    say(client, "Так")
    assert client.get("/requests").json()["кількість"] == before
    created = decide(client, action, "confirm", faults=["lose_response"])
    assert created["status"] == "created"
    attempts = [e for e in created["trace"] if e["stage"] in {"store.attempt", "store.retry"}]
    assert len(attempts) == 2
    assert len({e["input"]["idempotency_key"] for e in attempts}) == 1
    assert client.get("/requests").json()["кількість"] == before + 1

    status = say(client, "Який статус мого останнього звернення?")
    result = next(e for e in status["trace"] if e["stage"] == "tool.get_request_status")["output"]["result"]
    assert result["outcome"] == "ok" and result["data"]["request_id"] in created["my_requests"]
    again = decide(client, action, "confirm")
    assert again["status"] == "created" and client.get("/requests").json()["кількість"] == before + 1
    history = client.get("/chat/product").json()
    states = {card["action_id"]: card["state"] for turn in history["turns"]
              for card in turn.get("answer", {}).get("actions", [])}
    assert states[old["action_id"]] == "rejected" and states[action["action_id"]] == "confirmed"


@pytest.mark.parametrize("source", ["direct", "mcp"])
def test_context_isolated_by_student_role_and_conversation(client, source):
    say(client, FIRST, source=source)
    for options in ({"student": "S-2040"}, {"role": "staff"}, {"sid": "another"}):
        before = len(client.captured)
        say(client, "Привіт", source=source, **options)
        messages = client.captured[before]
        assert not any(m.get("content") == FIRST for m in messages)
    own = client.get("/chat/product").json()
    other = client.get("/chat/product", headers={"X-Demo-Student": "S-2040"}).json()
    assert any(m["content"] == FIRST for m in own["messages"])
    assert not any(m["content"] == FIRST for m in other["messages"])


def test_default_ui_profile_is_one_product_chat(client):
    config = client.get("/chat/config").json()
    assert config["default_version"] == "v10" and config["default_tool_source"] == "mcp"
    page = client.get("/ui").text
    assert 'id="technical-settings"' in page and 'id="technical-tools"' in page
    assert 'id="technical-tools" open' not in page


def test_filesystem_comparison_is_selected_in_same_dialogue(client, monkeypatch):
    from campus_rag import external_mcp

    async def compare(*, trace):
        trace("mcp.list", "Лише читання", {"allowed": ["read_text_file", "list_directory"]})
        trace("mcp.call", "Прочитані редакції", {"files": ["previous.json", "current.json"]})
        return {"changes": [{"field": "submission_days", "before": 10, "after": 8}]}

    monkeypatch.setattr(external_mcp, "inspect_files", compare)
    say(client, FIRST)
    result = say(client, "А строки подання роботи змінилися у нових правилах?")
    assert any(e["stage"] == "files.call" for e in result["trace"])
    assert '"previous_is_synthetic": true' in result["answer"]["answer"]
    assert result["pipeline"] == "v10-mcp"


def test_filesystem_helper_rejects_model_supplied_paths(client, monkeypatch):
    from campus_rag import external_mcp

    async def forbidden(**kwargs):
        raise AssertionError("Не можна читати файли після недопустимих аргументів")

    monkeypatch.setattr(external_mcp, "inspect_files", forbidden)

    def model(messages, tools, tool_choice):
        if tool_choice == "none":
            return ToolTurn(messages[-1]["output"], [])
        return ToolTurn("", [ToolCall("bad-path", "compare_submission_rules", '{"path":"outside.json"}')])

    api._state["tool_chat"] = model
    result = say(client, "Порівняй редакції")
    assert json.loads(result["answer"]["answer"])["error"] == "invalid_arguments"
    assert not any(e["stage"] == "files.start" for e in result["trace"])


def test_chat_and_diagnostics_share_one_heavy_server_budget(client):
    from campus_rag import mcp_session

    say(client, FIRST)
    student = next(iter(mcp_session._connections.values()))
    assert client.get("/mcp/server").status_code == 200
    assert not student.thread.is_alive() and not mcp_session._connections
    say(client, FIRST)
    student = next(iter(mcp_session._connections.values()))
    say(client, FIRST, role="staff")
    assert not student.thread.is_alive() and len(mcp_session._connections) == 1
    assert next(iter(mcp_session._connections))[0] == "staff"
