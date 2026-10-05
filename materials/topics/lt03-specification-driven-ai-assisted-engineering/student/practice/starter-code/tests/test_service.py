"""Тести шляху clarify(). Модель замінено заглушкою: мережі й ключа не потрібно.

Ці тести проходять і до реалізації policy: у них модель не повертає пропозицію,
тож правила застосунку не викликаються. Тести для своїх критеріїв допишіть поруч.
"""

import pytest

from bug_report_clarifier.models import ClarifyFailure
from bug_report_clarifier.service import clarify

from .conftest import COMPONENTS

REPORT = "Не можу оформити замовлення: кнопка «Оплатити» нічого не робить"


@pytest.mark.parametrize("text", ["", "   ", "х" * 2001], ids=["empty", "blank", "2001-chars"])
def test_invalid_text_is_rejected_without_model_call(stub, text):
    proposer = stub({"summary": "не має викликатися"})
    with pytest.raises(ValueError):
        clarify(text, proposer, COMPONENTS)
    assert proposer.calls == 0


def test_provider_unavailable_goes_to_fallback_without_retry(stub):
    proposer = stub(ClarifyFailure("provider_unavailable"))
    outcome = clarify(REPORT, proposer, COMPONENTS)
    assert outcome.status == "rules_fallback"
    assert outcome.path == "rules_fallback"
    assert outcome.reason == "provider_unavailable"
    assert outcome.card.summary == REPORT
    assert outcome.card.component is None
    assert len(outcome.questions) == 5
    assert proposer.calls == 1


def test_timeout_twice_goes_to_fallback_after_one_retry(stub):
    proposer = stub(ClarifyFailure("timeout"), ClarifyFailure("timeout"))
    outcome = clarify(REPORT, proposer, COMPONENTS)
    assert outcome.path == "rules_fallback"
    assert outcome.reason == "timeout"
    assert proposer.calls == 2


def test_unexpected_client_error_never_escapes(stub):
    proposer = stub(RuntimeError("щось зовсім непередбачене"))
    outcome = clarify(REPORT, proposer, COMPONENTS)
    assert outcome.reason == "provider_unavailable"


@pytest.mark.skip(reason="Приклад: зніміть skip, коли реалізуєте review_proposal")
def test_complete_report_example(stub):
    proposer = stub(
        {
            "summary": "Кнопка «Оплатити» не реагує",
            "component": "checkout",
            "severity": "high",
            "steps": ["1. Додати товар у кошик", "2. Відкрити оформлення", "3. Натиснути «Оплатити»"],
            "expected": "Відкривається сторінка оплати",
            "actual": "Нічого не відбувається",
        }
    )
    outcome = clarify(REPORT, proposer, COMPONENTS)
    assert outcome.status == "complete"
    assert outcome.path == "llm"
    assert outcome.card.steps == ["Додати товар у кошик", "Відкрити оформлення", "Натиснути «Оплатити»"]
    assert outcome.questions == []
    assert proposer.calls == 1
    assert proposer.seen_components == COMPONENTS
