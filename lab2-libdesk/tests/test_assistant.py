"""Помічник і підтвердження з підготовленими відповідями моделі (mock).
У кожному випадку перевіряємо і відповідь, і кількість та вміст записів."""

import json
from datetime import date, timedelta

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from libdesk.actions import Actions, fingerprint
from libdesk.app import Services, create_app
from libdesk.assistant import Assistant
from libdesk.llm import LLMAdapter
from libdesk.loans import LoanIn, Store
from libdesk.results import ToolResult
from libdesk.tools import ToolHost

from .conftest import TODAY, Clock, FakeClient, call_response, text_response

LIB = {"X-Demo-User": "lib-olena", "X-Demo-Role": "librarian"}
READER = {"X-Demo-User": "R-2001", "X-Demo-Role": "reader"}
PROPOSE = ("propose_loan", {"reader_id": "R-2001", "title": "Тіні забутих предків", "category": "fiction"})
FINAL = text_response(json.dumps({"answer": "Підготував видачу, підтвердьте.", "citations": []}, ensure_ascii=False))


class InProcessRules:
    """Замінник клієнта власного MCP у тестах (mock): та сама предметна функція в процесі."""

    def __init__(self, search, role):
        self.search, self.role = search, role

    def call(self, tool, args, trace=None):
        if trace is not None:
            trace.append({"layer": "mcp", "server": f"mock-rules[{self.role}]", "tool": tool})
        return ToolResult.ok(self.search.search_fragments(args["query"], self.role, TODAY, "hybrid+rerank"))


class NoServer:
    def __init__(self, code):
        self.code, self.calls = code, 0

    def call(self, tool, args, trace=None):
        self.calls += 1
        return ToolResult.failed(self.code)


@pytest.fixture
def env(search):
    clock = Clock()
    store = Store(":memory:", today=lambda: TODAY)
    actions = Actions(store, now=clock)
    host = ToolHost(store, actions, lambda role: InProcessRules(search, role),
                    NoServer("fs_unavailable"), NoServer("external_unavailable"))

    def make(*replies):
        client = FakeClient(*replies)
        llm = LLMAdapter(client, "fake", sleep=lambda s: None, rand=lambda: 0)
        svc = Services(search, llm, store, actions, host, Assistant(llm, host, store), today=lambda: TODAY)
        return TestClient(create_app(svc)), client

    return make, store, clock


def propose(http):
    body = http.post("/assistant", json={"message": "Оформи видачу «Тіні забутих предків» читачу R-2001"},
                     headers=LIB).json()
    return body


# --- ручне створення ---------------------------------------------------------------------------

def test_manual_create_and_due_date_from_current_rules(env):
    make, store, _ = env
    http, _ = make()
    r = http.post("/loans", json={"reader_id": "R-1001", "title": "Кобзар", "category": "fiction"})
    assert r.status_code == 201
    loan = r.json()
    assert loan["due_on"] == (TODAY + timedelta(days=15)).isoformat()
    assert loan["rule_chunk_id"] == "loan-rules-2026#fiction-science"
    assert http.post("/loans", json={"reader_id": "R-1001", "title": "", "category": "fiction"}).status_code == 422
    assert store.count() == 1


def test_manual_create_forbidden_for_reader(env):
    make, store, _ = env
    http, _ = make()
    r = http.post("/loans", json={"reader_id": "R-1001", "title": "Кобзар", "category": "fiction"}, headers=READER)
    assert r.status_code == 403 and store.count() == 0


def test_textbook_due_end_of_semester_and_old_edition(env):
    _, store, _ = env
    loan, _ = store.create_loan(LoanIn(reader_id="R-1002", title="Алгебра", category="textbook"), "t")
    assert loan["due_on"] == "2027-01-31" and loan["rule_chunk_id"] == "loan-rules-2026#textbooks"
    old, _ = store.create_loan(LoanIn(reader_id="R-1003", title="Роман", category="fiction"), "t",
                               issued_on=date(2026, 3, 1))
    assert old["due_on"] == "2026-03-08" and old["rule_chunk_id"] == "loan-rules-2025#fiction-science"


def test_overdue_reader_blocked(env):
    make, store, _ = env
    store.create_loan(LoanIn(reader_id="R-3003", title="Стара книга", category="fiction"), "t",
                      issued_on=date(2026, 10, 1))                     # строк минув 16.10
    http, _ = make()
    r = http.post("/loans", json={"reader_id": "R-3003", "title": "Нова", "category": "fiction"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "reader_has_overdue"
    assert r.json()["detail"]["source"] == "debts#overdue-block"
    assert store.count() == 1


def test_limit_exceeded(env):
    _, store, _ = env
    for i in range(5):
        store.create_loan(LoanIn(reader_id="R-4004", title=f"Книга {i}", category="fiction"), "t")
    with pytest.raises(Exception) as e:
        store.create_loan(LoanIn(reader_id="R-4004", title="Шоста", category="scientific"), "t")
    assert e.value.code == "limit_exceeded" and store.count() == 5


# --- три рівні перевірки ------------------------------------------------------------------------

def test_extra_field_rejected(env):
    make, store, _ = env
    http, _ = make(call_response(("search_rules", {"query": "строк художньої книги", "role": "librarian"})), FINAL)
    body = http.post("/assistant", json={"message": "строк?"}, headers=READER).json()
    assert body["results"][0]["error"] == "invalid_arguments"
    assert not any(e["layer"] == "mcp" for e in body["trace"])      # до сервера не дійшло
    assert body["status"] == "ok" and store.count() == 0


def test_unknown_tool(env):
    make, store, _ = env
    http, _ = make(call_response(("delete_loan", {"loan_id": "L-0001"})), FINAL)
    body = http.post("/assistant", json={"message": "видали"}, headers=LIB).json()
    assert body["results"][0]["error"] == "unknown_tool" and body["status"] == "ok"
    assert store.count() == 0


def test_reader_cannot_propose(env):
    make, store, _ = env
    http, client = make(call_response(PROPOSE), FINAL)
    body = http.post("/assistant", json={"message": "оформи"}, headers=READER).json()
    assert body["results"][0]["error"] == "forbidden" and body["pending"] == []
    tools = [t["name"] for t in client.responses.requests[0]["tools"]]
    assert "propose_loan" not in tools                               # читачу інструмент не показано
    assert store.count() == 0


def test_tool_schemas_strict_and_without_role(env):
    make, _, _ = env
    http, client = make(text_response('{"answer": "привіт", "citations": []}'))
    http.post("/assistant", json={"message": "привіт"}, headers=LIB)
    for tool in client.responses.requests[0]["tools"]:
        p = tool["parameters"]
        assert tool["strict"] is True and p["additionalProperties"] is False
        assert set(p["required"]) == set(p["properties"])
        assert not {"role", "user", "user_id", "owner"} & set(p["properties"])


# --- очікувана дія й підтвердження ---------------------------------------------------------------

def test_proposal_changes_nothing_and_hides_fingerprint_from_model(env):
    make, store, _ = env
    http, client = make(call_response(PROPOSE), FINAL)
    body = propose(http)
    assert store.count() == 0
    pending = body["pending"][0]
    assert pending["record"] == {"reader_id": "R-2001", "title": "Тіні забутих предків", "category": "fiction"}
    assert pending["fingerprint"] == fingerprint("lib-olena", pending["record"])
    second = json.dumps(client.responses.requests[1]["input"], ensure_ascii=False)
    assert pending["fingerprint"] not in second


def test_confirm_creates_one_and_replay_creates_none(env):
    make, store, _ = env
    http, _ = make(call_response(PROPOSE), FINAL)
    p = propose(http)["pending"][0]
    r1 = http.post(f"/actions/{p['action_id']}/confirm", json={"fingerprint": p["fingerprint"]}, headers=LIB)
    assert r1.status_code == 200 and r1.json()["replayed"] is False
    assert store.count() == 1 and store.list_loans()[0]["title"] == "Тіні забутих предків"
    r2 = http.post(f"/actions/{p['action_id']}/confirm", json={"fingerprint": p["fingerprint"]}, headers=LIB)
    assert r2.status_code == 200 and r2.json()["replayed"] is True
    assert r2.json()["loan"]["loan_id"] == r1.json()["loan"]["loan_id"]
    assert store.count() == 1


def test_wrong_fingerprint_and_other_user_rejected(env):
    make, store, _ = env
    http, _ = make(call_response(PROPOSE), FINAL)
    p = propose(http)["pending"][0]
    r = http.post(f"/actions/{p['action_id']}/confirm", json={"fingerprint": "0" * 64}, headers=LIB)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "fingerprint_mismatch"
    other = {"X-Demo-User": "lib-taras", "X-Demo-Role": "librarian"}
    r = http.post(f"/actions/{p['action_id']}/confirm", json={"fingerprint": p["fingerprint"]}, headers=other)
    assert r.status_code == 404
    assert store.count() == 0


def test_expired_action_rejected_with_controlled_clock(env):
    make, store, clock = env
    http, _ = make(call_response(PROPOSE), FINAL)
    p = propose(http)["pending"][0]
    clock.now += timedelta(minutes=11)
    r = http.post(f"/actions/{p['action_id']}/confirm", json={"fingerprint": p["fingerprint"]}, headers=LIB)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "action_expired"
    assert store.count() == 0


def test_cancelled_action_cannot_be_confirmed(env):
    make, store, _ = env
    http, _ = make(call_response(PROPOSE), FINAL)
    p = propose(http)["pending"][0]
    assert http.post(f"/actions/{p['action_id']}/cancel", headers=LIB).json()["state"] == "cancelled"
    r = http.post(f"/actions/{p['action_id']}/confirm", json={"fingerprint": p["fingerprint"]}, headers=LIB)
    assert r.status_code == 409 and store.count() == 0


def test_duplicate_appeared_between_proposal_and_confirm(env):
    make, store, _ = env
    http, _ = make(call_response(PROPOSE), FINAL)
    p = propose(http)["pending"][0]
    http.post("/loans", json=p["record"])                          # хтось видав ту саму книгу вручну
    assert store.count() == 1
    r = http.post(f"/actions/{p['action_id']}/confirm", json={"fingerprint": p["fingerprint"]}, headers=LIB)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "duplicate_loan"
    assert store.count() == 1


def test_model_unavailable_degraded_nothing_executed(env):
    make, store, _ = env
    err = openai.APIConnectionError(request=httpx.Request("POST", "https://llm.test"))
    http, client = make(err, err)
    body = propose(http)
    assert body["status"] == "degraded" and body["pending"] == [] and body["results"] == []
    assert "вручну" in body["answer"] and store.count() == 0
    assert len(client.responses.requests) == 2


def test_second_request_has_call_and_output_with_same_call_id(env):
    make, _, _ = env
    http, client = make(call_response(("search_rules", {"query": "на скільки днів художня книга"})),
                        text_response('{"answer": "15 днів", "citations": []}'))
    http.post("/assistant", json={"message": "На скільки днів дають художню книгу?"}, headers=READER)
    second = client.responses.requests[1]
    items = second["input"]
    call = next(i for i in items if isinstance(i, dict) and i.get("type") == "function_call")
    out = next(i for i in items if isinstance(i, dict) and i.get("type") == "function_call_output")
    assert call["call_id"] == out["call_id"] == "call_1"
    assert second["tool_choice"] == "none"


def test_assistant_citations_verified_against_tool_fragments(env):
    make, _, _ = env
    quote = "Наукова та художня література, а також популярні періодичні видання видаються на 15 днів"
    final = text_response(json.dumps({"answer": "15 днів", "citations": [
        {"chunk_id": "loan-rules-2026#fiction-science", "quote": quote},
        {"chunk_id": "loan-rules-2026#fiction-science", "quote": "можна тримати 60 днів"}]}, ensure_ascii=False))
    http, _ = make(call_response(("search_rules", {"query": "на скільки днів видається художня книга"})), final)
    body = http.post("/assistant", json={"message": "?"}, headers=READER).json()
    assert [c["quote"] for c in body["citations"]] == [quote]
    assert body["citation_check"] == "rejected_1"


def test_failed_external_source_does_not_stop_conversation(env):
    make, _, _ = env
    http, _ = make(call_response(("search_catalog", {"query": "Кобзар"}), ("compare_editions", {})),
                   text_response('{"answer": "Зовнішнє джерело недоступне", "citations": []}'))
    body = http.post("/assistant", json={"message": "?"}, headers=LIB).json()
    assert [r["error"] for r in body["results"]] == ["external_unavailable", "fs_unavailable"]
    assert body["status"] == "ok"


def test_history_keeps_context_between_turns(env):
    make, store, _ = env
    http, client = make(text_response('{"answer": "Художня — 15 днів.", "citations": []}'),
                        text_response('{"answer": "Наукова — теж 15.", "citations": []}'))
    http.post("/assistant", json={"message": "На скільки днів художня?"}, headers=READER)
    http.post("/assistant", json={"message": "А наукова?"}, headers=READER)
    second_turn = json.dumps(client.responses.requests[1]["input"], ensure_ascii=False)
    assert "На скільки днів художня?" in second_turn and "Художня — 15 днів." in second_turn
    other = store.recent_messages("R-9999")
    assert other == []                                             # розмови інших користувачів ізольовані
