import pytest
from fastapi.testclient import TestClient
from app.main import app
import app.config as config

client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_test_storage(tmp_path):
    test_db = str(tmp_path / "test_storage.json")
    config.STORAGE_PATH = test_db
    config.MOCK_SCENARIO = "valid"
    yield

def test_ai_create_valid():
    # AC-4: Валідний текст (Катан та Мафія з динамічним розбором гравців і годин)
    res = client.post("/records/from-text", json={"text": "Додайте Катан на 3-4 гравців 75 хв"})
    assert res.status_code == 201
    body = res.json()
    assert "id" in body
    assert body["title"] == "Катан"
    assert body["players_min"] == 3
    assert body["players_max"] == 4
    assert body["duration_minutes"] == 75

    res_mafia = client.post("/records/from-text", json={"text": "Гра Мафія для 10 людей + 1 ведучий на 1 годину"})
    assert res_mafia.status_code == 201
    mafia_body = res_mafia.json()
    assert mafia_body["title"] == "Мафія"
    assert mafia_body["players_min"] == 11
    assert mafia_body["players_max"] == 11
    assert mafia_body["duration_minutes"] == 60

    res_list = client.get("/records")
    assert len(res_list.json()) == 2

def test_ai_create_incomplete():
    # AC-5
    res = client.post("/records/from-text", json={"text": "неповний опис гри"})
    assert res.status_code == 422
    assert "Clarification needed" in str(res.json())

    res_list = client.get("/records")
    assert len(res_list.json()) == 0

def test_ai_create_invalid_proposal():
    # AC-6: Структурна та змістовна відмова
    res_struct = client.post("/records/from-text", json={"text": "структурно_хибна відповідь"})
    assert res_struct.status_code == 422

    res_sem = client.post("/records/from-text", json={"text": "змістовно_хибна відповідь"})
    assert res_sem.status_code == 422

    res_list = client.get("/records")
    assert len(res_list.json()) == 0

def test_ai_provider_failure_fallback():
    # AC-7: Збій AI не ламає ручний маршрут
    res_ai = client.post("/records/from-text", json={"text": "виклич збій"})
    assert res_ai.status_code == 503

    # Ручне створення працює далі
    payload = {"title": "Ручний Катан", "players_min": 2, "players_max": 4, "duration_minutes": 60}
    res_manual = client.post("/records", json=payload)
    assert res_manual.status_code == 201

    res_list = client.get("/records")
    assert len(res_list.json()) == 1
    assert res_list.json()[0]["title"] == "Ручний Катан"
