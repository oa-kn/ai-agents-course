"""Результат 1. Явний стан і журнал перебігу: дві функції змінюють стан, кожна подія — рядок журналу."""

import json

import pytest

from reika_agent.agent import AgentState, Budget, model_step, new_state, run_agent, tool_step
from reika_agent.llm import ScriptedLLM, ToolTurn, proposal


def a(**kw):
    return json.dumps(kw, ensure_ascii=False)


def test_finish_records_status_reason_and_stop_row():
    state = new_state("мета")
    state.finish("answered", "готово")
    assert (state.status, state.reason, state.done) == ("answered", "готово", True)
    assert state.trace[-1] == {"step": 0, "event": "stop", "detail": "готово", "outcome": "answered"}


def test_finish_rejects_unknown_status():
    with pytest.raises(ValueError):
        new_state("мета").finish("done", "так не можна")


def test_model_step_counts_and_records_proposals(descs):
    state = new_state("мета")
    llm = ScriptedLLM([proposal("c1", "get_my_ticket", a(ticket_id="T-7001"), prompt_tokens=100, completion_tokens=20)])
    model_step(state, llm, descs, Budget())
    assert state.steps == 1 and state.tokens == 120 and state.status == "running"
    assert state.proposed == [{"id": "c1", "name": "get_my_ticket", "arguments": a(ticket_id="T-7001")}]
    assert state.messages[-1]["role"] == "assistant" and state.messages[-1]["tool_calls"][0]["id"] == "c1"
    assert state.trace[-1]["event"] == "model"


def test_model_step_text_answer_ends_in_answered(descs):
    state = new_state("Привіт")
    model_step(state, ScriptedLLM([ToolTurn(text="Вітаю!")]), descs, Budget())
    assert state.status == "answered" and state.answer == "Вітаю!" and state.steps == 1


def test_tool_step_executes_and_returns_result_with_same_id(tools, irina, descs):
    state = new_state("мета")
    model_step(state, ScriptedLLM([proposal("c7", "get_my_ticket", a(ticket_id="T-7001"))]), descs, Budget())
    tool_step(state, tools, irina, Budget())
    assert state.tool_calls == 1 and state.proposed == []
    assert state.messages[-1]["role"] == "tool" and state.messages[-1]["tool_call_id"] == "c7"
    assert '"train": "743"' in state.messages[-1]["content"]
    assert state.trace[-1]["event"] == "tool" and state.trace[-1]["outcome"] == "ok"


def test_trace_explains_whole_run(tools, irina, descs):
    llm = ScriptedLLM([proposal("c1", "get_my_ticket", a(ticket_id="T-7001")),
                       proposal("c2", "search_tariff_rules", a(query="строк обміну квитка", top_k=1))],
                      final_text="Обмін можливий не пізніше ніж за 6 годин.")
    state = run_agent("Чи можна обміняти T-7001?", irina, tools, descs, llm)
    assert [r["event"] for r in state.trace] == ["model", "tool", "model", "tool", "model", "stop"]
    assert state.status == "answered" and state.steps == 3 and state.tool_calls == 2
    assert AgentState.from_dict(state.to_dict()) == state
