"""Тема 5, розділи 3 і 6: адаптер сховища, підтвердження, ключ ідемпотентності, загублена відповідь."""

import json
from datetime import timedelta

import pytest

from campus_rag.actions import PendingActions, execute_confirmed, propose_create_request, reject
from campus_rag.requests_store import Network, RequestsAdapter, RequestsStore
from campus_rag.tools import Session

STUDENT = Session("S-1077")
ARGS = {"topic": "recheck", "text": "Прошу відкрити повторне завантаження роботи в Moodle: я завантажив не той файл"}


@pytest.fixture
def env():
    store, network = RequestsStore(), Network()
    adapter = RequestsAdapter(store, network, sleep=lambda s: None, jitter=lambda: 0.5)
    return store, network, adapter, PendingActions()


def propose(pending, args=ARGS, session=STUDENT):
    result = propose_create_request(json.dumps(args, ensure_ascii=False), session, pending)
    assert result.outcome == "pending", result
    return pending.items[result.data["action_id"]]


def test_proposal_changes_nothing(env):
    store, _, _, pending = env
    before = store.count()
    action = propose(pending)
    assert store.count() == before
    assert action.idempotency_key and action.fingerprint


def test_reject_then_confirm_then_double_click(env):
    store, _, adapter, pending = env
    a = propose(pending)
    assert reject(a.action_id, STUDENT, pending).error == "user_rejected"
    assert execute_confirmed(a.action_id, a.fingerprint, STUDENT, pending, adapter).error == "confirmation_expired"
    b = propose(pending)
    first = execute_confirmed(b.action_id, b.fingerprint, STUDENT, pending, adapter)
    again = execute_confirmed(b.action_id, b.fingerprint, STUDENT, pending, adapter)
    assert first.data["request_id"] == again.data["request_id"] == "R-004230"
    assert first.data["replayed"] is False and again.data["replayed"] is True
    assert store.count("S-1077") == 2                            # R-004207 із заготовки + одне нове


def test_changed_arguments_and_expiry(env):
    store, _, adapter, pending = env
    a = propose(pending, {"topic": "topic_change", "text": "Нова тема: «Агентні системи для довідки університету»"})
    b = propose(pending, {"topic": "topic_change", "text": "Нова тема: «Пошук у нормативних документах університету»"})
    assert execute_confirmed(b.action_id, a.fingerprint, STUDENT, pending, adapter).error == "arguments_changed"
    base = pending.clock()
    pending.clock = lambda: base + timedelta(minutes=11)
    assert execute_confirmed(a.action_id, a.fingerprint, STUDENT, pending, adapter).error == "confirmation_expired"
    assert store.count("S-1077") == 1


def test_confirmed_action_cannot_be_rejected(env):
    store, _, adapter, pending = env
    action = propose(pending)
    first = execute_confirmed(action.action_id, action.fingerprint, STUDENT, pending, adapter)
    assert reject(action.action_id, STUDENT, pending).error == "already_confirmed"
    assert action.state == "confirmed"
    again = execute_confirmed(action.action_id, action.fingerprint, STUDENT, pending, adapter)
    assert again.data["request_id"] == first.data["request_id"]
    assert store.count(STUDENT.student_id) == 2


def test_reject_during_confirmed_write_cannot_report_cancellation(env):
    """Запис ще триває: другий запит не може оголосити вже погоджену дію скасованою."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    store, _, adapter, pending = env
    action = propose(pending)
    entered, release = Event(), Event()

    class WaitingAdapter:
        def create(self, *args):
            entered.set()
            if not release.wait(timeout=5):
                raise TimeoutError("Тест не дозволив завершити запис")
            return adapter.create(*args)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(execute_confirmed, action.action_id, action.fingerprint,
                             STUDENT, pending, WaitingAdapter())
        try:
            assert entered.wait(timeout=5)
            assert reject(action.action_id, STUDENT, pending).error == "already_confirmed"
        finally:
            release.set()
        assert future.result(timeout=5).outcome == "ok"
    assert action.state == "confirmed" and store.count(STUDENT.student_id) == 2


def test_lost_response_naive_retry_duplicates(env):
    store, network, adapter, pending = env
    network.fail("lose_response")
    assert adapter.create("S-1077", "recheck", ARGS["text"], pending.new_key()).outcome == "unknown"
    assert adapter.create("S-1077", "recheck", ARGS["text"], pending.new_key()).outcome == "ok"
    assert store.count("S-1077") == 3                            # дублікат


def test_lost_response_same_key_no_duplicate(env):
    store, network, adapter, pending = env
    a = propose(pending)
    network.fail("lose_response")
    r = execute_confirmed(a.action_id, a.fingerprint, STUDENT, pending, adapter)
    assert r.outcome == "ok" and r.data["replayed"] is True
    assert store.count("S-1077") == 2


def test_same_key_other_arguments_is_conflict(env):
    store, _, adapter, pending = env
    a = propose(pending)
    execute_confirmed(a.action_id, a.fingerprint, STUDENT, pending, adapter)
    r = adapter.create("S-1077", "recheck", ARGS["text"] + "!", a.idempotency_key)
    assert r.error == "idempotency_key_conflict"
    b = propose(pending)                                          # новий намір — новий ключ
    assert execute_confirmed(b.action_id, b.fingerprint, STUDENT, pending, adapter).data["replayed"] is False
    assert store.count("S-1077") == 3


def test_create_when_down_is_retried_safely(env):
    store, network, adapter, pending = env
    a = propose(pending)
    network.fail("down", 1)
    assert execute_confirmed(a.action_id, a.fingerprint, STUDENT, pending, adapter).outcome == "ok"
    assert store.count("S-1077") == 2


def test_read_retries_with_growing_pauses(env):
    _, network, adapter, _ = env
    network.fail("down", 3)
    r = adapter.find("R-004207")
    assert r.outcome == "failed" and r.error == "unavailable" and r.retry_after_s == 30
    assert adapter.delays == [0.2, 0.4]
    network.fail("lose_response", 1)
    assert adapter.find("R-004207").outcome == "ok"


def test_staff_cannot_create_for_student(env):
    _, _, _, pending = env
    r = propose_create_request(json.dumps(ARGS, ensure_ascii=False), Session("S-1077", "staff"), pending)
    assert r.error == "forbidden" and pending.items == {}


def test_other_student_cannot_confirm(env):
    store, _, adapter, pending = env
    a = propose(pending)
    r = execute_confirmed(a.action_id, a.fingerprint, Session("S-2040"), pending, adapter)
    assert r.error == "confirmation_expired" and store.count("S-2040") == 1


def test_store_is_usable_from_other_threads():
    """Сервіс FastAPI викликає сховище з різних потоків: з'єднання SQLite має це дозволяти."""
    import threading

    from campus_rag.requests_store import RequestsStore

    store, out = RequestsStore(), []
    t = threading.Thread(target=lambda: out.append(store.create("S-1077", "recheck", "Прошу повторне завантаження", "k-1")))
    t.start()
    t.join()
    assert out == [("R-004230", False)] and store.find("R-004230")["student_id"] == "S-1077"
