"""Тема 6: кожен крок блоків p6.1–p6.2 запускається на заглушках, без моделей і мережі."""

import json

import pytest

from campus_rag import practice
from campus_rag.llm import ToolCall, ToolTurn

LIVE_STEPS = {"p6.1.live", "p6.2.live"}


def fake_agent_llm(messages, tools, tool_choice):
    """Заглушка моделі з tools для кроків *.live: перелік → правило → підготовка звернення → текст."""
    if tool_choice == "none":
        return ToolTurn("Звернення підготовлено; підтвердіть його.", [])
    done = {m.get("call_id") for m in messages if m.get("type") == "function_call_output"}
    if "l1" not in done:
        return ToolTurn("", [ToolCall("l1", "list_my_requests", "{}")])
    if "l2" not in done:
        return ToolTurn("", [ToolCall("l2", "search_rules", '{"query": "перескладання", "top_k": 2}')])
    if "l3" not in done:
        args = {"topic": "retake", "text": "Прошу дозволити перескладання іспиту з математичного аналізу"}
        return ToolTurn("", [ToolCall("l3", "create_request", json.dumps(args, ensure_ascii=False))])
    return ToolTurn("Готово.", [])


def test_topic6_steps_are_registered_under_blocks():
    names = [n for n in practice.STEPS if n.startswith("p6.")]
    assert len(names) == 11
    for name in names:
        assert practice.block_of(name) in ("p6.1", "p6.2")
    assert set(practice.resolve(["p6"])) == set(names)
    assert practice.resolve(["p6.2.write-stop"]) == ["p6.2.write-stop"]


def test_earlier_topics_steps_are_kept():
    assert {"p1.context", "p4.chat", "p5.1.checks", "p5.3.live"} <= set(practice.STEPS)


@pytest.mark.parametrize("block", ["p6.1", "p6.2"])
def test_offline_part_of_each_block_runs(block, capsys):
    practice.run([block], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "Traceback" not in out and "--live" in out


@pytest.mark.parametrize("step", sorted(LIVE_STEPS))
def test_live_steps_run_with_stub_model(step, capsys):
    ctx = practice.Ctx(hash=True, live=True, tool_llm=fake_agent_llm)
    practice.run([step], ctx)
    out = capsys.readouterr().out
    assert "awaiting_confirmation" in out
    assert ctx.calls.count("tools") == 3 and "викликів моделі генерації: 3" in out


def test_runaway_is_stopped_by_fuse_and_budget_recovers(capsys):
    practice.run(["p6.1.runaway", "p6.2.budget"], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "запобіжник демонстрації (50 викликів моделі)" in out
    rows = [line for line in out.splitlines() if line.startswith("max_")]
    assert len(rows) == 3 and all("budget_exhausted" in line for line in rows)


def test_repeat_and_write_stop(capsys):
    practice.run(["p6.2.repeat", "p6.2.write-stop"], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "кінцевий стан: stuck" in out and "кінцевий стан: answered" in out
    assert "звернень студента до і після: 1 → 1" in out


def test_mcp_and_local_search_agree_in_manual_loop(capsys):
    practice.run(["p6.2.mcp"], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "результат пошуку, який отримала модель, однаковий: True" in out
