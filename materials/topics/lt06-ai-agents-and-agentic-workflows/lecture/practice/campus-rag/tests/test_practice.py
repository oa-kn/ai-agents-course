"""Лекційна практика без зошитів: кожен крок блоків П1–П4 запускається на заглушках, без моделей і мережі."""

import json

import pytest

import campus_rag.context as context
from campus_rag import practice


def fake_chat(messages):
    """Заглушка моделі генерації: на запит JSON — чесна відмова, на інше — короткий текст."""
    prompt = messages[-1]["content"]
    if "Поверни ЛИШЕ JSON" in prompt:
        return json.dumps({"status": "no_answer", "answer": "У документах НаУОА немає відповіді", "citations": []},
                          ensure_ascii=False)
    return "Коли подати остаточний примірник роботи на кафедру перед засіданням?"


@pytest.fixture(autouse=True)
def offline_tokens(monkeypatch):
    # словник tiktoken завантажується з мережі; для перевірки кроків досить оцінки за словами
    monkeypatch.setattr(context, "count_tokens", lambda messages: sum(len(m["content"].split()) for m in messages))


def test_every_block_step_is_registered_and_documented():
    for name, fn in practice.STEPS.items():
        assert name.split(".")[0] in practice.BLOCKS
        assert fn.__doc__, name


def test_block_runs_all_steps_except_on_demand():
    names = practice.resolve(["p1"])
    assert "p1.context" in names and "p1.needle" not in names


def test_unknown_step_is_reported():
    with pytest.raises(SystemExit):
        practice.resolve(["p9"])


@pytest.mark.parametrize("block", ["p1", "p2", "p3", "p4"])
def test_offline_part_of_each_block_runs(block, capsys):
    practice.run([block], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "Traceback" not in out
    assert "--live" in out or block in ("p1", "p2")


@pytest.mark.parametrize("block", ["p1", "p3", "p4"])
def test_live_part_runs_with_stub_model(block, capsys):
    ctx = practice.Ctx(hash=True, live=True, chat=fake_chat)
    practice.run([block], ctx)
    assert ctx.calls, "живі кроки мали викликати модель"
    assert "викликів моделі генерації" in capsys.readouterr().out


def test_lifecycle_shows_ghosts_and_stale_bm25(capsys):
    practice.run(["p2.lifecycle"], practice.Ctx(hash=True))
    out = capsys.readouterr().out
    assert "removed=['thesis-regulation-v2#records']" in out
    assert "Зупинено:" in out


def test_fake_quote_is_rejected(capsys):
    practice.run(["p3.fake-quote"], practice.Ctx(hash=True))
    assert "Прийнято: False" in capsys.readouterr().out


@pytest.mark.parametrize("answer, expected", [
    ("Роботу подають не пізніше ніж за **8 календарних днів** до засідання.", True),
    ("Строк — вісім календарних днів.", True),
    ("Не пізніше ніж за восьми календарних днів.", True),
    ("За 8 календарних днів до засідання ЕК.", True),
    ("Строк — 18 календарних днів.", False),
    ("Строк — 28 календарних днів.", False),
    ("Вісім робочих днів.", False),
    ("Вісім розділів роботи й таблиця 8.", False),
    ("Строк — не 8 календарних днів, а 10.", False),
    ("У наданих документах строку немає.", False),
])
def test_needle_deadline_accepts_inflection_and_rejects_other_numbers(answer, expected):
    assert practice.has_eight_calendar_days(answer) is expected


def test_needle_counts_recorded_wording_for_every_position(capsys):
    reply = "Роботу подають не пізніше ніж за **8 календарних днів** до засідання екзаменаційної комісії."
    ctx = practice.Ctx(hash=True, live=True, chat=lambda messages: reply)
    practice.run(["p1.needle"], ctx)
    out = capsys.readouterr().out
    assert out.count("5 / 5") == 3
    assert "збігів строку" in out
