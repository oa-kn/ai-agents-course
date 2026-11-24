"""Сервіс з API поверх ваших функцій (результати 1–3): заглушки векторів і моделі, без мережі.

Ці тести проходять, щойно пройдуть test_corpus.py, test_search.py і test_answer.py: сервіс сам нічого
не вирішує, лише викликає ваші split_document, search, verify_citations і answer.
"""

import json

import pytest
from fastapi.testclient import TestClient

from skrynia_rag import api

PLANS_QUOTE = "Тариф Free дає 10 ГБ сховища безкоштовно."


@pytest.fixture
def client(index, make_stub, tmp_path):
    def reply(messages):
        if "[tariffs-2026#plans]" in messages[-1]["content"]:
            return json.dumps({"status": "answered", "answer": "10 ГБ",
                               "citations": [{"chunk_id": "tariffs-2026#plans", "quote": PLANS_QUOTE}]},
                              ensure_ascii=False)
        return json.dumps({"status": "no_answer", "answer": "", "citations": []})
    api.init(index=index, chat=make_stub(reply), unknown_path=tmp_path / "unknown.jsonl")
    yield TestClient(api.app)
    api.init()


def test_info(client):
    body = client.get("/info").json()
    assert body["фрагментів в індексі"] == 37 and body["дата перевірки"] == "2026-03-16"


def test_search_hides_admin_and_expired(client):
    for q in ["Скільки коштує тариф Pro?", "Як працівники підтримки вручну збільшують квоту?"]:
        rows = client.post("/search", json={"query": q, "role": "user"}).json()["фрагменти"]
        assert len(rows) == 3
        assert all(r["доступ"] == "user" and not r["chunk_id"].startswith("tariffs-2025") for r in rows)


def test_answer_with_citation(client):
    body = client.post("/answer", json={"question": "Скільки місця дає безкоштовний тариф?"}).json()
    if body["статус"] == "answered":                       # заглушка векторів може не знайти tariffs-2026#plans
        assert body["цитати"][0]["chunk_id"] == "tariffs-2026#plans"
    assert body["статус"] in {"answered", "no_answer"} and body["викликів моделі"] <= 1
    assert body["контекст"] and "причина" in body


def test_verify_citation(client):
    fake = client.post("/verify-citation", json={"chunk_id": "tariffs-2026#plans",
                                                 "quote": "Free дає 10 гігабайт"}).json()
    real = client.post("/verify-citation", json={"chunk_id": "tariffs-2026#plans", "quote": PLANS_QUOTE}).json()
    assert fake["прийнято"] is False and real["прийнято"] is True
    assert client.post("/verify-citation", json={"chunk_id": "nope#x", "quote": "x"}).status_code == 404


def test_unknown_questions_logged(client):
    client.post("/answer", json={"question": "Як працівники підтримки вручну збільшують квоту?"})
    body = client.get("/unknown-questions").json()
    assert body["записів"] >= 1 and body["останні"][-1]["question"].startswith("Як працівники")


def test_json_has_charset(client):
    r = client.get("/info")
    assert r.headers["content-type"] == "application/json; charset=utf-8"


def test_documents_and_questions(client):
    user = client.get("/documents", params={"role": "user"}).json()
    admin = client.get("/documents", params={"role": "admin"}).json()
    assert admin["доступних документів"] > user["доступних документів"]
    states = {d["doc_id"]: d["для цієї ролі"] for d in user["документи"]}
    assert states["tariffs-2026"] == "доступний" and states["tariffs-2025"].startswith("нечинний")
    assert client.get("/documents/tariffs-2026").json()["розділи"][0]["chunk_id"] == "tariffs-2026#plans"
    assert client.get("/questions").json()["питань"] == 20
