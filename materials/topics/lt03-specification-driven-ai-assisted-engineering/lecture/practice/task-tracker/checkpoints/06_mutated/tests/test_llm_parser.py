"""Як LLMParser називає збої провайдера. Замість мережі — підставний клієнт (AC4, AC7)."""

from datetime import date
from types import SimpleNamespace

import httpx
import openai
import pytest

from app.parser import LLMParser, ParseFailure

TODAY = date(2026, 10, 12)
REQUEST = httpx.Request("POST", "https://example.invalid/v1/chat/completions")


def fake_client(result=None, error=None):
    def create(**kwargs):
        fake_client.last_kwargs = kwargs
        if error is not None:
            raise error
        return result

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def completion(content, finish_reason="stop", refusal=None):
    message = SimpleNamespace(content=content, refusal=refusal)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)])


def parser_with(**kwargs):
    return LLMParser("openai", "test-model", fake_client(**kwargs))


def status_error(cls, code):
    return cls("error", response=httpx.Response(code, request=REQUEST), body=None)


def test_valid_json_becomes_proposal():
    proposal = parser_with(result=completion('{"title": "Звіт", "due_date": null, "priority": null, "tags": []}')).propose("Звіт", TODAY)
    assert proposal.title == "Звіт"


def test_today_is_sent_to_model():
    parser_with(result=completion('{"title": "Звіт"}')).propose("Звіт", TODAY)
    system = fake_client.last_kwargs["messages"][0]["content"]
    assert "2026-10-12" in system and "понеділок" in system


@pytest.mark.parametrize(
    "error, state",
    [
        (openai.APITimeoutError(request=REQUEST), "timeout"),
        (status_error(openai.RateLimitError, 429), "rate_limited"),
        (status_error(openai.InternalServerError, 503), "provider_unavailable"),
        (status_error(openai.AuthenticationError, 401), "provider_unavailable"),
        (openai.APIConnectionError(request=REQUEST), "provider_unavailable"),
    ],
    ids=["timeout", "429", "503", "401", "connection"],
)
def test_provider_errors_are_named(error, state):
    with pytest.raises(ParseFailure) as caught:
        parser_with(error=error).propose("Звіт", TODAY)
    assert caught.value.state == state


@pytest.mark.parametrize(
    "result, state",
    [
        (completion("не JSON"), "invalid_structure"),
        (completion('{"due_date": "2026-10-16"}'), "invalid_structure"),
        (completion('{"title": "Зві', finish_reason="length"), "incomplete"),
        (completion(None, refusal="Не можу допомогти"), "refused"),
    ],
    ids=["not-json", "no-title", "length", "refusal"],
)
def test_bad_responses_are_named(result, state):
    with pytest.raises(ParseFailure) as caught:
        parser_with(result=result).propose("Звіт", TODAY)
    assert caught.value.state == state


def test_missing_key_is_provider_unavailable_without_network(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    parser = LLMParser.from_env("openai")
    with pytest.raises(ParseFailure) as caught:
        parser.propose("Звіт", TODAY)
    assert caught.value.state == "provider_unavailable"
