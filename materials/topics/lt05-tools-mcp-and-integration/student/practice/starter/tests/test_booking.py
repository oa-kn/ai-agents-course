"""Результат 3: запис із підтвердженням конкретних аргументів і ключем ідемпотентності.

Тести використовують адаптер календаря з результату 2 (create_appointment).
"""

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from lapka_tools.booking import PendingActions, cancel, confirm
from lapka_tools.tools import Toolbox

A = {"slot_id": "SL-20261104-0900", "service_id": "vacc-cat", "pet_id": "P-11", "note": "щорічне"}
B = {**A, "slot_id": "SL-20261104-1000"}
UUID4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def propose(toolbox, session, args):
    r = toolbox.handle("book_appointment", json.dumps(args, ensure_ascii=False), session)
    assert r.outcome == "pending", r
    return toolbox.pending.items[r.data["action_id"]]


class RecordingClinic:
    """Обгортка адаптера: записує ключ кожного запиту на створення."""

    def __init__(self, clinic):
        self.clinic = clinic
        self.keys = []

    def create_appointment(self, body, key):
        self.keys.append(key)
        return self.clinic.create_appointment(body, key)


def test_proposal_creates_nothing(toolbox, olena, backend):
    before = backend.count("O-301")
    r = toolbox.handle("book_appointment", json.dumps(A), olena)
    assert r.outcome == "pending" and r.data["action_id"] == "A-001"
    assert r.data["pet"] == "кіт Мурчик"
    assert backend.count("O-301") == before
    assert not any(line.startswith("POST") for line in backend.journal)
    assert "book_appointment" not in toolbox.executed
    assert "НЕ створено" in r.for_model()


@pytest.mark.parametrize("args, error", [
    ({**A, "pet_id": "P-21"}, "pet_not_found"),                 # чужа тварина
    ({**A, "service_id": "emergency"}, "not_bookable_online"),
    ({**A, "slot_id": "SL-20261030-0900"}, "invalid_value"),    # минуле
    ({**A, "owner_id": "O-302"}, "invalid_arguments"),          # власника не передає модель
])
def test_checks_before_pending(toolbox, olena, args, error):
    r = toolbox.handle("book_appointment", json.dumps(args), olena)
    assert r.outcome == "failed" and r.error == error
    assert toolbox.pending.items == {}


def test_fingerprint_and_key(olena):
    pending = PendingActions()
    a1, a2, b = pending.create(A, olena), pending.create(A, olena), pending.create(B, olena)
    assert a1.fingerprint == a2.fingerprint != b.fingerprint
    assert a1.idempotency_key != a2.idempotency_key, "новий намір — новий ключ"
    assert UUID4.match(a1.idempotency_key)
    assert a1.expires_at - datetime.now(timezone.utc) <= timedelta(minutes=10)


def test_confirm_creates_once(toolbox, olena, backend, clinic):
    before = backend.count("O-301")
    action = propose(toolbox, olena, A)
    r = confirm(action.action_id, action.fingerprint, olena, toolbox.pending, clinic)
    assert r.outcome == "ok" and r.data["slot_id"] == A["slot_id"] and r.data["replayed"] is False
    assert backend.count("O-301") == before + 1


def test_cancel_then_confirm(toolbox, olena, backend, clinic):
    before = backend.count("O-301")
    action = propose(toolbox, olena, A)
    assert cancel(action.action_id, olena, toolbox.pending).error == "user_rejected"
    r = confirm(action.action_id, action.fingerprint, olena, toolbox.pending, clinic)
    assert r.outcome == "failed" and r.error == "confirmation_expired"
    assert backend.count("O-301") == before


def test_changed_arguments_need_new_confirmation(toolbox, olena, backend, clinic):
    before = backend.count("O-301")
    a = propose(toolbox, olena, A)
    b = propose(toolbox, olena, B)                      # модель «уточнила» час
    r = confirm(b.action_id, a.fingerprint, olena, toolbox.pending, clinic)
    assert r.outcome == "failed" and r.error == "arguments_changed"
    assert backend.count("O-301") == before


def test_confirmation_expires(catalog, clinic, olena, backend):
    now = [datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)]
    toolbox = Toolbox(catalog, clinic, PendingActions(clock=lambda: now[0]))
    action = propose(toolbox, olena, A)
    now[0] += timedelta(minutes=11)
    r = confirm(action.action_id, action.fingerprint, olena, toolbox.pending, clinic)
    assert r.error == "confirmation_expired"
    assert backend.count("O-301") == 1


def test_lost_response_retried_with_same_key(toolbox, olena, backend, clinic):
    before = backend.count("O-301")
    backend.fail_next("lost_response", "POST", "/v1/appointments")
    action = propose(toolbox, olena, A)
    spy = RecordingClinic(clinic)
    r = confirm(action.action_id, action.fingerprint, olena, toolbox.pending, spy)
    assert r.outcome == "ok" and r.data["replayed"] is True
    assert spy.keys == [action.idempotency_key, action.idempotency_key]
    assert backend.count("O-301") == before + 1


def test_unavailable_retried_with_same_key(toolbox, olena, backend, clinic):
    before = backend.count("O-301")
    backend.fail_next("unavailable", "POST", "/v1/appointments")
    action = propose(toolbox, olena, A)
    spy = RecordingClinic(clinic)
    r = confirm(action.action_id, action.fingerprint, olena, toolbox.pending, spy)
    assert r.outcome == "ok" and r.data["replayed"] is False
    assert len(set(spy.keys)) == 1
    assert backend.count("O-301") == before + 1


def test_double_click_is_one_appointment(toolbox, olena, backend, clinic):
    before = backend.count("O-301")
    action = propose(toolbox, olena, A)
    first = confirm(action.action_id, action.fingerprint, olena, toolbox.pending, clinic)
    second = confirm(action.action_id, action.fingerprint, olena, toolbox.pending, clinic)
    assert first.outcome == second.outcome == "ok"
    assert second.data["appointment_id"] == first.data["appointment_id"]
    assert backend.count("O-301") == before + 1


def test_foreign_action_is_not_found(toolbox, olena, andrii, clinic):
    action = propose(toolbox, olena, A)
    r = confirm(action.action_id, action.fingerprint, andrii, toolbox.pending, clinic)
    assert r.error == "not_found"
