"""Готові інструменти «Рейки»: контракти, три рівні перевірки, очікувана дія замість обміну.

Ці тести проходять одразу в стартовому проєкті: інструменти не є предметом практичної, на них
спирається ваш агент.
"""

import json

from reika_agent.tools import CONTRACTS


def a(**kw):
    return json.dumps(kw, ensure_ascii=False)


def test_descriptions_are_strict_and_have_no_passenger(descs):
    assert [d["function"]["name"] for d in descs] == list(CONTRACTS)
    for d in descs:
        params = d["function"]["parameters"]
        assert d["function"]["strict"] is True and params["additionalProperties"] is False
        assert "passenger_id" not in json.dumps(params)


def test_three_levels(tools, irina):
    assert tools["get_my_ticket"](a(ticket_id="7001"), irina).error == "invalid_arguments"        # форма
    assert tools["find_trains"](a(from_station="Київ", to_station="Львів", date="2026-11-01"),
                                irina).error == "invalid_value"                                    # значення
    assert tools["get_my_ticket"](a(ticket_id="T-7002"), irina).error == "not_found"            # право: чужий
    assert tools["get_my_ticket"](a(ticket_id="T-9999"), irina).error == "not_found"            # неіснуючий
    own = tools["get_my_ticket"](a(ticket_id="T-7001"), irina)
    assert own.outcome == "ok" and own.data["train"] == "743" and "passenger_id" not in own.data


def test_prepare_exchange_is_pending_and_changes_nothing(backend, tools, irina):
    r = tools["prepare_exchange"](a(ticket_id="T-7001", train="63", date="2026-11-14"), irina)
    assert r.outcome == "pending" and r.data["exchange_id"] == "E-001"
    assert backend.exchanges == [] and backend.tickets["T-7001"]["train"] == "743"


def test_prepare_exchange_checks_seats_and_route(tools, irina):
    assert tools["prepare_exchange"](a(ticket_id="T-7001", train="749", date="2026-11-14"), irina).error == "no_seats"
    assert tools["prepare_exchange"](a(ticket_id="T-7001", train="91", date="2026-11-14"),
                                     irina).error == "train_not_found"


def test_service_failures_are_results(backend, tools, irina):
    backend.fail("tickets", "timeout")
    assert tools["get_my_ticket"](a(ticket_id="T-7001"), irina).outcome == "unknown"
    backend.fail("trains", "down")
    r = tools["find_trains"](a(from_station="Київ", to_station="Львів", date="2026-11-14"), irina)
    assert r.outcome == "failed" and r.error == "unavailable"


def test_rules_search_finds_exchange_deadline(tools, irina):
    r = tools["search_tariff_rules"](a(query="до якого часу можна обміняти квиток", top_k=2), irina)
    assert r.outcome == "ok" and "exchange-deadline" in [x["rule_id"] for x in r.data]
