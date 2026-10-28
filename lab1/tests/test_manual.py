import os
import pytest
from fastapi.testclient import TestClient
from app.main import app
import app.config as config

client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_test_storage(tmp_path):
    test_db = str(tmp_path / "test_storage.json")
    config.STORAGE_PATH = test_db
    yield

def test_get_records_empty_and_populated():
    # AC-1
    res = client.get("/records")
    assert res.status_code == 200
    assert res.json() == []

    payload = {"title": "Катан", "players_min": 3, "players_max": 4, "duration_minutes": 60}
    res_post = client.post("/records", json=payload)
    assert res_post.status_code == 201

    res_after = client.get("/records")
    assert res_after.status_code == 200
    records = res_after.json()
    assert len(records) == 1
    assert records[0]["title"] == "Катан"

def test_create_record_manual_valid():
    # AC-2
    payload = {"title": "Каркасон", "players_min": 2, "players_max": 5, "duration_minutes": 45}
    res = client.post("/records", json=payload)
    assert res.status_code == 201
    body = res.json()
    assert "id" in body
    assert body["title"] == "Каркасон"

def test_create_record_manual_invalid():
    # AC-3
    # players_min > players_max
    payload = {"title": "Хибна", "players_min": 5, "players_max": 2, "duration_minutes": 45}
    res = client.post("/records", json=payload)
    assert res.status_code == 422

    # duration > 600
    payload2 = {"title": "Хибна 2", "players_min": 2, "players_max": 4, "duration_minutes": 999}
    res2 = client.post("/records", json=payload2)
    assert res2.status_code == 422

    # Перевірка незмінності бази
    res_list = client.get("/records")
    assert len(res_list.json()) == 0
