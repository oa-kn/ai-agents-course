"""Результат 2, частина 2: адаптер календаря — обмеження часу, три результати, обмежений повтор читання."""

from datetime import date

from lapka_tools.clinic_client import make_http

BODY = {"owner_id": "O-301", "pet_id": "P-11", "service_id": "vacc-cat", "slot_id": "SL-20261104-0900", "note": ""}
DAY = date(2026, 11, 4)


def posts(backend):
    return [line for line in backend.journal if line.startswith("POST")]


def test_timeouts_are_set():
    t = make_http().timeout
    assert t.connect == 2.0 and t.read == 5.0


def test_free_slots_ok(clinic):
    r = clinic.free_slots("vacc-cat", DAY)
    assert r.outcome == "ok" and len(r.data) == 5 and clinic.attempts == 1


def test_temporary_failure_then_success(clinic, backend):
    backend.fail_next("unavailable", "GET", "/v1/slots", times=2)
    r = clinic.free_slots("vacc-cat", DAY)
    assert r.outcome == "ok"
    assert clinic.attempts == 3 and clinic.pauses == [0.5, 1.0], "пауза росте вдвічі"


def test_outage_is_not_an_empty_list(clinic, backend):
    backend.fail_next("unavailable", "GET", "/v1/slots", times=5)
    r = clinic.free_slots("vacc-cat", DAY)
    assert r.outcome == "failed" and r.error == "unavailable"
    assert r.data is None, "недоступний календар — не «вільних вікон немає»"
    assert clinic.attempts == 3 and len(clinic.pauses) == 2


def test_connection_error_is_retried(clinic, backend):
    backend.fail_next("connect", "GET", "/v1/appointments")
    r = clinic.appointment("AP-1041")
    assert r.outcome == "ok" and clinic.attempts == 2


def test_lost_read_response_is_retried(clinic, backend):
    backend.fail_next("lost_response", "GET", "/v1/slots")
    r = clinic.free_slots("vacc-cat", DAY)
    assert r.outcome == "ok" and clinic.attempts == 2, "читання не змінює стану: повтор безпечний"


def test_final_errors_are_not_retried(clinic, backend):
    r = clinic.appointment("AP-9999")
    assert r.outcome == "failed" and r.error == "not_found"
    assert clinic.attempts == 1 and len(backend.journal) == 1


def test_create_ok(clinic, backend):
    before = backend.count("O-301")
    r = clinic.create_appointment(BODY, "key-1")
    assert r.outcome == "ok" and r.data["replayed"] is False and r.data["appointment_id"] == "AP-1050"
    assert backend.count("O-301") == before + 1


def test_lost_create_response_is_unknown_not_failed(clinic, backend):
    before = backend.count("O-301")
    backend.fail_next("lost_response", "POST", "/v1/appointments")
    r = clinic.create_appointment(BODY, "key-1")
    assert r.outcome == "unknown"
    assert backend.count("O-301") == before + 1, "запис створено, хоча відповіді немає"


def test_create_without_connection_is_failed(clinic, backend):
    before = backend.count("O-301")
    backend.fail_next("connect", "POST", "/v1/appointments")
    r = clinic.create_appointment(BODY, "key-1")
    assert r.outcome == "failed" and r.error == "unavailable"
    assert backend.count("O-301") == before


def test_adapter_never_repeats_create_itself(clinic, backend):
    backend.fail_next("unavailable", "POST", "/v1/appointments")
    r = clinic.create_appointment(BODY, "key-1")
    assert r.outcome == "failed" and r.error == "unavailable"
    assert len(posts(backend)) == 1


def test_slot_taken(clinic):
    r = clinic.create_appointment({**BODY, "slot_id": "SL-20261103-1000"}, "key-1")
    assert r.outcome == "failed" and r.error == "slot_taken"


def test_same_key_replays_other_body_conflicts(clinic, backend):
    before = backend.count("O-301")
    first = clinic.create_appointment(BODY, "key-1")
    again = clinic.create_appointment(BODY, "key-1")
    other = clinic.create_appointment({**BODY, "slot_id": "SL-20261104-1000"}, "key-1")
    assert again.outcome == "ok" and again.data["replayed"] is True
    assert again.data["appointment_id"] == first.data["appointment_id"]
    assert other.outcome == "failed" and other.error == "idempotency_key_conflict"
    assert backend.count("O-301") == before + 1
