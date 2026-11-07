"""Результат 2. Бюджети кроків, викликів, token і часу; кінцеві стани; зупинка перед обміном."""

import json

from reika_agent.agent import Budget, budget_stop, new_state, run_agent
from reika_agent.llm import ScriptedLLM, ToolTurn, proposal
from reika_agent.scenarios import TickingClock


def a(**kw):
    return json.dumps(kw, ensure_ascii=False)


def searching(n):
    return proposal(f"c{n}", "search_tariff_rules", a(query=f"обмін квитка {n}", top_k=1))


def test_budget_stop_names_each_budget():
    clock = TickingClock(0)
    state = new_state("мета", clock)
    assert budget_stop(state, Budget(), clock) is None
    state.steps = 6
    assert budget_stop(state, Budget(), clock) == "кроків моделі 6 з 6"
    state.steps, state.tool_calls = 0, 8
    assert budget_stop(state, Budget(), clock) == "викликів інструментів 8 з 8"
    state.tool_calls, state.tokens = 0, 20_000
    assert budget_stop(state, Budget(), clock) == "token 20000 з 20000"
    state.tokens, clock.now = 0, 121
    assert budget_stop(state, Budget(), clock).startswith("час 121 с")


def test_step_budget_stops_model_that_never_answers(tools, irina, descs):
    llm = ScriptedLLM([], then=searching)
    state = run_agent("Правила обміну?", irina, tools, descs, llm, Budget(max_steps=4))
    assert state.status == "budget_exhausted" and state.steps == 4 and llm.calls == 4
    assert state.trace[-1]["detail"] == "кроків моделі 4 з 4"


def test_token_budget_uses_usage(tools, irina, descs):
    llm = ScriptedLLM([], then=lambda n: proposal(f"c{n}", "search_tariff_rules", a(query=f"обмін {n}", top_k=1),
                                                  prompt_tokens=1000, completion_tokens=0))
    state = run_agent("Правила?", irina, tools, descs, llm, Budget(max_tokens=2500))
    assert state.status == "budget_exhausted" and state.steps == 3 and state.tokens == 3000


def test_time_budget(tools, irina, descs):
    clock = TickingClock(50)
    state = run_agent("Правила?", irina, tools, descs, clock.wrap(ScriptedLLM([], then=searching)),
                      Budget(max_seconds=120), clock=clock)
    assert state.status == "budget_exhausted" and state.steps == 3 and state.reason.startswith("час")


def test_tool_call_budget_inside_one_turn(tools, irina, descs):
    turn = ToolTurn(tool_calls=[searching(1).tool_calls[0], searching(2).tool_calls[0], searching(3).tool_calls[0]])
    state = run_agent("Правила?", irina, tools, descs, ScriptedLLM([turn]), Budget(max_tool_calls=2))
    assert state.status == "budget_exhausted" and state.tool_calls == 2


def test_prepare_exchange_stops_agent_before_any_change(backend, tools, irina, descs):
    llm = ScriptedLLM([proposal("c1", "prepare_exchange", a(ticket_id="T-7001", train="63", date="2026-11-14")),
                       proposal("c2", "prepare_exchange", a(ticket_id="T-7001", train="743", date="2026-11-15"))])
    state = run_agent("Обміняйте T-7001 на вечірній", irina, tools, descs, llm)
    assert state.status == "awaiting_confirmation" and state.pending_action["train"] == "63"
    assert llm.calls == 1 and backend.exchanges == []


def test_pending_skips_other_calls_of_same_turn(backend, tools, irina, descs):
    turn = ToolTurn(tool_calls=[
        proposal("c1", "prepare_exchange", a(ticket_id="T-7001", train="63", date="2026-11-14")).tool_calls[0],
        proposal("c2", "get_my_ticket", a(ticket_id="T-7003")).tool_calls[0]])
    state = run_agent("Обміняйте", irina, tools, descs, ScriptedLLM([turn]))
    assert state.status == "awaiting_confirmation" and state.tool_calls == 1
    assert state.trace[-1]["outcome"] == "skipped"


def test_model_failure_is_failed_state(tools, irina, descs):
    def broken(messages, tools_, tool_choice="auto"):
        raise TimeoutError("модель не відповіла")
    state = run_agent("мета", irina, tools, descs, broken)
    assert state.status == "failed" and "TimeoutError" in state.reason and state.steps == 0
