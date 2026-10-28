"""Маршрут моделі генерації: адреса й модель у коді, з .env береться лише ключ провайдера. Мережа не потрібна."""

import campus_rag.llm as llm


def test_openrouter_route_is_default(monkeypatch):
    monkeypatch.setattr(llm, "load_env", lambda: None)      # не читаємо справжній .env
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    assert llm.route() == (llm.OPENROUTER_BASE_URL, llm.OPENROUTER_MODEL, "OPENROUTER_API_KEY")
    assert llm.api_key() == "test-openrouter"
    assert llm.model_name() == "dots-studio/dots-3-note-preview:free"


def test_openai_route_uses_its_own_key(monkeypatch):
    monkeypatch.setattr(llm, "load_env", lambda: None)
    monkeypatch.setattr(llm, "PROVIDER", "openai")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    assert llm.api_key() == "test-openai"
    assert llm.model_name() == llm.OPENAI_MODEL


def test_missing_key_is_reported_without_value(monkeypatch):
    monkeypatch.setattr(llm, "load_env", lambda: None)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert llm.has_key() is False
