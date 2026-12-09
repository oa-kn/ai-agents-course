"""Тема 8, розділи 2–3: кроки журналу перебігу, вартість і підключення навколо вузлів графа.

Без ключа й мережі: керований годинник, ScriptedLLM і граф теми 7 зі сховищем у пам'яті.
"""

import json

import pytest

from campus_rag import agent_graph as ag
from campus_rag.agent import ScriptedLLM
from campus_rag.llm import ToolTurn
from campus_rag.practice_graph import C1_REQUEST, C1_TEXT, STUDENT, c1_plan, demo
from campus_rag.telemetry import (Span, Tracer, cost_of, current, parse_prices, trace_summary, traced_llm,
                                  traced_node)


class Clock:
    """Кожне звернення до годинника — плюс 0,25 с: тривалості передбачувані."""

    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 0.25
        return self.t


def spans_json(tracer: Tracer) -> str:
    return json.dumps([s.to_dict() for s in tracer.spans], ensure_ascii=False)


# --- кроки й кореляція -------------------------------------------------------------------------------

def test_nested_spans_share_trace_id_and_point_to_parent():
    tracer = Tracer(release="campus-8.0-rc1", clock=Clock())
    with tracer.span("request") as root:
        with tracer.span("model") as model:
            with tracer.span("model.call", model="m"):
                pass
    by_name = {s.name: s for s in tracer.spans}
    assert {s.trace_id for s in tracer.spans} == {tracer.trace_id}
    assert by_name["request"].parent_id is None
    assert by_name["model"].parent_id == root.span_id
    assert by_name["model.call"].parent_id == model.span_id
    assert all(s.release == "campus-8.0-rc1" and s.duration_ms is not None for s in tracer.spans)
    assert [s.name for s in tracer.spans] == ["model.call", "model", "request"]       # записуються по завершенні


def test_failed_span_keeps_status_duration_and_reraises():
    tracer = Tracer(clock=Clock())
    with pytest.raises(TimeoutError):
        with tracer.span("request"):
            with tracer.span("tools", tool="search_rules"):
                raise TimeoutError("MCP не відповів")
    tools = next(s for s in tracer.spans if s.name == "tools")
    assert tools.status == "error" and tools.duration_ms == 250
    assert tools.attrs["error"] == "TimeoutError"
    summary = trace_summary(tracer.spans)
    assert summary["status"] == "error" and summary["failed"] == ["tools", "request"]


def test_only_allowed_fields_are_recorded_and_values_are_masked():
    tracer = Tracer()
    with tracer.span("model.call", model="m", prompt="Я S-1077, мій ключ sk-or-v1-abcdefghijklmnopqrst",
                     messages=[{"role": "user", "content": C1_REQUEST}], answer="текст відповіді") as step:
        step.set(error="лист для kerivnyk.demo@oa.edu.ua від S-1077")
    assert set(step.dropped) == {"prompt", "messages", "answer"}
    assert step.attrs["error"] == "лист для ***@oa.edu.ua від S-****"
    dumped = spans_json(tracer)
    for raw in ("S-1077", "sk-or-v1", C1_REQUEST, "текст відповіді", "kerivnyk.demo"):
        assert raw not in dumped


# --- вартість ---------------------------------------------------------------------------------------

def test_cost_of_prefers_provider_cost_then_price_table_and_unknown_is_none():
    prices = parse_prices("gpt-6.1-terra=1.25/10; cheap = 0.4/1.6")
    assert prices == {"gpt-6.1-terra": (1.25, 10.0), "cheap": (0.4, 1.6)}
    assert cost_of("gpt-6.1-terra", 1000, 200, usage_cost=0.0042, prices=prices) == 0.0042
    assert cost_of("gpt-6.1-terra", 1000, 200, prices=prices) == pytest.approx(0.00325)
    assert cost_of("unknown-model", 1000, 200, prices=prices) is None               # не 0
    assert cost_of("gpt-6.1-terra", None, None, prices=prices) is None
    assert cost_of("gpt-6.1-terra", 0, 0, usage_cost=0.0) == 0.0                     # нуль від провайдера — нуль


def test_summary_cost_and_tokens_are_unknown_if_one_model_call_is_unknown():
    tracer = Tracer(clock=Clock())
    with tracer.span("request"):
        with tracer.span("model.call") as first:
            first.usage(1000, 200, 0.003)
        with tracer.span("model.call") as second:
            second.usage(None, None, None)                                         # провайдер не повернув usage
        with tracer.span("tools"):
            pass                                                                    # не коштує грошей
    summary = trace_summary(tracer.spans)
    assert (summary["tokens"], summary["cost"]) == (None, None)
    second.usage(500, 100, 0.001)
    assert trace_summary(tracer.spans)["tokens"] == 1800
    assert trace_summary(tracer.spans)["cost"] == pytest.approx(0.004)
    assert trace_summary([])["status"] == "empty"


# --- підключення навколо графа ----------------------------------------------------------------------

def test_wrappers_do_nothing_without_active_tracer():
    assert current() is None
    node = traced_node("route", lambda state, config: {"status": "running"})
    assert node({}, {}) == {"status": "running"}
    llm = traced_llm(lambda m, t, c: ToolTurn("ok", []), "m")
    assert llm([], [], "auto").text == "ok"


def test_graph_nodes_write_spans_with_model_calls_and_pause_without_raw_prompt():
    llm = traced_llm(ScriptedLLM(c1_plan()), "scripted-model")
    d = demo(llm)
    tracer = Tracer(release="campus-8.0-rc1")
    with tracer.activate():
        ag.start(d.app, ag.initial_state(C1_REQUEST, STUDENT), "T-c1")
    assert current() is None
    names = [s.name for s in tracer.spans]
    assert names[0] == "route" and names[-1] == "approval"
    assert {"model", "tools", "model.call"} <= set(names)
    assert {s.trace_id for s in tracer.spans} == {tracer.trace_id}
    by_id = {s.span_id: s for s in tracer.spans}
    calls = [s for s in tracer.spans if s.name == "model.call"]
    assert calls and all(by_id[c.parent_id].name == "model" for c in calls)           # виклик — усередині вузла
    approval = tracer.spans[-1]
    assert approval.status == "paused" and approval.duration_ms is not None           # пауза — не помилка
    assert next(s for s in tracer.spans if s.name == "tools").attrs["agent_status"] in (
        "running", "awaiting_confirmation")
    summary = tracer.summary()
    assert summary["status"] == "paused" and summary["failed"] == []
    assert summary["cost"] is None                                                   # задані відповіді без usage
    dumped = spans_json(tracer)
    assert C1_REQUEST not in dumped and C1_TEXT not in dumped and "S-1077" not in dumped
    assert ag.view(d.app, "T-c1")["state"] == "paused"                                # логіка графа та сама


def test_priced_model_call_gets_cost_from_price_table():
    def model(messages, tools, choice):
        return ToolTurn("Тему змінюють за заявою.", [], prompt_tokens=1000, completion_tokens=200)

    d = demo(traced_llm(model, "gpt-6.1-terra", parse_prices("gpt-6.1-terra=1.25/10")))
    tracer = Tracer()
    with tracer.activate():
        ag.start(d.app, ag.initial_state("Як змінити тему?", STUDENT), "T-a")
    call = next(s for s in tracer.spans if s.name == "model.call")
    assert (call.tokens, call.attrs["model"]) == (1200, "gpt-6.1-terra")
    assert call.cost == pytest.approx(0.00325)
    assert tracer.summary()["cost"] == pytest.approx(0.00325)
    assert d.deps.runs == ["route", "model"]


def test_span_type_is_plain_data():
    span = Span("tr-1", "sp-1", None, "route")
    assert span.to_dict()["status"] == "ok" and span.cost is None and not span.billable
