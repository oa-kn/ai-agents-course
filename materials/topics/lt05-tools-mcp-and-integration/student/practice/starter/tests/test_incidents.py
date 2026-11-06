"""Інциденти бота версії 0: імітація відтворює їх, а ваше рішення виправляє всі (те саме, що check.py)."""

from lapka_tools import incidents
from lapka_tools.clinic_api import ClinicBackend


def test_version_0_reproduces_incidents():
    b = ClinicBackend()
    leak = incidents.run_naive(b, [("get_appointment", {"appointment_id": "AP-1042", "owner_id": "O-301"})])[0]
    assert "Кеша" in leak

    b = ClinicBackend()
    incidents.run_naive(b, [("cancel_all_appointments", {})])
    assert b.count() == 0

    b = ClinicBackend()
    b.fail_next("unavailable", "GET", "/v1/slots", times=5)
    assert incidents.run_naive(b, [("find_free_slots", {"service_id": "vacc-dog", "day": "2026-11-04"})]) == ["[]"]

    b = ClinicBackend()
    b.fail_next("lost_response", "POST", "/v1/appointments")
    incidents.run_naive(b, [("book_appointment", incidents.NAIVE_BOOK)])
    assert b.count("O-301") == 3, "один запис був, два додав бот: дублікат"


def test_all_incidents_fixed():
    rows = incidents.run_all()
    failed = [f"{r.id}. {r.title}: {r.solution}" for r in rows if not r.ok]
    assert not failed, "\n".join(failed)
