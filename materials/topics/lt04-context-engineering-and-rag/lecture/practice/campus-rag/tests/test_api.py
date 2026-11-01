"""Сервіс /ask із заглушками замість моделей."""

import json

import pytest
from fastapi.testclient import TestClient

from campus_rag import api

QUOTE = "Апеляцію подають протягом трьох робочих днів після оприлюднення оцінки."


@pytest.fixture
def client(index, reranker, memory):
    def chat(messages):
        prompt = messages[-1]["content"]
        if prompt.startswith("Перепиши"):
            return "Скільки днів є на апеляцію?"
        if prompt.startswith("Стисни"):
            return "Користувач питає про строк апеляції."
        if "[reg-grading-v2#appeal]" in prompt:
            return json.dumps({"status": "answered", "answer": "Три робочі дні.",
                               "citations": [{"chunk_id": "reg-grading-v2#appeal", "quote": QUOTE}]},
                              ensure_ascii=False)
        return json.dumps({"status": "no_answer", "answer": "У довіднику немає відповіді",
                           "citations": []}, ensure_ascii=False)
    api._state.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=chat)
    yield TestClient(api.app)
    api._state.clear()


def test_ask_returns_verified_answer(client):
    r = client.post("/ask", json={"session_id": "s1", "question": "Скільки днів є на апеляцію?"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "answered"
    assert body["citations"][0]["chunk_id"] == "reg-grading-v2#appeal"
    # явний charset: без нього Windows PowerShell 5.1 показує кирилицю відповіді спотвореною
    assert r.headers["content-type"] == "application/json; charset=utf-8"


def test_unknown_role_is_forbidden(client):
    r = client.post("/ask", json={"session_id": "s1", "question": "?"},
                    headers={"X-Demo-Role": "admin"})
    assert r.status_code == 403


def test_history_is_saved_per_session(client, memory):
    client.post("/ask", json={"session_id": "s1", "question": "Скільки днів є на апеляцію?"})
    assert [m["role"] for m in memory.recent("s1")] == ["user", "assistant"]
    assert memory.recent("s2") == []


def test_http_dialogue_updates_summary_after_window_is_exceeded(client, memory):
    for _ in range(4):
        response = client.post("/ask", json={"session_id": "long",
                                            "question": "Скільки днів є на апеляцію?"})
        assert response.status_code == 200
    assert "апеляції" in memory.summary("long")
    assert memory.summary("other") is None
