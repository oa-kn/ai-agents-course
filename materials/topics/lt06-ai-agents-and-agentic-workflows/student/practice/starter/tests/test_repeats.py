"""Результат 3. Виявлення повторних викликів і помилки вибору інструмента як результат."""

import json

from reika_agent.agent import Budget, canonical_args, run_agent, signature
from reika_agent.llm import ScriptedLLM, proposal
from reika_agent.results import ToolResult


def a(**kw):
    return json.dumps(kw, ensure_ascii=False)


SEARCH = a(from_station="Київ", to_station="Львів", date="2026-11-14")


def test_canonical_args_ignores_order_and_spaces():
    assert canonical_args('{"b": 1, "a": "Львів"}') == canonical_args('{"a":"Львів","b":1}') == '{"a":"Львів","b":1}'
    assert canonical_args("  не JSON  ") == "не JSON"


def test_signature_depends_on_result():
    ok, unk = ToolResult.ok([1]), ToolResult.unknown("timeout", "—")
    assert signature("find_trains", SEARCH, ok) == signature("find_trains", json.dumps(json.loads(SEARCH)), ok)
    assert signature("find_trains", SEARCH, ok) != signature("find_trains", SEARCH, unk)


def test_third_identical_call_is_stuck(tools, irina, descs):
    llm = ScriptedLLM([], then=lambda n: proposal(f"c{n}", "find_trains", SEARCH))
    state = run_agent("Поїзди?", irina, tools, descs, llm)
    assert state.status == "stuck" and state.steps == 3 and state.tool_calls == 3


def test_repeat_threshold_comes_from_budget(tools, irina, descs):
    llm = ScriptedLLM([], then=lambda n: proposal(f"c{n}", "find_trains", SEARCH))
    assert run_agent("Поїзди?", irina, tools, descs, llm, Budget(max_repeats=1)).tool_calls == 2


def test_reread_after_timeout_is_not_a_repeat(backend, tools, irina, descs):
    backend.fail("tickets", "timeout", times=1)
    llm = ScriptedLLM([proposal("c1", "get_my_ticket", a(ticket_id="T-7001")),
                       proposal("c2", "get_my_ticket", a(ticket_id="T-7001"))], final_text="Квиток T-7001: поїзд 743.")
    state = run_agent("Мій квиток?", irina, tools, descs, llm)
    assert [r["outcome"] for r in state.trace if r["event"] == "tool"] == ["unknown timeout", "ok"]
    assert state.status == "answered"


def test_errors_are_results_and_model_can_recover(tools, irina, descs):
    llm = ScriptedLLM([proposal("c1", "refund_ticket", a(ticket_id="T-7001")),
                       proposal("c2", "get_my_ticket", a(ticket_id="7001")),
                       proposal("c3", "get_my_ticket", a(ticket_id="T-7001"))], final_text="Квиток знайдено.")
    state = run_agent("Мій квиток?", irina, tools, descs, llm)
    assert [r["outcome"] for r in state.trace if r["event"] == "tool"] == ["failed unknown_tool",
                                                                           "failed invalid_arguments", "ok"]
    assert state.status == "answered" and state.errors_in_row == 0
    assert "unknown_tool" in state.messages[3]["content"]


def test_three_failures_in_a_row_are_failed(tools, irina, descs):
    llm = ScriptedLLM([proposal("c1", "refund_ticket", "{}"), proposal("c2", "get_my_ticket", a(ticket_id="7001")),
                       proposal("c3", "get_my_ticket", a(ticket_id="T-70O1"))])
    state = run_agent("Гроші за квиток", irina, tools, descs, llm)
    assert state.status == "failed" and state.tool_calls == 3 and "поспіль" in state.reason
