"""Тема 5: кожен крок блоків p5.1–p5.3 запускається на заглушках, без моделей і мережі."""

import json

import pytest

from campus_rag import practice
from campus_rag.llm import ToolCall, ToolTurn


def fake_tool_llm(messages, tools, tool_choice):
    """Заглушка моделі з tools: пропонує виклик за ключовими словами, після результату — пише текст."""
    if tool_choice == "none":
        return ToolTurn("Відповідь за результатами інструментів", [])
    question = messages[-1]["content"]
    names = {t["name"] for t in tools}
    if "повторне завантаження" in question and "create_request" in names:
        args = {"topic": "recheck", "text": "Прошу відкрити повторне завантаження роботи в Moodle: я завантажив не той файл"}
        return ToolTurn("", [ToolCall("c1", "create_request", json.dumps(args, ensure_ascii=False))])
    if "R-004207" in question:
        return ToolTurn("", [ToolCall("c1", "get_request_status", '{"request_id": "R-004207"}')])
    if "подати" in question:
        return ToolTurn("", [ToolCall("c1", "search_rules", '{"query": "строк подання роботи", "top_k": 3}')])
    return ToolTurn("Привіт! Я довідка «Кампус».", [])


def test_topic5_steps_are_registered_under_blocks():
    for name in practice.STEPS:
        if name.startswith("p5."):
            assert practice.block_of(name) in ("p5.1", "p5.2", "p5.3")
    assert set(practice.resolve(["p5"])) == {n for n in practice.STEPS if n.startswith("p5.")}
    assert practice.resolve(["p5.1.checks"]) == ["p5.1.checks"]


@pytest.mark.parametrize("block", ["p5.1", "p5.2", "p5.3"])
def test_offline_part_of_each_block_runs(block, capsys):
    practice.run([block], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "Traceback" not in out and "--live" in out


@pytest.mark.parametrize("block", ["p5.1", "p5.3"])
def test_live_part_runs_with_stub_model(block, capsys):
    ctx = practice.Ctx(hash=True, live=True, tool_llm=fake_tool_llm)
    practice.run([block], ctx)
    assert "tools" in ctx.calls
    assert "викликів моделі генерації" in capsys.readouterr().out


def test_checks_reject_foreign_request(capsys):
    practice.run(["p5.1.checks"], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert out.count("not_found") >= 2 and "invalid_arguments" in out


def test_lost_response_shows_duplicate_only_for_naive_retry(capsys):
    practice.run(["p5.3.lost"], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "['R-004207', 'R-004230', 'R-004231']" in out             # наївний повтор — дублікат
    assert '"replayed": true' in out and "['R-004207', 'R-004230']" in out


def test_live_create_is_pending_until_confirmed(capsys):
    practice.run(["p5.3.live"], practice.Ctx(hash=True, live=True, tool_llm=fake_tool_llm))
    out = capsys.readouterr().out
    assert '"outcome": "pending"' in out
    assert out.index("['R-004207']") < out.index("['R-004207', 'R-004230']")
