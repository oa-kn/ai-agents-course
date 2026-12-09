"""Тема 7: модель через LangChain — переклад історії й фактичний HTTP-пакет без мережі (явний none не губиться)."""

import json

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

from campus_rag import lc_model, llm


def test_history_round_trip():
    history = [{"role": "system", "content": "Ти — агент."}, {"role": "user", "content": "Зміни тему"},
               {"type": "function_call", "call_id": "c1", "name": "list_my_requests", "arguments": "{}"},
               {"type": "function_call", "call_id": "c2", "name": "search_rules",
                "arguments": json.dumps({"query": "зміна теми", "top_k": 1}, ensure_ascii=False)},
               {"type": "function_call_output", "call_id": "c1", "output": "[]"},
               {"type": "function_call_output", "call_id": "c2", "output": "[]"}]
    messages = lc_model.to_langchain(history)
    assert [type(m) for m in messages] == [SystemMessage, HumanMessage, AIMessage, ToolMessage, ToolMessage]
    assert [c["name"] for c in messages[2].tool_calls] == ["list_my_requests", "search_rules"]
    turn = lc_model.from_langchain(AIMessage(content="", tool_calls=[
        {"name": "create_request", "args": {"topic": "topic_change", "text": "Нова тема роботи"}, "id": "c3"}]))
    assert turn.tool_calls[0].name == "create_request"
    assert json.loads(turn.tool_calls[0].arguments)["topic"] == "topic_change"


def test_tool_spec_for_bind_tools():
    from campus_rag.security import secure_tool_descriptions

    spec = lc_model.chat_tool_spec(secure_tool_descriptions(["send_message"])[0])
    assert spec["type"] == "function" and spec["function"]["name"] == "send_message"
    assert spec["function"]["parameters"]["additionalProperties"] is False


@pytest.mark.parametrize("effort", ["none", "low"])
def test_reasoning_effort_reaches_responses_request(monkeypatch, effort):
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        assert request.url.path == "/v1/responses"
        return httpx.Response(200, json={
            "id": "resp_test", "object": "response", "created_at": 0, "status": "completed",
            "model": "gpt-6.1-terra", "output": [{"id": "msg_test", "type": "message",
                "role": "assistant", "status": "completed", "content": [
                    {"type": "output_text", "text": "Готово", "annotations": []}]}],
            "usage": {"input_tokens": 2, "output_tokens": 1, "total_tokens": 3}})

    monkeypatch.setattr(llm, "route", lambda: llm.Route(
        "openai", "https://api.openai.com/v1", "gpt-6.1-terra", "TEST_KEY", effort))
    monkeypatch.setattr(llm, "api_key", lambda: "sk-test-placeholder")
    monkeypatch.setattr(llm, "has_key", lambda: True)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr("langchain_openai.ChatOpenAI", lambda **kw: ChatOpenAI(http_client=client, **kw))
        result = lc_model.LangChainLLM()([{"role": "user", "content": "Привіт"}], [])
    assert result.text == "Готово"
    assert len(sent) == 1 and sent[0]["reasoning"]["effort"] == effort
    assert sent[0]["store"] is False
    if effort == "none":
        assert sent[0]["temperature"] == 0
    else:
        assert "temperature" not in sent[0]
