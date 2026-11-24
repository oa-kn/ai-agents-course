from fastapi import FastAPI
from fastapi.testclient import TestClient
from lapka_tools import external_mcp as m


def client():
    app = FastAPI()
    app.include_router(m.make_router())
    return TestClient(app)


def test_config_has_no_credentials():
    data = client().get("/files/config").json()
    assert data["requires_api_key"] is False
    assert data["allowed_tools"] == ["list_directory", "read_text_file"]


def test_unavailable_is_not_empty_result(monkeypatch):
    async def failure(**kwargs):
        raise m.FilesystemFailure("server_not_installed")
    monkeypatch.setattr(m, "inspect_files", failure)
    response = client().post("/files/compare")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "error": "server_not_installed"}


def test_route_calls_host(monkeypatch):
    async def success(**kwargs):
        return {"status": "ok", "changes": [{"field": "example"}]}
    monkeypatch.setattr(m, "inspect_files", success)
    assert client().post("/files/compare").json()["changes"] == [{"field": "example"}]


def test_todo_is_not_hidden_as_server_failure(monkeypatch):
    import pytest
    async def todo(**kwargs):
        raise NotImplementedError("student task")
    monkeypatch.setattr(m, "inspect_files", todo)
    with pytest.raises(NotImplementedError, match="student task"):
        client().post("/files/compare")
