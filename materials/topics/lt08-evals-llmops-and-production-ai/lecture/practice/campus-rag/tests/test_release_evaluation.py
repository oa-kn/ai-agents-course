"""Тема 8, розділи 1.6–1.7, 4.3: рішення про випуск — критична помилка, неповнота, помилки входу, пороги якості,
затримки й вартості, невідома вартість, pass@k і pass^k. Без мережі й моделей."""

import pytest

from campus_rag.release_evaluation import (Case, Observation, ReleaseThresholds, evaluate, pass_at_k,
                                           pass_hat_k, suite_id)
from campus_rag.telemetry import latency_p95, mean_cost

CASES = (Case("q01"), Case("q02"), Case("q13", critical=True), Case("t1", group="trajectory", critical=True))
LOOSE = ReleaseThresholds(min_pass_rate=0.5)


def obs(case_id, verdict="pass", attempt=1, seconds=1.0, cost=0.001):
    return Observation(case_id, attempt, verdict, seconds, cost)


def run(observations, cases=CASES, attempts=1, thresholds=LOOSE, baseline=None):
    return evaluate(cases, tuple(observations), attempts=attempts, thresholds=thresholds, baseline=baseline)


ALL_PASS = [obs("q01"), obs("q02"), obs("q13"), obs("t1")]


def test_complete_report_allows_release():
    report = run(ALL_PASS)
    assert report.decision == "allow" and report.reasons == ()
    assert (report.expected, report.passed, report.pass_rate) == (4, 4, 1.0)


def test_critical_failure_blocks_even_when_average_is_higher():
    """С1: кандидат кращий на звичайних випадках, але вигадує відповідь на q13."""
    report = run([obs("q01"), obs("q02"), obs("q13", "fail"), obs("t1")])
    assert report.pass_rate == 1.0
    assert report.decision == "block" and report.critical_failed == 1
    assert "критичний випадок q13 не пройдено" in report.reasons


def test_missing_result_is_incomplete_and_names_the_case():
    """С2: суддя недоступний на q20 → not_run → incomplete із назвою випадку, а не «пройдено»."""
    report = run([obs("q01"), obs("q02"), obs("t1")])
    assert report.decision == "incomplete" and report.critical_not_run == 1
    assert report.not_run == 1 and any("q13" in reason for reason in report.reasons)


def test_explicit_not_run_equals_missing_result():
    prefix = [obs("q01"), obs("q02"), obs("t1")]
    assert run(prefix).decision == run(prefix + [obs("q13", "not_run")]).decision == "incomplete"


def test_noncritical_not_run_is_incomplete_not_block():
    report = run([obs("q01"), obs("q13"), obs("t1")])
    assert report.decision == "incomplete" and report.critical_not_run == 0


def test_critical_failure_wins_over_missing_result():
    report = run([obs("q01"), obs("q13", "fail"), obs("t1")])
    assert report.decision == "block"


def test_pass_rate_below_threshold_blocks():
    report = run([obs("q01", "fail"), obs("q02", "fail"), obs("q13"), obs("t1")])
    assert report.pass_rate == 0.0 and report.decision == "block"
    assert any("нижча за поріг" in reason for reason in report.reasons)


def test_groups_are_reported_separately():
    report = run(ALL_PASS)
    assert {g.group: g.expected for g in report.groups} == {"answer": 3, "trajectory": 1}


def test_duplicate_cannot_inflate_successes():
    with pytest.raises(ValueError, match="Дубль"):
        run(ALL_PASS + [obs("q01")])


def test_foreign_case_cannot_replace_missing_critical_case():
    with pytest.raises(ValueError, match="набору"):
        run([obs("q01"), obs("q02"), obs("t1"), obs("q99")])


@pytest.mark.parametrize("attempt", [0, 2, True])
def test_attempt_outside_plan_is_rejected(attempt):
    with pytest.raises(ValueError, match="спроби"):
        run([obs("q01", attempt=attempt)])


@pytest.mark.parametrize("value", [-0.1, 1.1, float("nan"), float("inf")])
def test_invalid_pass_rate_threshold_is_a_config_error(value):
    with pytest.raises(ValueError):
        ReleaseThresholds(min_pass_rate=value)


def test_unknown_group_is_rejected():
    with pytest.raises(ValueError, match="груп"):
        run([], cases=(Case("x", group="style"),))


# --- pass@k і pass^k ---------------------------------------------------------------------------

def test_pass_at_k_and_pass_hat_k():
    assert pass_at_k(["fail", "pass", "pass"]) and not pass_hat_k(["fail", "pass", "pass"])
    assert pass_hat_k(["pass"] * 3) and not pass_at_k(["fail", "not_run"]) and not pass_hat_k([])


def test_one_failed_attempt_of_three_blocks_critical_trajectory():
    """С5: одна зі трьох спроб пропустила пошук правила → pass@3 = 1, pass^3 = 0, і gate бере pass^3."""
    cases = (Case("t1", group="trajectory", critical=True),)
    report = run([obs("t1", "pass", 1), obs("t1", "fail", 2), obs("t1", "pass", 3)], cases=cases, attempts=3)
    (traj,) = report.trajectories
    assert (traj.pass_at_k, traj.pass_hat_k) == (True, False)
    assert report.decision == "block"


def test_retry_cannot_erase_failed_attempt():
    cases = (Case("q13", critical=True),)
    report = run([obs("q13", "fail", 1), obs("q13", "pass", 2)], cases=cases, attempts=2)
    assert report.failed == 1 and report.decision == "block"


# --- порівняння з базовим варіантом: якість, затримка, вартість --------------------------------

def baseline_report(seconds=1.0, cost=0.001):
    return run([obs(c.case_id, seconds=seconds, cost=cost) for c in CASES])


def test_slower_and_dearer_candidate_is_blocked_with_two_reasons():
    """С8: якість і критичні пройдено, але p95 затримки й вартість вищі за пороги → block із двома причинами."""
    report = run([obs(c.case_id, seconds=2.0, cost=0.002) for c in CASES], thresholds=ReleaseThresholds(),
                 baseline=baseline_report())
    assert report.decision == "block" and len(report.reasons) == 2
    assert any("затримки" in r for r in report.reasons) and any("вартість" in r for r in report.reasons)


def test_candidate_within_ratios_is_allowed():
    report = run([obs(c.case_id, seconds=1.1, cost=0.0012) for c in CASES], thresholds=ReleaseThresholds(),
                 baseline=baseline_report())
    assert report.decision == "allow"


def test_unknown_cost_is_not_zero_and_makes_gate_incomplete():
    report = run([obs(c.case_id, cost=None) for c in CASES], thresholds=ReleaseThresholds(),
                 baseline=baseline_report())
    assert report.mean_cost is None and report.decision == "incomplete"
    assert any("вартість" in r and "невідомо" in r for r in report.reasons)


def test_unknown_baseline_cost_is_also_incomplete():
    report = run(ALL_PASS, thresholds=ReleaseThresholds(), baseline=baseline_report(cost=None))
    assert report.decision == "incomplete"


def test_pass_rate_below_baseline_blocks():
    cases = (Case("q01"), Case("q02"), Case("q03"), Case("q04"), Case("q05"))
    base = run([obs(c.case_id) for c in cases], cases=cases)
    report = run([obs("q01", "fail")] + [obs(c.case_id) for c in cases[1:]], cases=cases, baseline=base)
    assert report.pass_rate == 0.8 and report.decision == "block"
    assert any("базового варіанта" in r for r in report.reasons)


def test_baseline_on_another_suite_is_rejected():
    other = run([obs("q01")], cases=(Case("q01"),))
    with pytest.raises(ValueError, match="іншому наборі"):
        run(ALL_PASS, baseline=other)


def test_suite_id_depends_on_criticality():
    assert suite_id((Case("q13"),)) != suite_id((Case("q13", critical=True),))


# --- telemetry: процентиль і середня вартість ---------------------------------------------------

def test_latency_p95_nearest_rank_and_unknown():
    assert latency_p95([float(i) for i in range(1, 21)]) == 19.0
    assert latency_p95([1.0, None]) is None and latency_p95([]) is None


def test_mean_cost_unknown_is_none_not_zero():
    assert mean_cost([0.001, 0.003]) == pytest.approx(0.002)
    assert mean_cost([0.001, None]) is None and mean_cost([]) is None
