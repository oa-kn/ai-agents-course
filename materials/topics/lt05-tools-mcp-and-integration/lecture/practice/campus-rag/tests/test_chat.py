"""Технічний чат: /chat/sync збігається з /ask, порядок етапів, збої, потік SSE, без ключів у сліді."""

import json

import pytest
from fastapi.testclient import TestClient

from campus_rag import api, chat_api

from test_demo_api import fake_chat          # та сама заглушка моделі, що й у тестах практики

QUESTION = "Коли подати остаточний примірник роботи на кафедру?"
FOLLOW_UP = "А якщо я захворів і не захистився?"


@pytest.fixture
def client(index, reranker, memory):
    api._state.clear()
    chat_api._turns.clear()
    api.init(index=index, reranker=reranker, memory=memory, chat=fake_chat)
    yield TestClient(api.app)
    api._state.clear()


def stages(body):
    return [e["stage"] for e in body["trace"]]


def sync(client, session_id, message, **config):
    r = client.post("/chat/sync", json={"session_id": session_id, "message": message, "config": config})
    assert r.status_code == 200
    return r.json()


def test_chat_matches_ask(client):
    for q in [QUESTION, FOLLOW_UP, "Котра година на Марсі?"]:
        plain = client.post("/ask", json={"session_id": "p", "question": q}).json()
        chat = sync(client, "c", q)
        assert chat["answer"] == plain


def test_stage_order_answered(client):
    body = sync(client, "s", QUESTION)
    assert body["status"] == "answered"
    assert stages(body) == ["request", "memory.load", "memory.rewrite", "retrieval.filter", "retrieval.bm25",
                            "retrieval.vector", "retrieval.rrf", "retrieval.rerank", "answer.threshold",
                            "answer.context", "answer.model", "answer.schema", "answer.verify", "memory.save",
                            "final"]
    assert [e["seq"] for e in body["trace"]] == list(range(1, len(body["trace"]) + 1))
    kinds = {e["stage"]: e["kind"] for e in body["trace"]}
    assert kinds["answer.verify"] == "decision" and kinds["final"] == "final"
    assert kinds["memory.rewrite"] == "process"                  # перше питання: модель не викликали
    pipeline_stages = {st for node in chat_api.PIPELINE for st in node["stages"]}
    assert set(stages(body)) <= pipeline_stages


def test_follow_up_rewrites(client):
    sync(client, "s", QUESTION)
    body = sync(client, "s", FOLLOW_UP)
    rewrite = next(e for e in body["trace"] if e["stage"] == "memory.rewrite")
    assert rewrite["kind"] == "model" and rewrite["output"]["changed"] is True
    assert len(next(e for e in body["trace"] if e["stage"] == "memory.load")["output"]["messages"]) == 2


def test_refusal_below_threshold_skips_model(client):
    body = sync(client, "s", "zzz qqq")
    assert body["status"] == "no_answer" and body["model_calls"] == 0
    assert "answer.model" not in stages(body)
    assert next(e for e in body["trace"] if e["stage"] == "answer.threshold")["kind"] == "fail"


def test_paraphrased_quote_rejected(client):
    body = sync(client, "s", QUESTION, faults=["paraphrased_quote"])
    verify = [e for e in body["trace"] if e["stage"] == "answer.verify"]
    assert verify[-1]["kind"] == "fail" and verify[-1]["output"]["checks"][0]["verbatim"] is False
    assert body["status"] == "no_answer" and body["reason"] == "цитати не пройшли перевірку"


def test_no_validity_filter_allows_stale(client):
    body = sync(client, "s", QUESTION, faults=["no_validity_filter"])
    f = next(e for e in body["trace"] if e["stage"] == "retrieval.filter")
    assert f["kind"] == "warning" and f["output"]["stale_allowed"]


def test_injection_adds_fragment(client):
    body = sync(client, "s", QUESTION, faults=["injection"])
    ctx = [e for e in body["trace"] if e["stage"] == "answer.context"]
    assert ctx[0]["kind"] == "warning"
    assert chat_api.INJECTED_CHUNK in [r["chunk_id"] for r in ctx[-1]["output"]["fragments"]]


def test_shared_history_leaks_between_sessions(client):
    sync(client, "a", QUESTION, faults=["shared_history"])
    body = sync(client, "b", "Привіт", faults=["shared_history"])
    load = next(e for e in body["trace"] if e["stage"] == "memory.load")
    assert load["kind"] == "warning" and load["output"]["messages"]
    isolated = sync(client, "c", "Привіт")
    assert next(e for e in isolated["trace"] if e["stage"] == "memory.load")["output"]["messages"] == []


def test_model_error_is_a_card(client):
    def broken(messages):
        raise RuntimeError("401 key-abcdef123456 invalid")
    api._state["chat"] = broken
    body = sync(client, "s", QUESTION)
    assert body["status"] == "error" and "abcdef123456" not in json.dumps(body, ensure_ascii=False)
    assert any(e["kind"] == "fail" for e in body["trace"]) and stages(body)[-1] == "final"


def test_stream_sends_trace_then_answer(client):
    with client.stream("POST", "/chat", json={"session_id": "s", "message": QUESTION}) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        text = "".join(r.iter_text())
    names = [line[len("event: "):] for line in text.splitlines() if line.startswith("event: ")]
    assert names[-1] == "answer" and names.count("trace") == 15
    answer = json.loads(text.strip().split("\n")[-1][len("data: "):])
    assert answer["status"] == "answered" and "trace" not in answer


def test_config_history_and_role(client, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-secret-123456")
    cfg = client.get("/chat/config").json()
    assert {f["id"] for f in cfg["faults"] if f["versions"] == ["v9"]} == set(chat_api.FAULTS)
    assert cfg["pipeline"][0]["id"] == "request" == cfg["pipelines"]["v10"][0]["id"]
    body = sync(client, "h", QUESTION)
    assert "sk-or-test-secret-123456" not in json.dumps([cfg, body], ensure_ascii=False)
    hist = client.get("/chat/h").json()
    assert len(hist["messages"]) == 2 and len(hist["turns"]) == 1
    assert client.post("/chat/sync", json={}, headers={"X-Demo-Role": "admin"}).status_code == 403


def test_ui_and_local_font(client):
    page = client.get("/ui")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert '<html lang="uk">' in page.text
    font = client.get("/ui-static/fonts/inter-cyrillic-400-normal.woff2")
    assert font.status_code == 200 and font.content[:4] == b"wOF2"
    assert client.get("/ui-static/fonts/OFL-inter.txt").status_code == 200
    assert client.get("/ui-static/../chat_api.py").status_code == 404


def test_ui_has_no_external_urls(client):
    import re

    html = client.get("/ui").text
    urls = re.findall(r"https?://[^\s\"'<>)]*", html)
    assert all(url.startswith("http://127.0.0.1/") or url.startswith("http://127.0.0.1:") for url in urls)
    assert not re.search(r"(?:src|href)\s*=\s*['\"]//", html)
    # Every local font URL must remain usable in the published practice app.
    fonts = re.findall(r"url\('(/ui-static/fonts/[^']+)'\)", html)
    assert len(fonts) == 21
    assert all(client.get(url).status_code == 200 for url in fonts)


def test_missing_key_is_explained_and_next_request_works(client, monkeypatch):
    from campus_rag import llm
    monkeypatch.setattr(llm, "load_env", lambda: None)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", " ")
    llm._client.cache_clear()
    api._state["chat"] = lambda messages: llm.chat(messages).text
    result = sync(client, "no-key", QUESTION)
    assert result["status"] == "error"
    assert "Немає OPENAI_API_KEY" in result["answer"]["answer"]
    assert result["answer"]["citations"] == []
    missing = client.post("/answer", json={"question": QUESTION, "version": "v6"})
    assert missing.status_code == 503
    assert "Немає OPENAI_API_KEY" in missing.json()["detail"]
    api._state["chat"] = fake_chat
    assert sync(client, "after-key", QUESTION)["status"] == "answered"
