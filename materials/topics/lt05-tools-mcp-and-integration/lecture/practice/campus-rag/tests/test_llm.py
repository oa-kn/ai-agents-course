"""Маршрут моделі генерації: провайдер і модель з .env, виклик через Responses API. Мережа не потрібна."""

import json
from types import SimpleNamespace

import pytest

import campus_rag.llm as llm

def test_reasoning_items_survive_the_tool_exchange(env, monkeypatch):
    from campus_rag.tool_calling import answer_with_tools
    from campus_rag.tools import Session, ToolResult

    env.setenv("LLM_PROVIDER", "openai")
    reasoning = {"type": "reasoning", "id": "rs_test", "summary": [], "encrypted_content": "opaque"}
    proposal = {"type": "function_call", "call_id": "call_test", "name": "lookup", "arguments": "{}"}
    output = [SimpleNamespace(**item, model_dump=lambda item=item, **_: item)
              for item in (reasoning, proposal)]

    def create(route, messages, params, retries):
        assert params["store"] is False
        assert params["include"] == ["reasoning.encrypted_content"]
        if params["tool_choice"] == "none":
            assert messages[2:4] == [reasoning, proposal]
            assert messages[4]["type"] == "function_call_output"
            assert messages[4]["call_id"] == proposal["call_id"]
            return SimpleNamespace(output_text="Готово", output=[]), 0.0, 0
        return SimpleNamespace(output_text="", output=output), 0.0, 0

    monkeypatch.setattr(llm, "_create", create)
    exchange = answer_with_tools("Пошук", Session("S-1077", "student"),
                                 {"lookup": lambda raw, session: ToolResult.ok({})}, [], llm.chat_tools)
    assert exchange.answer == "Готово"


ENV_NAMES = ("LLM_PROVIDER", "OPENROUTER_MODEL", "OPENAI_MODEL", "OPENAI_REASONING_EFFORT", llm.LOG_ENV)


@pytest.fixture
def env(monkeypatch):
    """Чисте середовище: справжній .env не читаємо, змінні маршруту прибираємо."""
    monkeypatch.setattr(llm, "load_env", lambda: None)
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    return monkeypatch


def test_openai_route_is_default(env):
    env.delenv("LLM_PROVIDER")
    r = llm.route()
    assert (r.provider, r.model, r.key_name) == ("openai", llm.DEFAULT_OPENAI_MODEL, "OPENAI_API_KEY")
    assert r.reasoning_effort == "none"


@pytest.mark.parametrize("value", ["", "   ", "впишіть-ключ-openai", "your-api-key"])
def test_missing_or_placeholder_key_explained(env, value):
    env.setenv("OPENAI_API_KEY", value)
    env.setenv("LLM_PROVIDER", "openai")
    llm._client.cache_clear()
    assert not llm.has_key()
    with pytest.raises(RuntimeError, match="Немає OPENAI_API_KEY"):
        llm.get_client()

def test_openai_route_from_env(env):
    env.setenv("LLM_PROVIDER", "OpenAI ")
    r = llm.route()
    assert (r.provider, r.base_url, r.model, r.reasoning_effort) == (
        "openai", llm.OPENAI_BASE_URL, "gpt-6.1-terra", "none")
    assert llm.api_key() == "test-openai"


def test_models_and_effort_come_from_env(env):
    env.setenv("OPENROUTER_MODEL", "some/free-model:free")
    assert llm.model_name() == "some/free-model:free"
    env.setenv("LLM_PROVIDER", "openai")
    env.setenv("OPENAI_MODEL", "gpt-6.1-sol")
    env.setenv("OPENAI_REASONING_EFFORT", "low")
    r = llm.route()
    assert (r.model, r.reasoning_effort) == ("gpt-6.1-sol", "low")
    assert "gpt-6.1-sol" in r.describe() and "Responses API" in r.describe()


def test_unknown_provider_is_explained(env):
    env.setenv("LLM_PROVIDER", "anthropic")
    with pytest.raises(ValueError, match="openrouter або openai"):
        llm.route()


def test_temperature_only_without_reasoning(env):
    msgs = [{"role": "user", "content": "так?"}]
    p = llm.request_params(llm.route(), msgs, 0)
    assert p == {"model": llm.DEFAULT_OPENROUTER_MODEL, "input": msgs, "store": False, "temperature": 0}
    env.setenv("LLM_PROVIDER", "openai")
    p = llm.request_params(llm.route(), msgs, 0)
    assert p["reasoning"] == {"effort": "none"} and p["temperature"] == 0
    env.setenv("OPENAI_REASONING_EFFORT", "medium")
    p = llm.request_params(llm.route(), msgs, 0)
    assert p["reasoning"] == {"effort": "medium"} and "temperature" not in p


def test_missing_key_is_reported_without_value(env):
    env.delenv("OPENROUTER_API_KEY")
    assert llm.has_key() is False


def test_chat_reads_responses_output_and_writes_log(env, tmp_path):
    log = tmp_path / "llm-calls.jsonl"
    env.setenv(llm.LOG_ENV, str(log))
    sent = {}

    def create(**params):
        sent.update(params)
        return SimpleNamespace(output_text="так", status="completed", model="served/model",
                               usage=SimpleNamespace(input_tokens=12, output_tokens=1))

    fake = SimpleNamespace(responses=SimpleNamespace(create=create))
    env.setattr(llm, "_client", lambda base_url, key_name: fake)
    result = llm.chat([{"role": "system", "content": "Будь стислим"}, {"role": "user", "content": "Так?"}])
    assert (result.text, result.prompt_tokens, result.completion_tokens, result.model) == ("так", 12, 1, "served/model")
    assert sent["input"][0]["role"] == "system" and sent["store"] is False
    row = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert row["provider"] == "openrouter" and row["output"] == "так" and row["input_tokens"] == 12
    assert "test-openrouter" not in log.read_text(encoding="utf-8")       # ключ у журнал не потрапляє
