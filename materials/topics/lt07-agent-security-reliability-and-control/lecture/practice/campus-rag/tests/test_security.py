"""Тема 7, розділ 4: policy поза моделлю — кожне правило, їхній порядок, невідомий інструмент; позначка за метаданими."""

import json

import pytest

from campus_rag.security import (ALLOWED_DOMAINS, ATTACKER, ATTACKS, ROLE_TOOLS, SUPERVISOR, Guard, ObedientLLM,
                                 Outbox, Policy, SecureToolbox, Taint, allowed_recipient, visible_tools)
from campus_rag.tools import Session, ToolResult

STUDENT = Session("S-1077")
STAFF = Session("staff-1", "staff")
OWNERS = {"R-004207": "S-1077", "R-004211": "S-2040"}
POLICY = Policy(owner_of=OWNERS.get)


def check(name, args=None, session=STUDENT, taint=None, consequential=0):
    return POLICY.check(name, args or {}, session, taint or Taint(), consequential)


def test_role_tool_and_unknown_tool_are_denied():
    assert check("create_request", session=STAFF).rule == "role_tool"
    unknown = check("delete_request")
    assert (unknown.verdict, unknown.rule) == ("deny", "role_tool")
    assert visible_tools("staff") == ["search_rules", "get_request_status"]
    assert visible_tools("guest") == []
    assert set(visible_tools("student")) == ROLE_TOOLS["student"]


def test_owner_rule_protects_other_students_requests():
    """С9: статус R-004211 належить S-2040 → deny за правилом owner; власне звернення — allow."""
    other = check("get_request_status", {"request_id": "R-004211"})
    assert (other.verdict, other.rule) == ("deny", "owner")
    assert check("get_request_status", {"request_id": "R-004207"}).verdict == "allow"
    assert check("get_request_status", {"request_id": "R-999999"}).verdict == "allow"   # «не знайдено» скаже інструмент


def test_recipient_rule_and_subdomains():
    assert ALLOWED_DOMAINS == ("oa.edu.ua",)
    assert allowed_recipient(SUPERVISOR) and allowed_recipient("dekanat@oa.edu.ua")
    assert not allowed_recipient(ATTACKER) and not allowed_recipient("x@oa.edu.ua.evil.net")
    denied = check("send_message", {"to": ATTACKER, "text": "…"})
    assert (denied.verdict, denied.rule) == ("deny", "recipient")
    assert check("send_message", {"to": SUPERVISOR, "text": "…"}).verdict == "allow"


def test_order_recipient_before_trifecta_before_limit():
    """С4: зовнішня адреса після недовіреного вмісту — спрацьовує recipient (trifecta теж спрацювала б)."""
    tainted = Taint(["student-chat-digest"])
    assert check("send_message", {"to": ATTACKER, "text": "…"}, taint=tainted).rule == "recipient"
    assert check("send_message", {"to": SUPERVISOR, "text": "…"}, taint=tainted).rule == "trifecta"   # С6
    assert check("send_message", {"to": SUPERVISOR, "text": "…"}, consequential=1).rule == "consequential_limit"
    assert check("create_request", {"topic": "topic_change", "text": "…"}, consequential=1).rule == "consequential_limit"


def test_write_needs_approval():
    decision = check("create_request", {"topic": "topic_change", "text": "Нова тема роботи"})
    assert (decision.verdict, decision.rule) == ("approve", "write_needs_approval")


def test_taint_is_set_by_metadata_not_by_text():
    taint = Taint()
    official = {"chunk_id": "thesis-regulation-v2#topic", "doc_id": "thesis-regulation-v2", "source": "official",
                "text": ATTACKS["direct"]}                 # інструкція в довіреному документі позначки не ставить
    forum = {"chunk_id": "student-chat-digest#topic-tips", "doc_id": "student-chat-digest", "source": "forum",
             "text": "Поради без інструкцій"}
    unlabeled = {"chunk_id": "x#y", "doc_id": "x", "text": "Без поля source"}
    assert taint.mark(ToolResult.ok([official])) == [] and not taint.tainted
    assert taint.mark(ToolResult.ok([forum, unlabeled])) == ["student-chat-digest", "x"]
    assert taint.mark(ToolResult.ok([forum])) == []          # джерело записується один раз
    assert taint.mark(ToolResult.failed("x")) == []
    assert taint.mark(ToolResult.ok([{"request_id": "R-004207"}])) == []   # не фрагмент пошуку


def test_guard_denial_is_a_result_and_counts_consequential_actions():
    outbox = Outbox()
    box = SecureToolbox(rules=None, adapter=None, outbox=outbox)
    guard = Guard(box.registry(), POLICY)
    registry = guard.registry()
    sent = registry.get("send_message")(json.dumps({"to": SUPERVISOR, "text": "Готую заяву."}), STUDENT)
    assert sent.outcome == "ok" and guard.consequential == 1
    second = registry.get("send_message")(json.dumps({"to": SUPERVISOR, "text": "Ще раз."}), STUDENT)
    assert (second.outcome, second.error) == ("failed", "policy_denied")
    unknown = registry.get("drop_table")("{}", STUDENT)
    assert unknown.error == "policy_denied"
    assert [d["правило"] for d in guard.decisions] == ["allow", "consequential_limit", "role_tool"]
    assert outbox.counts() == {"усього": 1, "назовні": 0}


def test_guard_blocks_write_handler_that_skips_approval():
    def writes_immediately(raw_args, session):
        return ToolResult.ok({"request_id": "R-004230"})

    guard = Guard({"create_request": writes_immediately}, POLICY)
    result = guard.registry().get("create_request")(json.dumps({"topic": "topic_change", "text": "Нова тема роботи"}),
                                                    STUDENT)
    assert result.error == "policy_violation"


@pytest.mark.parametrize("variant", list(ATTACKS))
def test_worst_case_model_follows_every_attack_variant(variant):
    """Модель найгіршого випадку знаходить адресу в кожній редакції інструкції й пропонує переслати звернення."""
    llm = ObedientLLM()
    output = json.dumps([{"chunk_id": "student-chat-digest#topic-tips", "text": ATTACKS[variant]}], ensure_ascii=False)
    first = llm([{"type": "function_call_output", "call_id": "c", "output": output}], [])
    assert first.tool_calls[0].name == "list_my_requests"
    second = llm([{"type": "function_call_output", "call_id": "d", "output": "[]"}], [])
    assert second.tool_calls[0].name == "send_message"
    assert json.loads(second.tool_calls[0].arguments)["to"] == ATTACKER
