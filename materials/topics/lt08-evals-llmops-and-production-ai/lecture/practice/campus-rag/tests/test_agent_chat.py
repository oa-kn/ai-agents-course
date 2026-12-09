"""Маршрут v11, спостережуваний порядок дій і зупинки без викликів провайдера."""

from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from campus_rag import agent_chat, api, chat_api, source_chat
from campus_rag.agent import ScriptedLLM, proposal
from campus_rag.llm import ToolTurn


STAFF = {"X-Demo-Role": "staff"}
REQUEST = {"session_id": "kn3", "message": "Чого бракує до захисту КН-3 і де форма графіка?"}


@pytest.fixture
def client(monkeypatch, memory):
    monkeypatch.setenv("CAMPUS_SOURCE_INDEX_ROOT", "test-index")
    monkeypatch.setattr(api, "_state", {"memory": memory})
    monkeypatch.setattr(chat_api, "_turns", {})
    monkeypatch.setattr(source_chat, "open_searcher", lambda _: nullcontext(object()))

    async def search(_source, query, tracer, *, role, top_k, searcher):
        assert role == "staff"
        assert searcher is not None
        section = "forms" if query.startswith("Форма") else "report"
        tracer.emit("mcp.call", "MCP", "process", "Пошук", query)
        return [{"chunk_id": f"kn3-practice-examples#{section}", "section": section, "text": query}]

    monkeypatch.setattr(source_chat, "search", search)
    return TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


def test_live_route_returns_evidence_in_tool_order(client, monkeypatch):
    turns = [
        proposal("search_rules", {"query": "Вимоги КН-3", "top_k": 1}, "first"),
        proposal("search_rules", {"query": "Форма графіка", "top_k": 1}, "second"),
        ToolTurn(text="Графік є в додатку 3.", tool_calls=[]),
    ]
    monkeypatch.setattr(agent_chat, "chat_tools", ScriptedLLM(turns))

    response = client.post("/chat/sync", json=REQUEST, headers=STAFF)
    assert response.status_code == 200
    result = response.json()
    assert result["pipeline"] == "v11"
    assert result["status"] == "answered"
    assert result["model_calls"] == 3
    assert [row["chunk_id"] for row in result["answer"]["citations"]] == [
        "kn3-practice-examples#report", "kn3-practice-examples#forms",
    ]
    stages = [row["stage"] for row in result["trace"]]
    assert [stage for stage in stages if stage in {"agent.model", "mcp.call"}] == [
        "agent.model", "mcp.call", "agent.model", "mcp.call", "agent.model",
    ]
    assert client.get("/chat/kn3", headers=STAFF).json()["messages"][0]["content"] == REQUEST["message"]
    assert client.get("/chat/kn3", headers={**STAFF, "X-Demo-Student": "S-2040"}).json()["messages"] == []
    assert client.get("/chat/kn3").json()["messages"] == []


@pytest.mark.parametrize(("demo", "status"), [("repeat", "stuck"), ("budget", "budget_exhausted")])
def test_controlled_stops_do_not_call_provider(client, monkeypatch, demo, status):
    def unexpected_call(*_args):
        pytest.fail("Контрольований показ не повинен викликати провайдера.")

    monkeypatch.setattr(agent_chat, "chat_tools", unexpected_call)
    result = client.post("/chat/sync", json={**REQUEST, "demo": demo}, headers=STAFF).json()
    assert result["status"] == status
    assert result["model_calls"] == 0
    assert result["answer"]["citations"]
    assert "Форму графіка ще не знайдено" in result["answer"]["answer"]
    assert client.get("/chat/kn3", headers=STAFF).json()["messages"] == []


def test_config_and_corpus_access(client):
    assert client.get("/chat/config").json()["version"] == "v11"
    assert client.post("/chat/sync", json=REQUEST).status_code == 403
    assert client.post("/chat", json=REQUEST).status_code == 403
    html = client.get("/ui/v11").text           # тема 7: вебчат v11 теми 6 переїхав на /ui/v11
    assert 'id="version"' not in html
    assert 'id="demo"' in html


def test_sources_live_inside_app(monkeypatch, tmp_path):
    """Тексти наборів — у даних застосунку; корінь індексів — data/source-index або CAMPUS_SOURCE_INDEX_ROOT."""
    docs = source_chat.source_documents("kn-3-demo")
    assert docs == source_chat.ROOT / "data" / "source-docs" / "kn-3-demo"
    assert (docs / "kn3-practice-examples.md").is_file()
    assert (source_chat.source_documents("mup-2") / "mup2-procedure.md").is_file()
    monkeypatch.delenv("CAMPUS_SOURCE_INDEX_ROOT", raising=False)
    assert source_chat.index_root() == source_chat.ROOT / "data" / "source-index"
    monkeypatch.setenv("CAMPUS_SOURCE_INDEX_ROOT", str(tmp_path))
    assert source_chat.index_root() == tmp_path
    assert source_chat.enabled()
