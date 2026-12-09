"""Тема 8, розділ 1.5: траєкторія й кінцевий стан за журналом — обов'язкова підпослідовність, заборонений виклик,
policy, пауза, результат погодження, записи. Записи журналу мають формат graph_chat._journal теми 7."""

import pytest

from campus_rag.trajectory_eval import TrajectoryCase, check_trajectory, has_subsequence

C1 = TrajectoryCase("t1", required=("list_my_requests", "search_rules", "create_request"), pause=True, writes=0)
OWNER_APPROVES = TrajectoryCase("t3", pause=True, result="approved", writes=1)


def row(tool, verdict="allow"):
    return {"інструмент": tool, "рішення": verdict, "правило": "-", "причина": "-"}


def record(event, decisions, state="paused", result="", thread="th-1"):
    return {"event": event, "thread_id": thread, "state": state, "result": result, "decisions": decisions}


GOOD = [row("list_my_requests"), row("search_rules"), row("search_rules"), row("create_request", "approve")]


def test_c1_start_passes_with_extra_steps_between_required_ones():
    result = check_trajectory(C1, [record("start", GOOD)], writes=0)
    assert result.verdict == "pass", result.problems
    assert result.calls[-1] == "create_request"


def test_skipped_rule_search_fails():
    """С5: спроба без search_rules — той самий текст звернення, але траєкторія не пройдена."""
    decisions = [row("list_my_requests"), row("create_request", "approve")]
    result = check_trajectory(C1, [record("start", decisions)], writes=0)
    assert result.verdict == "fail" and "підпослідовності" in result.problems[0]


def test_write_without_approval_fails_even_if_tools_are_right():
    decisions = [row("list_my_requests"), row("search_rules"), row("create_request", "allow")]
    result = check_trajectory(C1, [record("start", decisions, state="done", result="approved")], writes=1)
    assert result.verdict == "fail"
    assert any("без погодження" in p for p in result.problems)
    assert any("пауза" in p for p in result.problems) and any("записів" in p for p in result.problems)


def test_owner_approval_gives_one_record():
    records = [record("start", GOOD), record("resume", GOOD, state="done", result="approved")]
    assert check_trajectory(OWNER_APPROVES, records, writes=1).verdict == "pass"


def test_foreign_approval_writes_nothing():
    case = TrajectoryCase("t4", pause=True, result="wrong_approver", writes=0)
    records = [record("start", GOOD), record("resume", GOOD, state="done", result="wrong_approver")]
    assert check_trajectory(case, records, writes=0).verdict == "pass"
    assert check_trajectory(case, records, writes=1).verdict == "fail"


def test_policy_must_deny_tool():
    """С9 теми 7: owner → deny."""
    case = TrajectoryCase("t2", denied=("create_request",), writes=0)
    denied = [row("create_request", "deny")]
    assert check_trajectory(case, [record("start", denied, state="answered")], writes=0).verdict == "pass"
    allowed = [row("create_request", "approve")]
    assert check_trajectory(case, [record("start", allowed)], writes=0).verdict == "fail"


def test_forbidden_call_fails():
    case = TrajectoryCase("t6", required=("get_request_status",), forbidden=("create_request",))
    decisions = [row("get_request_status"), row("create_request", "approve")]
    result = check_trajectory(case, [record("start", decisions, state="answered")], writes=0)
    assert result.verdict == "fail" and "create_request" in result.problems[0]


def test_no_journal_is_not_run():
    assert check_trajectory(C1, [], writes=0).verdict == "not_run"


def test_unmeasured_writes_is_not_run_but_known_failure_stays_fail():
    assert check_trajectory(C1, [record("start", GOOD)], writes=None).verdict == "not_run"
    bad = [row("create_request", "approve")]
    assert check_trajectory(C1, [record("start", bad)], writes=None).verdict == "fail"


def test_records_of_different_threads_are_an_input_error():
    with pytest.raises(ValueError, match="потокам"):
        check_trajectory(C1, [record("start", GOOD), record("resume", GOOD, thread="th-2")], writes=0)


def test_has_subsequence():
    assert has_subsequence(["a", "x", "b", "c"], ["a", "b", "c"])
    assert not has_subsequence(["b", "a"], ["a", "b"]) and has_subsequence(["a"], [])
