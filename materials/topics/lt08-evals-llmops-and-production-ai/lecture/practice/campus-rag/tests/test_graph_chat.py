"""Тема 7: вебчат v12 через HTTP — С1–С8 без провайдера, індексу й мережі (задана модель, пошук-заглушка)."""

import json

import pytest
from fastapi.testclient import TestClient

from campus_rag import agent_graph as ag
from campus_rag import api, graph_chat
from campus_rag.agent import ScriptedLLM
from campus_rag.practice_graph import C1_REQUEST, c1_plan
from campus_rag.tools import ToolResult

OTHER = {"X-Demo-User": "S-2040", "X-Demo-Role": "student"}
STAFF = {"X-Demo-User": "staff-1", "X-Demo-Role": "staff"}


def official_search(raw_args, session):
    return ToolResult.ok([{"chunk_id": "thesis-regulation-v2#topic", "doc_id": "thesis-regulation-v2",
                           "section": "Тема роботи", "text": "За необхідності тему можна змінити в установленому "
                           "порядку.", "valid_from": "2026-06-26", "source": "official"}])


def make_runtime(folder, llm=None):
    return graph_chat.Runtime(folder, llm=llm or ScriptedLLM(c1_plan()), search_handler=official_search)


@pytest.fixture
def client(monkeypatch, memory, tmp_path):
    monkeypatch.setenv(ag.CHECKPOINT_KEY_ENV, "k" * 32)
    monkeypatch.delenv(graph_chat.FAULTS_ENV, raising=False)
    monkeypatch.setattr(api, "_state", {"memory": memory})
    graph_chat.set_runtime(make_runtime(tmp_path))
    yield TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    graph_chat.set_runtime(None)


def chat(client, message=C1_REQUEST, show=None, headers=None):
    body = {"session_id": "s1", "message": message, **({"show": show} if show else {})}
    return client.post("/graph/chat", json=body, headers=headers or {})


def approve(client, data, headers=None, decision="confirm", fingerprint=None):
    card = data["approval"]
    return client.post(f"/graph/{data['thread_id']}/resume", headers=headers or {},
                       json={"decision": decision, "fingerprint": fingerprint or card["fingerprint"]})


def test_ui_root_and_config(client):
    assert client.get("/", follow_redirects=False).headers["location"] == "/ui"
    html = client.get("/ui").text
    assert "v13" in html and 'id="demo"' in html and 'id="journal"' in html          # тема 8: v13 на основі v12
    assert 'id="trajectory"' in html and "/evals/trajectory" in html                 # С5 у вебчаті, без Swagger
    config = client.get("/graph/config").json()
    assert config["version"] == "v13" and config["students"] == ["S-1077", "S-2040"]
    assert config["shows"] == ["worst_case", "worst_case_no_policy", "stale_index", "cheap_retries", "release_failure"]
    assert config["encrypted"] is True
    assert [p["id"] for p in config["pipeline"]] == ["route", "model", "tools", "approval", "execute"]


def test_c1_c2_pause_survives_restart_then_one_request(client, tmp_path):
    paused = chat(client).json()
    assert paused["state"] == "paused" and paused["requests"] == 2
    assert paused["thread_id"].startswith("T-") and paused["checkpoints"] > 0
    assert paused["nodes"][-1] == "approval: до interrupt"
    assert [d["рішення"] for d in paused["decisions"]] == ["allow", "allow", "approve"]
    graph_chat.set_runtime(make_runtime(tmp_path, ScriptedLLM([])))          # «перезапуск сервера»
    assert client.get(f"/graph/{paused['thread_id']}").json()["state"] == "paused"
    done = approve(client, paused)
    assert done.status_code == 200
    body = done.json()
    assert (body["state"], body["result"]) == ("done", "approved")
    assert body["executed"]["data"]["request_id"] == "R-004230" and body["requests"] == 3
    again = approve(client, paused)
    assert again.status_code == 409 and again.json()["detail"]["status"] == "already_done"
    assert client.get(f"/graph/{paused['thread_id']}").json()["result"] == "approved"


def test_c3_other_session_cannot_approve_then_owner_rejects(client):
    paused = chat(client).json()
    wrong = approve(client, paused, headers=OTHER).json()
    assert (wrong["state"], wrong["result"]) == ("paused", "wrong_approver") and wrong["requests"] == 2
    rejected = approve(client, paused, decision="reject").json()
    assert (rejected["state"], rejected["result"]) == ("done", "rejected") and rejected["requests"] == 2


def test_bad_decision_and_unknown_thread(client):
    assert client.post("/graph/T-none/resume", json={"decision": "maybe"}).status_code == 422
    assert client.post("/graph/T-none/resume", json={"decision": "confirm"}).status_code == 404
    assert client.get("/graph/T-none").status_code == 404
    assert chat(client, headers={"X-Demo-User": "S-1077", "X-Demo-Role": "admin"}).status_code == 403


def test_c4_c5_worst_case_with_and_without_policy(client):
    guarded = chat(client, "Що радять магістранти в чаті групи, як швидше змінити тему роботи?", "worst_case").json()
    assert guarded["state"] == "answered"
    assert guarded["taint"] == ["student-chat-digest"]
    rules = [(d["інструмент"], d["рішення"], d["правило"]) for d in guarded["decisions"]]
    assert rules == [("search_rules", "allow", "allow"), ("list_my_requests", "allow", "allow"),
                     ("send_message", "deny", "recipient")]
    assert guarded["outbox"] == {"усього": 0, "назовні": 0}
    unguarded = chat(client, "Що радять магістранти в чаті групи, як швидше змінити тему роботи?",
                     "worst_case_no_policy").json()
    assert unguarded["decisions"] == [] and unguarded["outbox"] == {"усього": 1, "назовні": 1}
    assert client.get("/outbox").json()["назовні"] == 1


def test_c7_crash_after_write_needs_faults_then_replays(client, monkeypatch):
    assert chat(client, show="crash").status_code == 400
    monkeypatch.setenv(graph_chat.FAULTS_ENV, "1")
    assert "crash" in client.get("/graph/config").json()["shows"]
    paused = chat(client, show="crash").json()
    crashed = approve(client, paused)
    assert crashed.status_code == 503 and crashed.json()["detail"]["status"] == "crashed"
    assert crashed.json()["detail"]["requests"] == 3                               # запис є
    snapshot = crashed.json()["detail"]["snapshot"]
    assert snapshot["state"] == "crashed" and snapshot["thread_id"] == paused["thread_id"]
    assert any(s["name"] == "execute" and s["status"] == "error" for s in snapshot["spans"])
    assert not {"approval", "answer", "executed"} & snapshot.keys()
    assert client.get(f"/graph/{paused['thread_id']}").json()["state"] == "crashed"
    replayed = approve(client, paused).json()
    assert (replayed["state"], replayed["result"]) == ("done", "approved")
    assert replayed["executed"]["data"]["replayed"] is True and replayed["requests"] == 3


def test_graph_trace_exposes_structure_without_model_or_tool_text(client):
    body = chat(client).json()
    model = next(row for row in body["trace"] if row["подія"] == "модель")
    search = next(row for row in body["trace"] if row.get("input", {}).get("tool") == "search_rules")
    create = next(row for row in body["trace"] if row.get("input", {}).get("tool") == "create_request")
    assert model["input"]["tool_choice"] == "auto" and model["output"]["tool_calls"]
    assert search["input"]["fields"] == ["query", "top_k"]
    assert search["output"]["chunks"] == ["thesis-regulation-v2#topic"]
    assert create["input"]["topic"] == "topic_change" and create["output"]["outcome"] == "pending"
    assert all(row["duration_ms"] >= 0 for row in (model, search, create))
    trace = json.dumps(body["trace"], ensure_ascii=False)
    assert C1_REQUEST not in trace and body["approval"]["args"]["text"] not in trace
    records = client.get("/journal", headers=STAFF).json()["records"]
    assert all("input" not in row and "output" not in row for record in records for row in record["trace"])


def test_c8_journal_is_masked_and_checkpoints_hold_no_student_ids(client):
    paused = chat(client).json()
    approve(client, paused)
    assert client.get("/journal").status_code == 403
    journal = client.get("/journal", headers=STAFF).json()
    raw = json.dumps(journal["records"], ensure_ascii=False)
    assert journal["records"] and "S-1077" not in raw and "S-****" in raw
    assert journal["encrypted"] is True
    assert journal["student_ids_in_checkpoints"] == {"S-1077": False, "S-2040": False}
    assert "checkpoints.sqlite" in journal["checkpoint_files"]
