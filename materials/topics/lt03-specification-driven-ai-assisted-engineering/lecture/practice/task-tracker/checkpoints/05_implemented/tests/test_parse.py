"""Тести POST /tasks/parse. Модель замінено заглушкою: мережі й ключа не потрібно (AC7).

Очікувані значення взято зі специфікації (specs/001-parse-task-from-text/spec.md),
а не обчислено кодом застосунку.
"""

from datetime import date

import pytest

from app.clock import get_today
from app.main import app
from app.parser import ModelProposal, ParseFailure, get_parser

TODAY = date(2026, 10, 12)  # понеділок


class StubParser:
    """Заглушка моделі: віддає заздалегідь задані відповіді або збої по черзі."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0
        self.seen_today = None

    def propose(self, text, today):
        self.calls += 1
        self.seen_today = today
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return ModelProposal(**item)


@pytest.fixture
def use_parser(client):
    def install(*responses):
        stub = StubParser(*responses)
        app.dependency_overrides[get_parser] = lambda: stub
        app.dependency_overrides[get_today] = lambda: TODAY
        return stub

    return install


VALID = {"title": "Здати звіт", "due_date": "2026-10-16", "priority": "high", "tags": ["навчання"]}


# AC1
def test_valid_phrase_creates_parsed_task(client, use_parser):
    use_parser(VALID)
    response = client.post("/tasks/parse", json={"text": "Здати звіт до п'ятниці, терміново"})
    assert response.status_code == 201
    body = response.json()
    assert body == {
        "id": 1,
        "title": "Здати звіт",
        "due_date": "2026-10-16",
        "priority": "high",
        "tags": ["навчання"],
        "parsed": True,
        "path": "llm",
        "reason": None,
        "needs_review": False,
    }
    listed = client.get("/tasks").json()
    assert listed == [{k: body[k] for k in ("id", "title", "due_date", "priority", "tags")}]


# AC2
def test_application_passes_today_to_model(client, use_parser):
    stub = use_parser(VALID)
    client.post("/tasks/parse", json={"text": "Здати звіт до п'ятниці"})
    assert stub.seen_today == TODAY


@pytest.mark.parametrize(
    ("text", "model_date", "expected_date"),
    [
        ("Здати звіт до п'ятниці", "2026-10-14", "2026-10-16"),
        ("Підготувати презентацію на наступний понеділок", "2026-10-16", "2026-10-19"),
        ("Надіслати документ наступного вівторка", None, "2026-10-13"),
    ],
)
def test_explicit_weekday_date_overrides_model(client, use_parser, text, model_date, expected_date):
    use_parser({**VALID, "due_date": model_date})
    body = client.post("/tasks/parse", json={"text": text}).json()
    assert body["due_date"] == expected_date
    assert body["path"] == "llm"


def test_ambiguous_weekday_dates_keep_model_proposal(client, use_parser):
    use_parser({**VALID, "due_date": "2026-10-14"})
    body = client.post(
        "/tasks/parse", json={"text": "Здати звіт до п'ятниці або до понеділка"}
    ).json()
    assert body["due_date"] == "2026-10-14"


@pytest.mark.parametrize("model_priority", [None, "medium", "high"])
def test_explicit_low_priority_overrides_model(client, use_parser, model_priority):
    use_parser({**VALID, "priority": model_priority})
    body = client.post(
        "/tasks/parse", json={"text": "Колись переглянути нотатки, не горить"}
    ).json()
    assert body["priority"] == "low"
    assert body["path"] == "llm"


def test_conflicting_low_and_urgent_cues_keep_model_priority(client, use_parser):
    use_parser({**VALID, "priority": "high"})
    body = client.post(
        "/tasks/parse", json={"text": "Не горить, але терміново переглянути звіт"}
    ).json()
    assert body["priority"] == "high"


def test_missing_priority_defaults_to_medium(client, use_parser):
    use_parser({"title": "Купити молоко", "due_date": None, "priority": None, "tags": []})
    body = client.post("/tasks/parse", json={"text": "Купити молоко"}).json()
    assert body["priority"] == "medium"
    assert body["parsed"] is True


def test_due_date_today_is_allowed(client, use_parser):
    use_parser({**VALID, "due_date": "2026-10-12"})
    body = client.post("/tasks/parse", json={"text": "Сьогодні здати звіт"}).json()
    assert body["due_date"] == "2026-10-12"
    assert body["path"] == "llm"


# AC3
def test_past_due_date_goes_to_fallback(client, use_parser):
    stub = use_parser({**VALID, "due_date": "2026-10-11"})
    body = client.post("/tasks/parse", json={"text": "Вчора треба було здати есе"}).json()
    assert body["path"] == "rules_fallback"
    assert body["reason"] == "invalid_semantics"
    assert body["due_date"] is None
    assert stub.calls == 1  # змістову помилку повтор не виправляє


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"priority": "critical"},
        {"title": "   "},
        {"title": "х" * 201},
        {"due_date": "2026-02-30"},
    ],
    ids=["priority-critical", "blank-title", "long-title", "impossible-date"],
)
def test_invalid_model_values_never_saved(client, use_parser, bad_fields):
    stub = use_parser({**VALID, **bad_fields})
    body = client.post("/tasks/parse", json={"text": "Прибрати в кімнаті"}).json()
    assert body["path"] == "rules_fallback"
    assert body["reason"] == "invalid_semantics"
    assert body["priority"] == "medium"
    assert body["title"] == "Прибрати в кімнаті"
    assert stub.calls == 1


def test_tags_are_normalized_by_application(client, use_parser):
    use_parser({**VALID, "tags": ["Робота", "робота", "#Дім", " ", "a", "b", "c", "d"]})
    body = client.post("/tasks/parse", json={"text": "Задача"}).json()
    assert body["tags"] == ["робота", "дім", "a", "b", "c"]


# AC4
def test_timeout_is_retried_once_then_succeeds(client, use_parser):
    stub = use_parser(ParseFailure("timeout"), VALID)
    body = client.post("/tasks/parse", json={"text": "Здати звіт"}).json()
    assert body["parsed"] is True
    assert body["path"] == "llm"
    assert stub.calls == 2


def test_rate_limited_twice_falls_back_with_reason(client, use_parser):
    stub = use_parser(ParseFailure("rate_limited"), ParseFailure("rate_limited"))
    response = client.post("/tasks/parse", json={"text": "Здати звіт"})
    assert response.status_code == 201
    body = response.json()
    assert body["path"] == "rules_fallback"
    assert body["reason"] == "rate_limited"
    assert body["needs_review"] is True
    assert stub.calls == 2


@pytest.mark.parametrize("state", ["provider_unavailable", "invalid_structure", "incomplete", "refused"])
def test_non_retryable_failures_fall_back_without_retry(client, use_parser, state):
    stub = use_parser(ParseFailure(state))
    response = client.post("/tasks/parse", json={"text": "Здати звіт"})
    assert response.status_code == 201
    body = response.json()
    assert (body["parsed"], body["path"], body["reason"], body["needs_review"]) == (False, "rules_fallback", state, True)
    assert stub.calls == 1


def test_unexpected_client_error_never_becomes_500(client, use_parser):
    use_parser(RuntimeError("SDK зламався"))
    response = client.post("/tasks/parse", json={"text": "Здати звіт"})
    assert response.status_code == 201
    assert response.json()["reason"] == "provider_unavailable"


def test_fallback_takes_only_unambiguous_values(client, use_parser):
    use_parser(ParseFailure("provider_unavailable"))
    text = "Оплатити інтернет 2026-10-20 #дім #Дім терміново"
    body = client.post("/tasks/parse", json={"text": text}).json()
    assert body["title"] == text
    assert body["due_date"] == "2026-10-20"
    assert body["priority"] == "medium"
    assert body["tags"] == ["дім"]


def test_fallback_ignores_past_iso_date(client, use_parser):
    use_parser(ParseFailure("provider_unavailable"))
    body = client.post("/tasks/parse", json={"text": "Есе 2026-10-01"}).json()
    assert body["due_date"] is None


def test_fallback_task_appears_in_list(client, use_parser):
    use_parser(ParseFailure("refused"))
    client.post("/tasks/parse", json={"text": "Купити молоко"})
    assert [task["title"] for task in client.get("/tasks").json()] == ["Купити молоко"]


# AC5
@pytest.mark.parametrize("text", ["", "   ", "х" * 501], ids=["empty", "blank", "501-chars"])
def test_invalid_text_is_rejected_without_model_call(client, use_parser, text):
    stub = use_parser(VALID)
    response = client.post("/tasks/parse", json={"text": text})
    assert response.status_code == 422
    assert stub.calls == 0


def test_text_of_500_chars_is_accepted(client, use_parser):
    use_parser(VALID)
    assert client.post("/tasks/parse", json={"text": "х" * 500}).status_code == 201
