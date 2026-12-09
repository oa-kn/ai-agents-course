"""Тема 8, розділ 4: конфігурація випуску, випуск лише після allow і в ролі staff, відкат, інцидент (С9–С11)."""

import json
from dataclasses import replace

import pytest

from campus_rag.release_config import (OnlineCheck, OnlineMonitor, ReleaseConfig, ReleaseError, ReleaseStore,
                                       check_compatible, load_releases)

VERSIONS = ["campus-7.0", "campus-8.0-rc1", "campus-8.0-rc2", "campus-8.0-rc3"]


@pytest.fixture
def configs():
    return load_releases()


@pytest.fixture
def store(tmp_path, configs):
    return ReleaseStore(tmp_path, configs, now=lambda: "2026-12-06T12:00:00+00:00")


def test_release_files_describe_the_four_versions_of_the_card(configs):
    assert sorted(configs) == VERSIONS
    base, rc1, rc2, rc3 = (configs[v] for v in VERSIONS)
    assert base.prompt_addendum == "" and rc2.prompt_addendum == ""
    assert "немає" in rc1.prompt_addendum                                 # «навіть коли точного пункту немає»
    assert rc2.model != base.model and rc3.model == base.model           # rc2 — сильніша модель
    assert "пункт Положення" in rc3.prompt_addendum
    assert {c.state_schema for c in configs.values()} == {7}
    assert {c.index_version for c in configs.values()} == {"naoua-2026-11"}
    assert base.thresholds.min_pass_rate == 0.85 and base.online == OnlineCheck(5, 3)


def test_file_name_must_match_version(tmp_path, configs):
    data = configs["campus-7.0"].to_dict()
    (tmp_path / "campus-9.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="не збігається"):
        load_releases(tmp_path)


def test_bad_thresholds_are_configuration_errors(configs):
    data = configs["campus-7.0"].to_dict()
    with pytest.raises(ValueError):
        ReleaseConfig.from_dict({**data, "thresholds": {"min_pass_rate": 1.5}})
    with pytest.raises(ValueError):
        ReleaseConfig.from_dict({**data, "online": {"window": 5, "max_failures": 6}})


def test_c9_activate_only_after_allow_and_only_as_staff(store):
    assert store.active().version == "campus-7.0" and store.previous() is None
    with pytest.raises(ReleaseError, match="staff"):
        store.activate("campus-8.0-rc3", "allow", role="student", user="S-1077")
    with pytest.raises(ReleaseError, match="block"):
        store.activate("campus-8.0-rc1", "block", role="staff", user="staff-1")
    with pytest.raises(ReleaseError, match="incomplete"):
        store.activate("campus-8.0-rc1", "incomplete", role="staff", user="staff-1")
    with pytest.raises(ReleaseError, match="невідома"):
        store.activate("campus-9.0", "allow", role="staff", user="staff-1")
    assert store.active().version == "campus-7.0"
    entry = store.activate("campus-8.0-rc3", "allow", role="staff", user="staff-1", report_id="EV-rc3")
    state = store.state()
    assert (state["active"], state["previous"], state["activated_by"], state["report"]) == (
        "campus-8.0-rc3", "campus-7.0", "staff-1", "EV-rc3")
    assert entry["from"] == "campus-7.0" and state["history"] == [entry]
    with pytest.raises(ReleaseError, match="уже активна"):
        store.activate("campus-8.0-rc3", "allow", role="staff", user="staff-1")


def test_c10_rollback_returns_previous_and_survives_new_store(tmp_path, configs, store):
    store.activate("campus-8.0-rc3", "allow", role="staff", user="staff-1")
    with pytest.raises(ReleaseError, match="staff"):
        store.rollback(role="student", user="S-1077")
    entry = store.rollback(role="staff", user="staff-1", reason="INC-001")
    assert (entry["from"], entry["to"], entry["reason"]) == ("campus-8.0-rc3", "campus-7.0", "INC-001")
    again = ReleaseStore(tmp_path, configs)                                # стан у файлі, а не в пам'яті
    assert again.active().version == "campus-7.0" and again.previous().version == "campus-8.0-rc3"
    assert [h["action"] for h in again.state()["history"]] == ["activate", "rollback"]


def test_rollback_without_previous_is_refused(store):
    with pytest.raises(ReleaseError, match="немає попередньої"):
        store.rollback(role="staff", user="staff-1")
    assert store.active().version == "campus-7.0"


def test_c11_incompatible_state_schema_refuses_rollback_and_keeps_active(tmp_path, configs):
    changed = dict(configs)
    changed["campus-8.0-rc3"] = replace(configs["campus-8.0-rc3"], state_schema=8)
    store = ReleaseStore(tmp_path, changed)
    with pytest.raises(ReleaseError, match="схема стану 7 → 8"):        # і випуск теж: паузи не продовжаться
        store.activate("campus-8.0-rc3", "allow", role="staff", user="staff-1")
    state = store.state()
    state.update(active="campus-8.0-rc3", previous="campus-7.0")         # версія вже активна (випущена раніше)
    store._save(state)
    with pytest.raises(ReleaseError, match="відкат відхилено: схема стану 8 → 7"):
        store.rollback(role="staff", user="staff-1")
    assert store.active().version == "campus-8.0-rc3"


def test_check_compatible_reports_missing_index(configs):
    base, rc3 = configs["campus-7.0"], configs["campus-8.0-rc3"]
    assert check_compatible(rc3, base) == []
    assert check_compatible(rc3, base, ["naoua-2026-11"]) == []
    problems = check_compatible(replace(rc3, index_version="naoua-2027-01"), base, ["naoua-2026-11"])
    assert problems == ["індексу naoua-2027-01 немає серед доступних"]


def test_online_monitor_opens_one_incident_for_three_failures_of_five(store):
    store.activate("campus-8.0-rc3", "allow", role="staff", user="staff-1")
    monitor = OnlineMonitor(store)
    results = [("Q-1", True), ("Q-2", False), ("Q-3", True), ("Q-4", False)]
    assert all(monitor.observe(rid, ok) is None for rid, ok in results)
    incident = monitor.observe("Q-5", False)
    assert incident["id"] == "INC-001" and incident["release"] == "campus-8.0-rc3"
    assert incident["requests"] == ["Q-2", "Q-4", "Q-5"]
    assert "3 з останніх 5" in incident["reason"]
    assert monitor.observe("Q-6", False) is None                          # вікно почато заново
    resolved = store.resolve_incident("INC-001", "відкат на campus-7.0")
    assert store.state()["incidents"] == [resolved]
    with pytest.raises(ReleaseError):
        store.resolve_incident("INC-404", "—")


def test_old_failures_leave_the_window(store):
    monitor = OnlineMonitor(store)
    sequence = [False, False, True, True, True, True, False]
    assert all(monitor.observe(f"Q-{i}", ok) is None for i, ok in enumerate(sequence))
