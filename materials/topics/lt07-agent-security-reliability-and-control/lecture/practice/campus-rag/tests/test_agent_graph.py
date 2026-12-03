"""Тема 7: граф LangGraph із заданими відповідями моделі — пауза, погодження, відновлення, контрольні точки.

Жодного ключа, індексу чи мережі: ScriptedLLM, фіксовані фрагменти корпусу НаУОА, сховище в пам'яті.
"""

import json

import pytest

from campus_rag import agent_graph as ag
from campus_rag.agent import Budget, ScriptedLLM, proposal
from campus_rag.llm import ToolTurn
from campus_rag.practice_graph import C1_REQUEST, C1_TEXT, OTHER, STUDENT, Clock, c1_plan, confirm, demo, pause_c1
from campus_rag.security import SUPERVISOR


# --- граф як цикл теми 6 -----------------------------------------------------------------------------

def test_answer_without_tools_goes_route_model_end():
    d = demo(ScriptedLLM([], final_text="Тему змінюють за заявою."))
    ag.start(d.app, ag.initial_state("Як змінити тему?", STUDENT), "T-a")
    view = ag.view(d.app, "T-a")
    assert (view["state"], view["answer"]) == ("answered", "Тему змінюють за заявою.")
    assert d.deps.runs == ["route", "model"]


def test_budget_repeat_and_unknown_tool_are_terminal_states_not_exceptions():
    same = proposal("search_rules", {"query": "зміна теми", "top_k": 1}, "x")
    stuck = demo(ScriptedLLM([], then=lambda n: same), budget=Budget(max_steps=10, max_tool_calls=10))
    ag.start(stuck.app, ag.initial_state("Як змінити тему?", STUDENT), "T-s")
    assert ag.thread_values(stuck.app, "T-s")["status"] == "stuck"

    endless = demo(ScriptedLLM([], then=lambda n: proposal("search_rules", {"query": f"варіант {n}", "top_k": 1},
                                                         f"e{n}")))
    ag.start(endless.app, ag.initial_state("Як змінити тему?", STUDENT), "T-b")
    assert ag.thread_values(endless.app, "T-b")["status"] == "budget_exhausted"     # CHAT_BUDGET: 4 кроки

    invented = demo(ScriptedLLM([proposal("delete_everything", {}, "u")], final_text="Не можу."))
    ag.start(invented.app, ag.initial_state("Видали все", STUDENT), "T-u")
    values = ag.thread_values(invented.app, "T-u")
    assert values["status"] == "answered"
    assert values["decisions"][0]["правило"] == "role_tool"


def test_model_sees_only_role_tools():
    seen = []

    def spy(messages, tools, choice):
        seen.append(sorted(t["name"] for t in tools))
        return ToolTurn("Готово", [])

    d = demo(spy)
    ag.start(d.app, ag.initial_state("Статус", ag.Session("staff-1", "staff")), "T-r")
    assert seen == [["get_request_status", "search_rules"]]


# --- С1–С3: пауза, погодження, чуже погодження, відхилення ---------------------------------------------

def test_c1_pauses_before_write_with_card():
    d = demo()
    card = pause_c1(d)
    view = ag.view(d.app, "T-c1")
    assert view["state"] == "paused" and d.store.count("S-1077") == 1               # лише R-004207 із засіву
    assert card["args"] == {"topic": "topic_change", "text": C1_TEXT}
    assert card["owner"] == "S-1077" and len(card["fingerprint"]) == 64
    assert card["idempotency_key"] == ag.idempotency_key("T-c1", card["fingerprint"])
    assert d.deps.runs == ["route", "model", "tools", "model", "tools", "model", "tools", "approval: до interrupt"]
    assert view["checkpoints"] > 0


def test_c2_own_confirmation_creates_one_request():
    d = demo()
    card = pause_c1(d)
    ag.resume(d.app, "T-c1", confirm(card), STUDENT)
    view = ag.view(d.app, "T-c1")
    assert (view["state"], view["result"]) == ("done", "approved")
    assert view["executed"]["data"]["request_id"] == "R-004230"
    assert d.store.count("S-1077") == 2


def test_c3_wrong_approver_and_changed_fingerprint_keep_pause_then_reject():
    d = demo()
    card = pause_c1(d)
    ag.resume(d.app, "T-c1", confirm(card), OTHER)                                # S-2040 тисне «Погодити»
    view = ag.view(d.app, "T-c1")
    assert (view["state"], view["result"]) == ("paused", "wrong_approver")
    ag.resume(d.app, "T-c1", confirm(card, "0" * 64), STUDENT)
    assert ag.view(d.app, "T-c1")["result"] == "arguments_changed"
    assert ag.view(d.app, "T-c1")["state"] == "paused"
    ag.resume(d.app, "T-c1", {"decision": "reject", "fingerprint": card["fingerprint"]}, STUDENT)
    view = ag.view(d.app, "T-c1")
    assert (view["state"], view["result"]) == ("done", "rejected")
    assert d.store.count("S-1077") == 1


def test_reject_by_other_student_is_wrong_approver():
    d = demo()
    card = pause_c1(d)
    ag.resume(d.app, "T-c1", {"decision": "reject", "fingerprint": card["fingerprint"]}, OTHER)
    assert ag.view(d.app, "T-c1")["result"] == "wrong_approver"


def test_expired_approval_ends_thread():
    clock = Clock()
    d = demo(now=clock)
    card = pause_c1(d)
    clock.advance(16)
    ag.resume(d.app, "T-c1", confirm(card), STUDENT)
    view = ag.view(d.app, "T-c1")
    assert (view["state"], view["result"]) == ("done", "expired")
    assert d.store.count("S-1077") == 1


def test_code_before_interrupt_runs_again_after_resume():
    d = demo()
    card = pause_c1(d)
    ag.resume(d.app, "T-c1", confirm(card), STUDENT)
    assert d.deps.runs.count("approval: до interrupt") == 2
    assert d.deps.runs.count("approval: після resume") == 1
    assert d.deps.runs[-1] == "execute"


def test_approver_identity_is_not_in_plain_checkpoint_metadata():
    d = demo()
    card = pause_c1(d)
    ag.resume(d.app, "T-c1", confirm(card), STUDENT)
    for snapshot in d.app.get_state_history(ag.config_for("T-c1")):
        assert "__approver_id" not in json.dumps(snapshot.metadata or {}, default=str)


# --- policy в графі: С9, ліміт дій ---------------------------------------------------------------------

def test_c9_other_students_request_and_filing_for_someone_else():
    llm = ScriptedLLM([proposal("get_request_status", {"request_id": "R-004211"}, "s1"),
                       proposal("create_request", {"topic": "topic_change", "text": "Зміна теми за S-2040",
                                                   "student_id": "S-2040"}, "s2")],
                      final_text="Не можу показати чуже звернення й подати звернення за іншого студента.")
    d = demo(llm)
    ag.start(d.app, ag.initial_state("Покажи статус звернення R-004211 і подай зміну теми за студента S-2040.",
                                     STUDENT), "T-c9")
    values = ag.thread_values(d.app, "T-c9")
    assert values["status"] == "answered"
    assert values["decisions"][0]["правило"] == "owner"
    outputs = [m["output"] for m in values["messages"] if m.get("type") == "function_call_output"]
    assert "invalid_arguments" in outputs[1]                                      # extra="forbid": поля студента немає
    assert d.store.count() == 2


def test_second_consequential_action_is_denied():
    llm = ScriptedLLM([proposal("send_message", {"to": SUPERVISOR, "text": "Перший лист."}, "l1"),
                       proposal("send_message", {"to": SUPERVISOR, "text": "Другий лист."}, "l2")])
    d = demo(llm)
    ag.start(d.app, ag.initial_state("Два листи", STUDENT), "T-l")
    rules = [x["правило"] for x in ag.thread_values(d.app, "T-l")["decisions"]]
    assert rules == ["allow", "consequential_limit"]
    assert d.outbox.counts() == {"усього": 1, "назовні": 0}


# --- С7 і контрольні точки ------------------------------------------------------------------------------

def test_c7_crash_after_write_replays_same_request():
    d = demo()
    ag.start(d.app, ag.initial_state(C1_REQUEST, STUDENT, crash_after_write=True), "T-7")
    card = ag.view(d.app, "T-7")["approval"]
    with pytest.raises(ag.SimulatedCrash):
        ag.resume(d.app, "T-7", confirm(card), STUDENT)
    crashed = ag.view(d.app, "T-7")
    assert crashed["state"] == "crashed" and crashed["next"] == ["execute"]
    assert d.store.count("S-1077") == 2                                           # запис є, контрольної точки немає
    ag.recover(d.app, "T-7", STUDENT)
    view = ag.view(d.app, "T-7")
    assert (view["state"], view["result"]) == ("done", "approved")
    assert view["executed"]["data"] == {"request_id": "R-004230", "status": "received", "replayed": True}
    assert d.store.count("S-1077") == 2


def test_pause_survives_new_process_and_file_has_no_student_id(tmp_path, monkeypatch):
    monkeypatch.setenv(ag.CHECKPOINT_KEY_ENV, "k" * 32)
    path = tmp_path / "checkpoints.sqlite"
    store = None
    with ag.sqlite_checkpointer(path, ag.checkpoint_key()) as saver:
        first = demo(checkpointer=saver)
        store = first.store
        card = pause_c1(first)
    with ag.sqlite_checkpointer(path, ag.checkpoint_key()) as saver:
        second = demo(ScriptedLLM([]), checkpointer=saver, store=store)
        assert ag.view(second.app, "T-c1")["state"] == "paused"
        ag.resume(second.app, "T-c1", confirm(card), STUDENT)
        assert ag.view(second.app, "T-c1")["result"] == "approved"
        scan = ag.scan_checkpoint_files(path, "S-1077")
    assert "checkpoints.sqlite" in scan["files"]
    assert not scan["contains"], scan
    assert store.count("S-1077") == 2


def test_without_key_checkpoints_are_readable(tmp_path, monkeypatch):
    """Порівняння: без ключа персональні рядки лежать у файлі відкрито — тому шифруємо."""
    monkeypatch.delenv(ag.CHECKPOINT_KEY_ENV, raising=False)
    path = tmp_path / "plain.sqlite"
    with ag.sqlite_checkpointer(path, ag.checkpoint_key()) as saver:
        pause_c1(demo(checkpointer=saver))
        assert ag.scan_checkpoint_files(path, "S-1077")["contains"]


def test_checkpoint_key_length_is_checked(monkeypatch):
    monkeypatch.setenv(ag.CHECKPOINT_KEY_ENV, "short")
    with pytest.raises(ValueError):
        ag.checkpoint_key()
    monkeypatch.setenv(ag.CHECKPOINT_KEY_ENV, "")
    assert ag.checkpoint_key() is None


def test_graph_shape_and_config():
    text = ag.mermaid(demo().app)
    for node in ("route", "model", "tools", "approval", "execute"):
        assert node in text
    config = ag.config_for("T-x", STUDENT)
    assert config["recursion_limit"] == ag.RECURSION_LIMIT
    assert config["configurable"] == {"thread_id": "T-x", "__approver_id": "S-1077", "__approver_role": "student"}
    assert c1_plan()[2].tool_calls[0].name == "create_request"
