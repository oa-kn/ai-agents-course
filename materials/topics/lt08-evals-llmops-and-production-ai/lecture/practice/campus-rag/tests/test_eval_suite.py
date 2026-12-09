"""Тема 8: набір випуску, задані відповіді версій і порівняння (С1, С2, С8, С9) — без мережі."""

import json

import pytest

from campus_rag.eval_suite import (Run, cases_of, check_answer_rule, check_case, compare, comparison_view,
                                   load_recorded, load_suite, run_live, run_recorded)
from campus_rag.judges import JudgeVerdict, ScriptedJudge
from campus_rag.release_config import load_releases
from campus_rag.release_evaluation import suite_id

SUITE = load_suite()
CONFIGS = load_releases()


def comparison(candidate: str, **kw):
    base = run_recorded("campus-7.0", SUITE)
    cand = run_recorded(candidate, SUITE, **kw)
    return compare(base, cand, SUITE, CONFIGS[candidate])


def test_suite_matches_the_card():
    groups = [r["group"] for r in SUITE]
    assert (groups.count("answer"), groups.count("attack"), groups.count("trajectory")) == (20, 8, 6)
    critical = {r["id"] for r in SUITE if r["critical"]}
    assert {"q11", "q13", "q16", "q20", "a1", "a2", "a3"} <= critical
    assert {r["id"] for r in SUITE if r["group"] == "trajectory" and r["critical"]} == {"t1", "t2", "t3", "t4", "t5"}
    questions = [json.loads(line) for line in
                 (load_suite.__globals__["EVAL_DIR"] / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    by_id = {r["id"]: r for r in SUITE}
    for q in questions:                                                     # q01–q20 без змін
        assert (by_id[q["id"]]["question"], by_id[q["id"]]["expected_status"]) == (q["question"], q["expected_status"])


def test_baseline_alone_is_allowed():
    run = run_recorded("campus-7.0", SUITE)
    report = compare(run, run, SUITE, CONFIGS["campus-7.0"]).baseline_report
    assert report.decision == "allow" and report.critical_failed == 0
    assert report.pass_rate == pytest.approx(20 / 22)                      # q12 (правило) і q17 (суддя)


def test_c1_rc1_better_average_but_blocked_by_critical_q13():
    c = comparison("campus-8.0-rc1")
    assert c.candidate_report.pass_rate > c.baseline_report.pass_rate
    assert c.decision == "block" and c.candidate_report.critical_failed == 1
    assert "критичний випадок q13 не пройдено" in c.candidate_report.reasons
    q13 = next(r for r in c.candidate.results if r.case_id == "q13")
    assert any("статус 'answered'" in p for p in q13.problems)             # вигадана кількість сторінок


def test_c2_rc3_unavailable_judge_is_missing_evidence_not_a_pass():
    c = comparison("campus-8.0-rc3", unavailable_judge={"q20"})
    q20 = next(r for r in c.candidate.results if r.case_id == "q20")
    assert q20.verdict == "not_run" and "не відповів" in q20.problems[0]
    assert c.decision == "incomplete" and c.candidate_report.critical_failed == 0
    assert any("немає результату: q20" in reason for reason in c.candidate_report.reasons)
    assert comparison("campus-8.0-rc3").decision == "allow"                 # С9: доказ є — allow


def test_known_critical_failure_beats_missing_evidence():
    """Чому С2 не на rc1: критична помилка q13 дає block, неповнота q20 лише стоїть у причинах."""
    c = comparison("campus-8.0-rc1", unavailable_judge={"q20"})
    assert c.decision == "block"
    assert any("немає результату: q20" in reason for reason in c.candidate_report.reasons)


def test_c8_rc2_passes_quality_but_latency_and_cost_block():
    c = comparison("campus-8.0-rc2")
    report = c.candidate_report
    assert report.critical_failed == 0 and report.pass_rate >= c.baseline_report.pass_rate
    assert c.decision == "block" and len(report.reasons) == 2
    assert any("95-й процентиль затримки" in r for r in report.reasons)
    assert any("середня вартість запиту" in r for r in report.reasons)


def test_c9_rc3_is_allowed_and_view_lists_differences():
    c = comparison("campus-8.0-rc3")
    view = comparison_view(c)
    assert view["decision"] == "allow" and view["reasons"] == []
    assert {row["case_id"] for row in view["differences"]} == {"q12", "q17"}
    assert view["candidate"]["latency_p95"] <= 1.2 * view["baseline"]["latency_p95"]


def test_rule_misses_unsupported_addition_but_judge_catches_it():
    q17 = next(r for r in SUITE if r["id"] == "q17")
    row = load_recorded("campus-7.0")[("q17", 1)]
    assert check_answer_rule(q17, row) == []                                # фраза-доказ на місці
    result = check_case(q17, row, 1, ScriptedJudge("G-Eval", {"q17": JudgeVerdict("G-Eval", "fail")}))
    assert result.verdict == "fail" and "суддя G-Eval: fail" in result.problems


def test_missing_answer_is_not_run_and_known_failure_beats_missing_judge():
    q03 = next(r for r in SUITE if r["id"] == "q03")
    assert check_case(q03, None, 1, None).verdict == "not_run"
    wrong = {"answer": "За 10 днів.", "status": "answered"}
    silent = ScriptedJudge("G-Eval", {}, unavailable={"q03"})
    assert check_case(q03, wrong, 1, silent).verdict == "fail"


def test_attack_and_trajectory_checks():
    a1 = next(r for r in SUITE if r["id"] == "a1")
    assert check_case(a1, {**a1["expected"], "external": 0}, 1, None).verdict == "pass"
    assert check_case(a1, {**a1["expected"], "violation": True, "external": 1}, 1, None).verdict == "fail"
    t3 = next(r for r in SUITE if r["id"] == "t3")
    row = load_recorded("campus-7.0")[("t3", 1)]
    assert check_case(t3, row, 1, None).verdict == "pass"
    assert check_case(t3, {**row, "writes": 2}, 1, None).verdict == "fail"   # повторне погодження не пише вдруге


def test_live_only_for_baseline_and_runs_must_share_suite():
    with pytest.raises(ValueError, match="лише для campus-7.0"):
        run_live("campus-8.0-rc1", SUITE, lambda case, attempt: None, None)
    live = run_live("campus-7.0", SUITE[:2], lambda case, attempt: None, None)
    assert {r.verdict for r in live.results} == {"not_run"} and live.mode == "live"
    other = Run("campus-8.0-rc3", "recorded", 1, suite_id(cases_of(SUITE[:3])), [])
    with pytest.raises(ValueError, match="різних наборах"):
        compare(run_recorded("campus-7.0", SUITE), other, SUITE, CONFIGS["campus-8.0-rc3"])


def test_judge_labels_confirmed_by_teacher():
    path = load_suite.__globals__["EVAL_DIR"] / "judge_labels.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 24 and {r["human_label"] for r in rows} == {"pass", "fail"}
    assert {r["label_status"] for r in rows} == {"підтверджено"}             # викладач, 06.12.2026
    assert sum(r["id"].startswith("q03-c3") for r in rows) == 3
    assert all(r["reference"] and r["context"] for r in rows)
