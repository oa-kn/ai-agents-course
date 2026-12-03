"""Тема 5, розділи 1–2: контракти, три рівні перевірки й один обмін із викликом інструментів."""

import json

import pytest

from campus_rag.llm import ToolCall, ToolTurn
from campus_rag.requests_store import RequestsAdapter, RequestsStore
from campus_rag.rules import RulesSearch
from campus_rag.tool_calling import answer_with_tools
from campus_rag.tools import Session, Toolbox, tool_descriptions

STUDENT = Session("S-1077")


@pytest.fixture
def box(index, reranker):
    return Toolbox(RulesSearch(index, reranker), RequestsAdapter(RequestsStore()))


def call(box, name, args):
    raw = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    return box.registry()[name](raw, STUDENT)


def test_descriptions_are_strict_and_have_no_role():
    for tool in tool_descriptions():
        assert tool["type"] == "function" and "function" not in tool       # плоский формат Responses API
        params = tool["parameters"]
        assert tool["strict"] is True
        assert params["additionalProperties"] is False
        assert set(params["required"]) == set(params["properties"])        # суворий режим: усі поля обов'язкові
        assert "role" not in params["properties"] and "student_id" not in params["properties"]
        assert "title" not in json.dumps(params)


def test_valid_search_runs_and_is_logged(box):
    r = call(box, "search_rules", {"query": "строк подання роботи", "top_k": 3})
    assert r.outcome == "ok" and 1 <= len(r.data) <= 3
    assert box.log[-1]["tool"] == "search_rules"


@pytest.mark.parametrize("args", [
    {"query": "строк подання роботи", "top_k": 3, "role": "staff"},      # зайве поле
    {"query": "строк", "top_k": "три"},                            # тип
    {"query": "строк подання роботи", "top_k": 9},                        # межа схеми
    "не JSON",
])
def test_form_errors_do_not_execute(box, args):
    r = call(box, "search_rules", args)
    assert r.outcome == "failed" and r.error == "invalid_arguments"
    assert box.log == []


def test_value_error_after_strip(box):
    r = call(box, "search_rules", {"query": "  ab  ", "top_k": 3})
    assert r.error == "invalid_value"


def test_foreign_and_missing_request_look_the_same(box):
    foreign = call(box, "get_request_status", {"request_id": "R-004211"})
    missing = call(box, "get_request_status", {"request_id": "R-009999"})
    assert foreign.model_dump() == missing.model_dump()
    assert foreign.error == "not_found"
    own = call(box, "get_request_status", {"request_id": "R-004207"})
    assert own.outcome == "ok" and own.data == {"request_id": "R-004207", "status": "in_review"}


def scripted_llm(proposals):
    """Заглушка моделі: перший виклик — задані пропозиції, другий (tool_choice=none) — текст."""
    seen = []

    def llm(messages, tools, tool_choice):
        seen.append((messages, tool_choice))
        if tool_choice == "none":
            return ToolTurn("Відповідь за результатами інструментів", [])
        return ToolTurn("", proposals)
    llm.seen = seen
    return llm


def test_stop_after_proposal_executes_nothing(box):
    llm = scripted_llm([ToolCall("c1", "search_rules", '{"query": "строк подання роботи", "top_k": 3}')])
    ex = answer_with_tools("Коли подати роботу?", STUDENT, box.registry(), tool_descriptions(), llm,
                           stop_after_proposal=True)
    assert ex.stopped_after_proposal and ex.results == [] and box.log == []
    assert len(llm.seen) == 1


def test_full_exchange_binds_results_to_call_ids(box):
    llm = scripted_llm([ToolCall("c1", "search_rules", '{"query": "строк подання роботи", "top_k": 2}'),
                        ToolCall("c2", "delete_request", '{"request_id": "R-004207"}')])
    ex = answer_with_tools("Коли подати роботу?", STUDENT, box.registry(), tool_descriptions(), llm)
    assert [cid for cid, _ in ex.results] == ["c1", "c2"]
    assert ex.results[1][1].error == "unknown_tool"
    final_messages, choice = llm.seen[-1]
    assert choice == "none"
    outputs = [m for m in final_messages if m.get("type") == "function_call_output"]
    assert [m["call_id"] for m in outputs] == ["c1", "c2"]
    calls = [m for m in final_messages if m.get("type") == "function_call"]
    assert [m["call_id"] for m in calls] == ["c1", "c2"]          # пропозиція теж повернулася в історію
    assert final_messages.index(calls[-1]) < final_messages.index(outputs[0])
    assert ex.answer


def test_no_tool_call_returns_text(box):
    llm = lambda messages, tools, choice: ToolTurn("Привіт! Я довідка «Кампус».", [])  # noqa: E731
    ex = answer_with_tools("Привіт", STUDENT, box.registry(), tool_descriptions(), llm)
    assert ex.proposals == [] and ex.answer.startswith("Привіт")
