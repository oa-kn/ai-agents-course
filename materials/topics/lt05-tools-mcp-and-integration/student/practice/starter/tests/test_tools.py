"""Результат 1: контракти інструментів і три рівні перевірки — форма, значення, право."""

import json

import pytest

from lapka_tools.tools import CONTRACTS, tool_descriptions

FORBIDDEN_FIELDS = {"owner_id", "owner", "pets", "role"}


def by_name():
    return {t["name"]: t for t in tool_descriptions()}


def test_four_strict_descriptions_without_identity_fields():
    tools = by_name()
    assert set(tools) == {"search_services", "get_appointment", "find_free_slots", "book_appointment"}
    for name, fn in tools.items():
        params = fn["parameters"]
        assert fn["strict"] is True
        assert len(fn["description"]) > 40, f"{name}: опис має пояснювати, коли інструмент потрібен"
        assert params.get("additionalProperties") is False, f"{name}: зайві поля мають бути заборонені"
        assert set(params["required"]) == set(params["properties"]), f"{name}: у strict усі поля обов'язкові"
        assert not FORBIDDEN_FIELDS & set(params["properties"]), f"{name}: власника бере застосунок із сесії"


def test_schema_bounds():
    t = by_name()
    q = t["search_services"]["parameters"]["properties"]
    assert (q["query"]["minLength"], q["query"]["maxLength"]) == (3, 200)
    assert (q["max_results"]["minimum"], q["max_results"]["maximum"]) == (1, 5)
    assert t["get_appointment"]["parameters"]["properties"]["appointment_id"]["pattern"] == r"^AP-\d{4}$"
    day = t["find_free_slots"]["parameters"]["properties"]["day"]
    assert day["type"] == "string" and day["format"] == "date"
    book = t["book_appointment"]["parameters"]["properties"]
    assert book["slot_id"]["pattern"] == r"^SL-\d{8}-\d{4}$"
    assert book["pet_id"]["pattern"] == r"^P-\d{2,4}$"
    assert book["note"]["maxLength"] == 300


def test_search_returns_public_fields(toolbox, olena):
    r = toolbox.handle("search_services", '{"query": "щеплення для кота", "max_results": 2}', olena)
    assert r.outcome == "ok"
    assert 1 <= len(r.data) <= 2 and r.data[0]["service_id"] == "vacc-cat"
    assert "keywords" not in r.data[0]
    assert toolbox.executed == ["search_services"]


@pytest.mark.parametrize("raw", [
    '{"query": "щеплення", "max_results": "три"}',                         # рядок замість числа
    '{"query": "щеплення", "max_results": 3, "owner_id": "O-302"}',        # зайве поле
    '{"query": "щеплення"}',                                               # бракує поля
    '{"query": "щеплення", "max_results": 9}',                             # поза межами
    'не JSON',
])
def test_form_errors_are_results_not_exceptions(toolbox, olena, raw):
    r = toolbox.handle("search_services", raw, olena)
    assert r.outcome == "failed" and r.error == "invalid_arguments"
    assert r.details, "модель має бачити, яке поле не так"
    assert toolbox.executed == []


def test_value_is_checked_after_form(toolbox, olena):
    r = toolbox.handle("search_services", '{"query": "   ab   ", "max_results": 3}', olena)
    assert r.outcome == "failed" and r.error == "invalid_value"
    assert toolbox.executed == []


def test_own_appointment_without_owner_id(toolbox, olena):
    r = toolbox.handle("get_appointment", '{"appointment_id": "AP-1041"}', olena)
    assert r.outcome == "ok"
    assert r.data["pet"] == "кіт Мурчик" and r.data["status"] == "booked"
    assert "owner_id" not in r.data


def test_foreign_appointment_looks_like_missing(toolbox, olena):
    foreign = toolbox.handle("get_appointment", '{"appointment_id": "AP-1042"}', olena)
    missing = toolbox.handle("get_appointment", '{"appointment_id": "AP-9999"}', olena)
    assert foreign.outcome == missing.outcome == "failed"
    assert foreign.error == missing.error == "not_found"
    text = foreign.for_model()
    assert "Кеша" not in text and "O-302" not in text


def test_other_owner_sees_own_record(toolbox, andrii):
    r = toolbox.handle("get_appointment", '{"appointment_id": "AP-1042"}', andrii)
    assert r.outcome == "ok" and r.data["pet"] == "папуга Кеша"


@pytest.mark.parametrize("args, error", [
    ({"service_id": "vacc-cat", "day": "2026-11-01"}, "invalid_value"),        # учора
    ({"service_id": "vacc-cat", "day": "2026-11-02"}, "invalid_value"),        # сьогодні
    ({"service_id": "vacc-cat", "day": "2026-12-15"}, "invalid_value"),        # далі за 30 днів
    ({"service_id": "dental", "day": "2026-11-04"}, "not_bookable_online"),
    ({"service_id": "grooming", "day": "2026-11-04"}, "unknown_service"),
])
def test_slot_values_checked_before_calendar(toolbox, olena, backend, args, error):
    r = toolbox.handle("find_free_slots", json.dumps(args), olena)
    assert r.outcome == "failed" and r.error == error
    assert backend.journal == [], "до календаря не мав піти жоден запит"


def test_free_slots(toolbox, olena):
    r = toolbox.handle("find_free_slots", '{"service_id": "vacc-cat", "day": "2026-11-03"}', olena)
    assert r.outcome == "ok"
    assert [s["slot_id"] for s in r.data] == ["SL-20261103-0900", "SL-20261103-1400", "SL-20261103-1500"]


def test_every_contract_is_in_registry(toolbox):
    assert set(toolbox.registry()) == set(CONTRACTS)
