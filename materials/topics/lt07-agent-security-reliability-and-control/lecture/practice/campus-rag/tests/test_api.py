"""Сервіс /ask із заглушками замість моделей."""

import json

import pytest
from fastapi.testclient import TestClient

from campus_rag import api

QUOTE = "Здобувач здає на кафедру паперовий та електронний примірники роботи не пізніше ніж за 8 календарних днів до засідання екзаменаційної комісії."


@pytest.fixture
def client(index, reranker, memory):
    def chat(messages):
        prompt = messages[-1]["content"]
        if prompt.startswith("Перепиши"):
            return "Коли подати остаточний примірник роботи на кафедру?"
        if prompt.startswith("Стисни"):
            return "Користувач питає про строк подання роботи."
        if "[thesis-regulation-v2#submission]" in prompt:
            return json.dumps({"status": "answered", "answer": "Три робочі дні.",
                               "citations": [{"chunk_id": "thesis-regulation-v2#submission", "quote": QUOTE}]},
                              ensure_ascii=False)
        return json.dumps({"status": "no_answer", "answer": "У документах НаУОА немає відповіді",
                           "citations": []}, ensure_ascii=False)
    api._state.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=chat)
    yield TestClient(api.app)
    api._state.clear()


def test_ask_returns_verified_answer(client):
    r = client.post("/ask", json={"session_id": "s1", "question": "Коли подати остаточний примірник роботи на кафедру?"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "answered"
    assert body["citations"][0]["chunk_id"] == "thesis-regulation-v2#submission"
    # явний charset: без нього Windows PowerShell 5.1 показує кирилицю відповіді спотвореною
    assert r.headers["content-type"] == "application/json; charset=utf-8"


def test_unknown_role_is_forbidden(client):
    r = client.post("/ask", json={"session_id": "s1", "question": "?"},
                    headers={"X-Demo-Role": "admin"})
    assert r.status_code == 403


def test_history_is_saved_per_session(client, memory):
    client.post("/ask", json={"session_id": "s1", "question": "Коли подати остаточний примірник роботи на кафедру?"})
    assert [m["role"] for m in memory.recent("s1")] == ["user", "assistant"]
    assert memory.recent("s2") == []


def test_http_dialogue_updates_summary_after_window_is_exceeded(client, memory):
    for _ in range(4):
        response = client.post("/ask", json={"session_id": "long",
                                            "question": "Коли подати остаточний примірник роботи на кафедру?"})
        assert response.status_code == 200
    assert "подання" in memory.summary("long")
    assert memory.summary("other") is None


def test_root_opens_web_chat(client):
    """http://127.0.0.1:8701 одразу веде у вебчат v12; Swagger лишається на /docs."""
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/ui"
    assert client.get("/docs").status_code == 200
