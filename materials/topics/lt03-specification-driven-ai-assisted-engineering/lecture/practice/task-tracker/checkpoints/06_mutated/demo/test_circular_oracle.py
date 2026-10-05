"""Демонстрація circular testing (тест, що перевіряє код самим кодом).

Запуск: uv run pytest demo/test_circular_oracle.py -v
Фікстура навмисно «ламає» normalize_tags: функція перестає переводити теги в нижній регістр.
- circular-тест бере очікування з тієї самої функції, тому лишається зеленим;
- тест з очікуванням зі специфікації падає й показує помилку.
Цей файл не входить до звичайного запуску pytest (testpaths = ["tests"]).
"""

import pytest

import app.policy
from app.parser import ModelProposal
from app.policy import validate_proposal
from tests.test_parse import TODAY

RAW_TAGS = ["Робота", "#Дім"]


def broken_normalize_tags(raw_tags):
    result = []
    for tag in raw_tags:
        clean = tag.strip().lstrip("#").strip()  # помилка: немає .lower()
        if clean and clean not in result:
            result.append(clean)
    return result[:5]


@pytest.fixture(autouse=True)
def break_normalization(monkeypatch):
    monkeypatch.setattr(app.policy, "normalize_tags", broken_normalize_tags)


def proposal():
    return ModelProposal(title="Задача", due_date=None, priority=None, tags=RAW_TAGS)


def test_circular_oracle_stays_green():
    expected = app.policy.normalize_tags(RAW_TAGS)  # очікування з того самого коду
    assert validate_proposal(proposal(), TODAY).tags == expected


def test_independent_oracle_catches_bug():
    expected = ["робота", "дім"]  # очікування зі специфікації
    assert validate_proposal(proposal(), TODAY).tags == expected
