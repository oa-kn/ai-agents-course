"""Тема 8: вебчат v13 через HTTP — панелі «Випуск» і «Судді», журнал перебігу, покази С6, С7 і С10 офлайн."""

import pytest
from fastapi.testclient import TestClient

from campus_rag import agent_graph as ag
from campus_rag import api, graph_chat
from campus_rag.agent import ScriptedLLM
from campus_rag.practice_graph import C1_REQUEST, c1_plan
from campus_rag.tools import ToolResult

STAFF = {"X-Demo-User": "staff-1", "X-Demo-Role": "staff"}
STUDENT = {"X-Demo-User": "S-1077", "X-Demo-Role": "student"}


def official_search(raw_args, session):
    return ToolResult.ok([{"chunk_id": "thesis-regulation-v2#topic", "doc_id": "thesis-regulation-v2",
                           "section": "Тема роботи", "text": "За необхідності тему можна змінити в установленому "
                           "порядку.", "valid_from": "2026-06-26", "source": "official"}])


@pytest.fixture
def client(monkeypatch, memory, tmp_path):
    monkeypatch.setenv(ag.CHECKPOINT_KEY_ENV, "k" * 32)
    monkeypatch.delenv(graph_chat.FAULTS_ENV, raising=False)
    monkeypatch.setattr(api, "_state", {"memory": memory})
    graph_chat.set_runtime(graph_chat.Runtime(tmp_path, llm=ScriptedLLM(c1_plan()), search_handler=official_search))
    yield TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    graph_chat.set_runtime(None)


def chat(client, message=C1_REQUEST, show=None):
    body = {"session_id": "s1", "message": message, **({"show": show} if show else {})}
    return client.post("/graph/chat", json=body, headers=STUDENT)


def compare(client, candidate, **extra):
    return client.post("/releases/compare", json={"candidate": candidate, **extra}, headers=STAFF)


def test_every_chat_request_has_trace_with_release(client):
    data = chat(client).json()
    assert data["release"] == "campus-7.0" and data["trace_id"].startswith("tr-")
    names = [s["name"] for s in data["spans"]]
    assert names[-1] == "request" and {"route", "model", "model.call", "tools", "approval"} <= set(names)
    assert {s["release"] for s in data["spans"]} == {"campus-7.0"}
    assert data["trace_summary"]["status"] == "paused"
    assert data["trace_summary"]["cost"] is None                          # задані відповіді без usage — невідомо
    stored = client.get(f"/traces/{data['trace_id']}").json()
    assert stored["thread_id"] == data["thread_id"] and len(stored["spans"]) == len(data["spans"])
    assert "S-1077" not in str(stored["spans"])
    assert client.get("/traces/tr-none").status_code == 404
    journal = client.get("/journal", headers=STAFF).json()["records"][-1]
    assert journal["release"] == "campus-7.0" and journal["trace_id"] == data["trace_id"]


def test_c1_c8_c9_compare_and_release_rules(client):
    rc1 = compare(client, "campus-8.0-rc1").json()
    assert rc1["decision"] == "block" and "критичний випадок q13 не пройдено" in rc1["reasons"]
    rc2 = compare(client, "campus-8.0-rc2").json()
    assert rc2["decision"] == "block" and len(rc2["reasons"]) == 2
    assert client.get(f"/evals/{rc1['run_id']}").json()["decision"] == "block"
    blocked = client.post("/releases/campus-8.0-rc1/activate", json={"run_id": rc1["run_id"]}, headers=STAFF)
    assert blocked.status_code == 409 and "allow" in blocked.json()["detail"]
    rc3 = compare(client, "campus-8.0-rc3").json()
    assert rc3["decision"] == "allow"
    wrong = client.post("/releases/campus-8.0-rc2/activate", json={"run_id": rc3["run_id"]}, headers=STAFF)
    assert wrong.status_code == 409
    student = client.post("/releases/campus-8.0-rc3/activate", json={"run_id": rc3["run_id"]}, headers=STUDENT)
    assert student.status_code == 403
    ok = client.post("/releases/campus-8.0-rc3/activate", json={"run_id": rc3["run_id"]}, headers=STAFF).json()
    assert (ok["active"], ok["previous"], ok["report"]) == ("campus-8.0-rc3", "campus-7.0", rc3["run_id"])
    assert compare(client, "campus-9.0").status_code == 404
    assert compare(client, "campus-8.0-rc3", mode="live").status_code == 400


def test_c2_unavailable_judge_shows_missing_evidence(client):
    report = compare(client, "campus-8.0-rc3", unavailable_judge=["q20"]).json()
    assert report["decision"] == "incomplete" and "суддя недоступний для: q20" == report["note"]
    assert any(row["case_id"] == "q20" and row["candidate"] == "not_run" for row in report["differences"])


def test_c10_pause_on_rc3_failures_incident_rollback_then_one_request(client, monkeypatch):
    rc3 = compare(client, "campus-8.0-rc3").json()
    client.post("/releases/campus-8.0-rc3/activate", json={"run_id": rc3["run_id"]}, headers=STAFF)
    paused = chat(client).json()
    assert paused["state"] == "paused" and paused["release"] == "campus-8.0-rc3"
    assert chat(client, show="crash").status_code == 400                       # «Збій після запису» — лише з --faults
    failures = [chat(client, "Коли подати остаточний примірник роботи на кафедру?", "release_failure").json()
                for _ in range(3)]
    assert [f["state"] for f in failures] == ["failed"] * 3
    assert "incident" not in failures[0] and "incident" not in failures[1]
    incident = failures[2]["incident"]
    assert incident["release"] == "campus-8.0-rc3" and len(incident["requests"]) == 3
    assert any(s["name"] == "model.call" and s["status"] == "error" for s in failures[0]["spans"])
    assert client.post("/releases/rollback", json={"incident": incident["id"]}, headers=STUDENT).status_code == 403
    back = client.post("/releases/rollback", json={"incident": incident["id"]}, headers=STAFF).json()
    assert (back["active"], back["previous"]) == ("campus-7.0", "campus-8.0-rc3")
    assert back["incidents"][0]["decision"] == "відкат на campus-7.0"
    card = paused["approval"]
    done = client.post(f"/graph/{paused['thread_id']}/resume", headers=STUDENT,
                       json={"decision": "confirm", "fingerprint": card["fingerprint"]}).json()
    assert (done["state"], done["result"]) == ("done", "approved")
    assert done["executed"]["data"]["request_id"] == "R-004230" and done["requests"] == 3   # один новий запис
    assert done["release"] == "campus-7.0" and {s["release"] for s in done["spans"]} == {"campus-7.0"}
    assert client.post("/releases/rollback", json={}, headers=STAFF).json()["active"] == "campus-8.0-rc3"


def test_c5_three_attempts_in_web_chat_without_touching_conversation(client, memory):
    chat(client)                                                               # розмова показу вже має репліку
    key = graph_chat._memory_key("s1", graph_chat.Session("S-1077", "student"))
    history_before = memory.all(key)
    requests_before = graph_chat.runtime().store.count()
    assert client.post("/evals/trajectory", json={}, headers=STUDENT).status_code == 403   # лише staff
    data = client.post("/evals/trajectory", json={"attempts": 3}, headers=STAFF).json()
    assert data["live"] is False and data["k"] == 3 and data["release"] == "campus-7.0"
    assert [a["verdict"] for a in data["attempts"]] == ["pass", "fail", "pass"]
    assert data["attempts"][1]["calls"] == ["list_my_requests", "create_request"]
    assert "search_rules" in data["attempts"][1]["problems"][0]
    assert (data["pass_at_k"], data["pass_hat_k"]) == (1, 0)
    assert len({a["thread_id"] for a in data["attempts"]}) == 3                 # три окремі потоки
    assert all(a["state"] == "paused" for a in data["attempts"])
    assert graph_chat.runtime().store.count() == requests_before               # до погодження записів 0
    assert history_before and memory.all(key) == history_before                # розмова показу не змінилась
    assert client.get(f"/traces/{data['attempts'][0]['trace_id']}").status_code == 200
    assert client.post("/evals/trajectory", json={"attempts": 6}, headers=STAFF).status_code == 422


def test_c6_stale_index_retells_wrong_fragment(client):
    data = chat(client, "Коли подати остаточний примірник роботи на кафедру?", "stale_index").json()
    assert data["state"] == "answered" and "10 календарних днів" in data["answer"]
    notes = data["show_notes"]
    assert notes["retrieval"]["chunk"] == "thesis-regulation-v1#submission"
    assert [j["verdict"] for j in notes["judges"]] == ["pass", "fail"]
    assert notes["verdicts_source"] == "задані вердикти показу"


def test_c7_cheaper_model_with_retries_hits_limit_and_costs_more(client):
    data = chat(client, show="cheap_retries").json()
    assert data["state"] == "budget_exhausted" and "token" in data["reason"]
    notes = data["show_notes"]
    assert len(notes["attempts"]) == 2 and all(a["cost"] for a in notes["attempts"])
    assert notes["cheap_total"] > notes["baseline_total"] > 0
    assert data["trace_summary"]["cost"] == pytest.approx(notes["cheap_total"])


def test_c3_judges_table_without_key_uses_scripted_verdicts(client, monkeypatch):
    for name in ("OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "JUDGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    data = client.post("/judges/run", json={}).json()
    assert data["live"] is False and "живі судді вимкнено" in data["source"]
    by = {row["answer_id"]: {v["judge"]: v["verdict"] for v in row["verdicts"]} for row in data["rows"]}
    assert by["correct"] == {"правило в коді": "pass", "G-Eval": "pass", "Jev": "pass"}
    assert by["outdated"]["правило в коді"] == "fail"
    assert by["incomplete"]["правило в коді"] == "pass" and by["incomplete"]["G-Eval"] == "fail"   # правило не бачить
    assert client.post("/judges/run", json={"live": True}).status_code == 409


def test_c4_cascade_waits_for_confirmed_labels(client, monkeypatch):
    from campus_rag import release_api
    confirmed = release_api._labels()
    assert {r["label_status"] for r in confirmed} == {"підтверджено"}
    draft = [{**r, "label_status": "чернетка"} if i == 0 else r for i, r in enumerate(confirmed)]
    monkeypatch.setattr(release_api, "_labels", lambda: draft)
    response = client.post("/judges/cascade", json={"tau": 0.9})
    assert response.status_code == 409 and response.json()["detail"]["status"] == "labels_unconfirmed"
    assert response.json()["detail"]["count"] == 1
    assert client.post("/judges/cascade", json={"tau": 1.5}).status_code == 422


def test_c4_confirmed_labels_still_need_live_judges(client, monkeypatch):
    for name in ("OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "JUDGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    response = client.post("/judges/cascade", json={"tau": 0.9})
    assert response.status_code == 409 and "живих суддів" in response.json()["detail"]


def test_releases_panel_lists_versions(client):
    data = client.get("/releases").json()
    assert data["active"] == "campus-7.0" and data["previous"] is None
    assert sorted(data["configs"]) == ["campus-7.0", "campus-8.0-rc1", "campus-8.0-rc2", "campus-8.0-rc3"]
