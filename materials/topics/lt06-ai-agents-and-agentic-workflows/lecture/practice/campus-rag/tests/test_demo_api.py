"""Лекційна практика через API: кожен ендпоінт на заглушках, без моделей і мережі."""

import json

import pytest
from fastapi.testclient import TestClient

from campus_rag import api

QUOTE = "Здобувач здає на кафедру паперовий та електронний примірники роботи не пізніше ніж за 8 календарних днів до засідання екзаменаційної комісії."


def fake_chat(messages):
    prompt = messages[-1]["content"]
    if prompt.startswith("Перепиши"):
        return "Що робити, якщо я не встиг подати роботу вчасно?"
    if prompt.startswith("Стисни"):
        return "Користувач питає про строк подання роботи."
    if "Поверни ЛИШЕ JSON" in prompt:
        if "[thesis-regulation-v2#submission]" in prompt:
            return json.dumps({"status": "answered", "answer": "Три робочі дні.",
                               "citations": [{"chunk_id": "thesis-regulation-v2#submission", "quote": QUOTE}]},
                              ensure_ascii=False)
        return json.dumps({"status": "no_answer", "answer": "У документах НаУОА немає відповіді", "citations": []},
                          ensure_ascii=False)
    return "Три робочі дні."                                   # вільний текст: v5 і контекст П1


@pytest.fixture
def client(index, reranker, memory):
    api._state.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=fake_chat)
    yield TestClient(api.app)
    api._state.clear()


def test_info_shows_route(client):
    body = client.get("/info").json()
    assert "Responses API" in body["маршрут"] and body["фрагментів в індексі"] > 0


def test_context_three_versions(client):
    body = client.post("/demo/context", json={}).json()
    tokens = {v["версія"]: v["token"] for v in body["версії"]}
    assert tokens["v1_stuff_all"] > tokens["v2_selected"] > tokens["v0_no_context"]
    assert body["викликів моделі"] == 3
    assert client.post("/demo/context", json={"call_model": False}).json()["викликів моделі"] == 0


def test_similarity_sorted(client):
    rows = client.post("/demo/similarity", json={}).json()["найближчі першими"]
    assert len(rows) == 4 and rows[0]["схожість"] >= rows[-1]["схожість"]


def test_search_versions_and_access(client):
    for version in ["v0", "v1", "v2", "v3", "v4"]:
        r = client.post("/search", json={"query": "Коли подати остаточний примірник роботи на кафедру?", "version": version})
        assert r.status_code == 200 and len(r.json()["фрагменти"]) == 3
    student = client.post("/search", json={"query": "протокол засідання кафедри", "role": "student", "version": "v2"}).json()
    assert all(f["доступ"] == "public" for f in student["фрагменти"])


def test_filter_order(client):
    body = client.post("/demo/filter-order", json={}).json()
    assert len(body["фільтр ДО ранжування"]) == 3
    assert all(f["доступ"] == "public" for f in body["фільтр ПІСЛЯ top-3"] + body["фільтр ДО ранжування"])


def test_metrics(client):
    body = client.get("/demo/metrics").json()
    assert [v["версія"] for v in body["версії"]] == ["v0", "v1", "v2", "v3", "v4"]
    assert {v["версія"]: v["витоки"] for v in body["версії"]}["v2"] == 0


def test_index_sync_does_not_touch_service_index(client):
    before = api._state["index"].count()
    body = client.post("/demo/index-sync", json={}).json()
    assert "thesis-regulation-v2#records" in body["2. оновили лише Qdrant (збій)"]["BM25"]   # BM25 досі бачить розділ
    assert body["sync_document прибрав з обох індексів"] == ["thesis-regulation-v2#records"]
    fixed = " ".join(body["3. після sync_document"].values())
    assert "thesis-regulation-v2#records" not in fixed
    assert api._state["index"].count() == before


def test_answer_versions(client):
    v6 = client.post("/answer", json={"question": "Коли подати остаточний примірник роботи на кафедру?"}).json()
    assert v6["статус"] == "answered" and v6["цитати"][0]["chunk_id"] == "thesis-regulation-v2#submission"
    v5 = client.post("/answer", json={"version": "v5"}).json()
    assert v5["відповідь (вільний текст)"] == "Три робочі дні."
    stale = client.post("/answer", json={"validity_filter": False}).json()
    assert stale["фільтр чинності"] is False and stale["контекст"]


def test_verify_citation(client):
    assert client.post("/verify-citation", json={}).json()["прийнято"] is False
    assert client.post("/verify-citation", json={"quote": QUOTE}).json()["прийнято"] is True
    assert client.post("/verify-citation", json={"chunk_id": "nope"}).status_code == 404


def test_sessions_and_rewrite(client):
    client.post("/ask", json={"session_id": "t1", "question": "Коли подати остаточний примірник роботи на кафедру?"})
    hist = client.get("/sessions/t1").json()
    assert hist["повідомлень"] == 2 and hist["повідомлення"][0]["role"] == "user"
    r = client.post("/rewrite", json={"session_id": "t1", "question": "А якщо я захворів і не захистився?"}).json()
    assert r["переписаний запит"].startswith("Що робити") and r["викликів моделі"] == 1
    assert client.get("/sessions/t1").json()["повідомлень"] == 2        # /rewrite пам'ять не змінює
    empty = client.post("/rewrite", json={"session_id": "new", "question": "А якщо?"}).json()
    assert empty["переписаний запит"] == "А якщо?" and empty["викликів моделі"] == 0


def test_shared_history(client):
    body = client.post("/demo/shared-history").json()
    assert "Оля" in " ".join(body["спільний список — що бачить сесія B"])
    assert body["SQLite за session_id — що бачить сесія B"] == [{"role": "user", "content": "Привіт"}]


def test_model_failure_is_502(index, reranker, memory):
    def broken(messages):
        raise RuntimeError("Error code: 401 - Incorrect API key provided: sk-proj-****abcd")
    api._state.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=broken)
    try:
        r = TestClient(api.app).post("/answer", json={})
        assert r.status_code == 502 and "abcd" not in r.json()["detail"]
    finally:
        api._state.clear()


def test_documents_show_what_role_sees(client):
    student = client.get("/documents", params={"role": "student"}).json()
    staff = client.get("/documents", params={"role": "staff"}).json()
    assert staff["доступних документів"] > student["доступних документів"]
    states = {d["doc_id"]: d["для цієї ролі"] for d in student["документи"]}
    assert states["thesis-regulation-v2"] == "доступний" and states["thesis-regulation-v1"].startswith("нечинний")
    doc = client.get("/documents/thesis-regulation-v2").json()
    assert any(r["chunk_id"] == "thesis-regulation-v2#submission" for r in doc["розділи"])
    assert client.get("/documents/nope").status_code == 404


def test_questions_list(client):
    body = client.get("/questions").json()
    assert body["питань"] == len(body["питання"]) == 20
    assert {q["очікуваний статус"] for q in body["питання"]} >= {"answered", "no_answer"}


def test_ask_trace_matches_ask(client):
    plain = client.post("/ask", json={"session_id": "p", "question": "Коли подати остаточний примірник роботи на кафедру?"}).json()
    traced = client.post("/ask/trace", json={"session_id": "t", "question": "Коли подати остаточний примірник роботи на кафедру?"}).json()
    assert traced["відповідь"] == plain
    assert traced["слід"]["що сервіс пам'ятав до питання"] == [] and traced["слід"]["переписано"] is False
    follow = client.post("/ask/trace", json={"session_id": "t", "question": "А якщо я захворів і не захистився?"}).json()
    assert len(follow["слід"]["що сервіс пам'ятав до питання"]) == 2 and follow["слід"]["переписано"] is True
    assert follow["слід"]["викликів моделі"] == 2 and follow["слід"]["контекст для моделі"]
    assert client.post("/ask/trace", json={}, headers={"X-Demo-Role": "admin"}).status_code == 403
