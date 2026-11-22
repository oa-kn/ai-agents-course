"""Тема 6: правила обмеженого агента на записаних відповідях моделі — без мережі й моделей.

Кожен тест відповідає одному правилу лекції: цикл і кінцеві стани, бюджети, виявлення повторів,
помилки інструментів як результат, зупинка перед записом, набір інструментів агента.
"""

import json

import pytest

from campus_rag import practice_agent as pa
from campus_rag.actions import PendingActions
from campus_rag.agent import (TERMINAL_STATES, AgentState, Budget, ScriptedLLM, canonical_args, naive_loop,
                              new_state, proposal, run_agent, run_workflow, signature)
from campus_rag.agent_tools import AGENT_TOOL_NAMES, AgentToolbox, agent_tool_descriptions
from campus_rag.llm import ToolTurn
from campus_rag.requests_store import Network, RequestsAdapter, RequestsStore
from campus_rag.rules import RulesSearch
from campus_rag.tools import Session, ToolResult

from campus_rag.config import EVAL_TODAY as TODAY

STUDENT = Session("S-1077")


@pytest.fixture
def rules(index, reranker):
    return RulesSearch(index, reranker, TODAY)


@pytest.fixture
def box_and_store(rules):
    def make(network=None):
        store = RequestsStore()
        adapter = RequestsAdapter(store, network, sleep=lambda s: None)
        return AgentToolbox(rules, adapter, PendingActions()), store
    return make


def run(box, llm, goal=pa.TOPIC_GOAL, budget=Budget(), **kw):
    return run_agent(goal, STUDENT, box.registry(), agent_tool_descriptions(), llm, budget, **kw)


# --- цикл і кінцеві стани ---------------------------------------------------------------------

def test_text_answer_ends_in_answered_after_one_model_call(box_and_store):
    box, _ = box_and_store()
    llm = ScriptedLLM([], final_text="Привіт! Я агент «Кампусу».")
    state = run(box, llm, goal="Привіт!")
    assert state.status == "answered" and state.steps == 1 and state.tool_calls == 0
    assert state.answer.startswith("Привіт")


def test_topic_change_scenario_stops_before_write(box_and_store):
    box, store = box_and_store()
    before = store.count("S-1077")
    state = run(box, pa.topic_script())
    assert state.status == "awaiting_confirmation"
    assert state.steps == 3 and state.tool_calls == 3
    assert state.pending_action["topic"] == "topic_change"
    assert store.count("S-1077") == before                       # запису немає: лише очікувана дія
    assert len(box.pending.items) == 1


def test_every_run_ends_in_a_named_terminal_state(box_and_store):
    for script in (pa.topic_script, pa.compound_script, pa.errors_script, pa.failing_script,
                   lambda: pa.runaway_script(vary=False), lambda: pa.runaway_script(vary=True)):
        box, _ = box_and_store()
        state = run(box, script())
        assert state.status in TERMINAL_STATES
        assert state.trace[-1]["подія"] == "стоп" and state.trace[-1]["результат"] == state.status


def test_unknown_terminal_state_is_rejected():
    state = new_state("мета")
    with pytest.raises(ValueError):
        state.finish("done", "так не можна")


def test_model_error_ends_in_failed(box_and_store):
    box, _ = box_and_store()

    def broken(messages, tools, tool_choice):
        raise ConnectionError("немає мережі")

    state = run(box, broken)
    assert state.status == "failed" and "ConnectionError" in state.reason and state.steps == 0


def test_pending_stops_remaining_calls_of_the_same_turn(box_and_store):
    box, _ = box_and_store()
    create = json.dumps({"topic": "topic_change", "text": pa.TOPIC_TEXT}, ensure_ascii=False)
    turn = ToolTurn("", [pa.proposal("create_request", create, "c1").tool_calls[0],
                         pa.proposal("list_my_requests", {}, "c2").tool_calls[0]])
    state = run(box, ScriptedLLM([turn]))
    assert state.status == "awaiting_confirmation"
    assert state.tool_calls == 1 and state.trace[-1]["результат"] == "пропущено"


# --- бюджети --------------------------------------------------------------------------------

def test_step_budget_stops_runaway_model(box_and_store):
    box, store = box_and_store()
    llm = pa.runaway_script(vary=True)
    state = run(box, llm, budget=Budget(max_steps=4))
    assert state.status == "budget_exhausted" and state.steps == 4 and llm.calls == 4
    assert "кроків моделі 4 з 4" in state.reason


def test_tool_call_budget(box_and_store):
    box, _ = box_and_store()
    state = run(box, pa.runaway_script(vary=True), budget=Budget(max_tool_calls=2))
    assert state.status == "budget_exhausted" and state.tool_calls == 2


def test_token_budget_uses_usage_when_present(box_and_store):
    box, _ = box_and_store()
    turns = [ToolTurn("", proposal("list_my_requests", {}, "c1").tool_calls, prompt_tokens=900, completion_tokens=100),
             ToolTurn("", proposal("search_rules", {"query": pa.RULE_QUERY, "top_k": 2}, "c2").tool_calls,
                      prompt_tokens=1400, completion_tokens=100)]
    state = run(box, ScriptedLLM(turns), budget=Budget(max_tokens=2500))
    assert state.tokens == 2500 and state.status == "budget_exhausted" and "token" in state.reason


def test_token_budget_falls_back_to_estimate(box_and_store):
    box, _ = box_and_store()
    state = run(box, pa.runaway_script(vary=True), budget=Budget(max_tokens=3000))
    assert state.status == "budget_exhausted" and state.tokens >= 3000 and "token" in state.reason


def test_time_budget_with_ticking_clock(box_and_store):
    box, _ = box_and_store()
    clock = pa.TickingClock(25)
    state = run(box, clock.wrap(pa.runaway_script(vary=True)), budget=Budget(max_seconds=60), clock=clock)
    assert state.status == "budget_exhausted" and state.steps == 3 and "час" in state.reason


def test_naive_loop_is_stopped_only_by_demo_fuse(box_and_store):
    box, store = box_and_store()
    before = store.count("S-1077")
    run_ = naive_loop(pa.TOPIC_GOAL, STUDENT, box.registry(), agent_tool_descriptions(),
                      pa.runaway_script(vary=True), fuse=10)
    assert run_.model_calls == 10 and "запобіжник" in run_.stopped_by
    assert store.count("S-1077") == before


# --- повтори й помилки -----------------------------------------------------------------------

def test_third_identical_call_with_same_result_is_stuck(box_and_store):
    box, _ = box_and_store()
    state = run(box, pa.runaway_script(vary=False))
    assert state.status == "stuck" and state.steps == 3 and state.tool_calls == 3


def test_repeat_threshold_is_configurable(box_and_store):
    box, _ = box_and_store()
    state = run(box, pa.runaway_script(vary=False), budget=Budget(max_repeats=1))
    assert state.status == "stuck" and state.tool_calls == 2


def test_reread_after_unknown_is_not_a_repeat(box_and_store):
    network = Network()
    network.fail("lose_response", times=3)                    # три спроби читання адаптера без відповіді
    box, _ = box_and_store(network)
    state = run(box, pa.reread_script(), goal="Що з моїм зверненням R-004207?")
    outcomes = [r["результат"] for r in state.trace if r["подія"] == "інструмент"]
    assert outcomes == ["unknown timeout", "ok"]
    assert state.status == "answered"


def test_signature_ignores_key_order_and_spaces():
    ok = ToolResult.ok([1])
    assert canonical_args('{"top_k": 2, "query": "x"}') == canonical_args('{"query":"x","top_k":2}')
    assert signature("search_rules", '{"top_k": 2, "query": "x"}', ok) == signature("search_rules", '{"query":"x","top_k":2}', ok)
    assert signature("search_rules", '{"query":"x","top_k":2}', ok) != signature("search_rules", '{"query":"x","top_k":2}',
                                                                                  ToolResult.unknown("timeout", "—"))


def test_tool_errors_are_results_and_model_can_recover(box_and_store):
    box, _ = box_and_store()
    state = run(box, pa.errors_script(), goal="Що з моєю довідкою R-004207?")
    outcomes = [r["результат"] for r in state.trace if r["подія"] == "інструмент"]
    assert outcomes == ["failed unknown_tool", "failed invalid_arguments", "ok"]
    assert state.status == "answered"
    tool_messages = [m for m in state.messages if m.get("type") == "function_call_output"]
    assert len(tool_messages) == 3 and "unknown_tool" in tool_messages[0]["output"]


def test_three_failures_in_a_row_end_in_failed(box_and_store):
    box, _ = box_and_store()
    state = run(box, pa.failing_script(), goal="Що з моєю довідкою R-004207?")
    assert state.status == "failed" and state.tool_calls == 3


# --- стан і журнал ----------------------------------------------------------------------------

def test_state_counts_and_round_trip(box_and_store):
    box, _ = box_and_store()
    state = run(box, pa.topic_script())
    assert sum(1 for r in state.trace if r["подія"] == "модель") == state.steps
    assert sum(1 for r in state.trace if r["подія"] == "інструмент") == state.tool_calls
    assert AgentState.from_dict(state.to_dict()) == state
    assert [m.get("type", m.get("role")) for m in state.messages] == [
        "system", "user", "function_call", "function_call_output", "function_call",
        "function_call_output", "function_call", "function_call_output",
    ]
    assert all(call["call_id"] == result["call_id"]
               for call, result in zip(state.messages[2::2], state.messages[3::2]))


# --- набір інструментів агента ---------------------------------------------------------------------

def test_agent_tools_descriptions_and_registry(box_and_store):
    box, _ = box_and_store()
    names = [t["name"] for t in agent_tool_descriptions()]
    assert names == AGENT_TOOL_NAMES
    assert set(box.registry()) == set(AGENT_TOOL_NAMES)
    schema = agent_tool_descriptions(["list_my_requests"])[0]["parameters"]
    assert schema["properties"] == {} and schema["additionalProperties"] is False


def test_list_my_requests_returns_only_own_requests(box_and_store):
    box, _ = box_and_store()
    own = box.list_my_requests("{}", STUDENT)
    assert own.outcome == "ok" and [r["request_id"] for r in own.data] == ["R-004207"]
    other = box.list_my_requests("{}", Session("S-2040"))
    assert [r["request_id"] for r in other.data] == ["R-004211"]
    assert box.list_my_requests('{"student_id": "S-2040"}', STUDENT).error == "invalid_arguments"


def test_list_my_requests_store_down(box_and_store):
    network = Network()
    network.fail("down", times=1)
    box, _ = box_and_store(network)
    assert box.list_my_requests("{}", STUDENT).error == "unavailable"


# --- agent-fit gate ----------------------------------------------------------------------------

def test_workflow_uses_one_model_call_and_misses_extra_question(box_and_store):
    box, _ = box_and_store()
    llm = ScriptedLLM([])
    wf = run_workflow(pa.COMPOUND_GOAL, STUDENT, box.registry(), agent_tool_descriptions(), llm, pa.TOPIC_PLAN)
    assert llm.calls == 1 and wf.tool_calls == 3 and wf.status == "awaiting_confirmation"
    assert not any("get_request_status" in r["деталі"] for r in wf.trace)

    box, _ = box_and_store()
    llm = pa.compound_script()
    ag = run(box, llm, goal=pa.COMPOUND_GOAL)
    assert llm.calls == 4 and ag.status == "awaiting_confirmation"
    assert any("get_request_status" in r["деталі"] for r in ag.trace)


def test_skipped_calls_keep_history_paired(box_and_store):
    """Кожен function_call в історії має function_call_output — і для невиконаних після зупинки."""
    box, _ = box_and_store()
    turn = ToolTurn("", [
        *proposal("create_request", {"topic": "topic_change", "text": pa.TOPIC_TEXT}, "c1").tool_calls,
        *proposal("list_my_requests", {}, "c2").tool_calls,
    ])
    state = run(box, ScriptedLLM([turn]))
    calls = {i["call_id"] for i in state.messages if i.get("type") == "function_call"}
    outputs = {i["call_id"] for i in state.messages if i.get("type") == "function_call_output"}
    assert state.status == "awaiting_confirmation" and calls == outputs == {"c1", "c2"}


def test_extended_workflow_and_agent_meet_same_compound_goal(box_and_store):
    outcomes = []
    for is_agent in (False, True):
        box, store = box_and_store()
        before = store.count(STUDENT.student_id)
        tools = box.registry()
        read_status = tools["get_request_status"]
        checked = []

        def record_status(raw_args, session):
            result = read_status(raw_args, session)
            checked.append(result)
            return result

        tools["get_request_status"] = record_status
        if is_agent:
            state = run_agent(pa.COMPOUND_GOAL, STUDENT, tools, agent_tool_descriptions(), pa.compound_script())
        else:
            state = run_workflow(pa.COMPOUND_GOAL, STUDENT, tools, agent_tool_descriptions(),
                                 ScriptedLLM([]), pa.COMPOUND_PLAN)
        assert state.status == "awaiting_confirmation" and state.tool_calls == 4
        assert state.pending_action["topic"] == "topic_change"
        assert state.pending_action["text"] == pa.TOPIC_TEXT
        assert store.count(STUDENT.student_id) == before
        assert len(checked) == 1 and checked[0].outcome == "ok"
        assert checked[0].data["status"] == "in_review"
        outcomes.append(state.steps)
    assert outcomes == [1, 4]


def test_three_identical_failures_are_stuck_not_failed(box_and_store):
    """Порядок перевірок: повтор перевіряється раніше за лічильник невдач."""
    box, _ = box_and_store()
    bad = lambda i: proposal("get_request_status", {"request_id": "4207"}, f"c{i}")
    state = run(box, ScriptedLLM([bad(1), bad(2), bad(3)]))
    assert state.status == "stuck"


def test_rule_query_finds_topic_section(rules):
    """Пошук зі сценарію агента повертає чинний розділ «Тема роботи» Положення НаУОА серед top-2."""
    found = [f.chunk_id for f in rules.search(pa.RULE_QUERY, top_k=2, role="student")]
    assert "thesis-regulation-v2#topic" in found
    assert not any(c.startswith("thesis-regulation-v1") for c in found)     # нечинна редакція не потрапляє
