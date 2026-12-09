"""Тема 8: офлайн-кроки p8.* запускаються й показують те, що обіцяє картка (С1, С2, С3, С5, С10)."""

import pytest

from campus_rag import practice_release as p8


@pytest.mark.parametrize("step", p8.OFFLINE)
def test_offline_steps_run(step, capsys):
    p8.main([step])
    assert capsys.readouterr().out.strip()


def test_compare_and_c10_outputs(capsys):
    p8.main(["p8.compare", "rc2"])
    out = capsys.readouterr().out
    assert "campus-8.0-rc2: block" in out and "95-й процентиль затримки" in out
    p8.main(["p8.c10"])
    out = capsys.readouterr().out
    assert "активна після відкату: campus-7.0" in out and "R-004230" in out and "записів S-1077: 2" in out


def test_judge_down_is_shown_on_rc3(capsys):
    p8.main(["p8.judge-down"])
    out = capsys.readouterr().out
    assert "campus-8.0-rc3: incomplete" in out and "немає результату: q20" in out
    assert "campus-8.0-rc1" not in out


def test_passk_shows_the_difference(capsys):
    p8.main(["p8.passk"])
    out = capsys.readouterr().out
    assert "pass@3: 1" in out and "pass^3: 0" in out


def test_unknown_step_lists_steps(capsys):
    with pytest.raises(SystemExit):
        p8.main(["p8.nope"])
    assert "p8.c10" in capsys.readouterr().out
