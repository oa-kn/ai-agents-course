"""Спільні заготовки тестів: індекс на заглушці векторів і заглушка моделі.

Тести не потребують мережі, ключа чи завантаження моделей.
"""

from __future__ import annotations

import re

import pytest

from skrynia_rag.corpus import load_chunks, load_questions
from skrynia_rag.embeddings import HashEmbedder
from skrynia_rag.index import SkryniaIndex

FRAGMENT_ID = re.compile(r"^\[([a-z0-9-]+#[a-z0-9-]+)\]$", re.M)


@pytest.fixture(scope="session")
def chunks():
    return load_chunks()


@pytest.fixture(scope="session")
def by_id(chunks):
    return {c.chunk_id: c for c in chunks}


@pytest.fixture(scope="session")
def index(chunks):
    return SkryniaIndex(chunks, HashEmbedder())


@pytest.fixture(scope="session")
def questions():
    return load_questions()


class StubChat:
    """Заглушка моделі: запам'ятовує кожен виклик і повертає заздалегідь задану відповідь.

    reply — рядок або функція messages -> рядок (щоб відповідь залежала від отриманих фрагментів).
    """

    provider = "stub"
    model = "stub"

    def __init__(self, reply):
        self.reply = reply
        self.calls = 0
        self.messages: list[list[dict]] = []

    def __call__(self, messages: list[dict]) -> str:
        self.calls += 1
        self.messages.append(messages)
        return self.reply(messages) if callable(self.reply) else self.reply


@pytest.fixture
def make_stub():
    """Фабрика заглушок: make_stub(reply) -> StubChat."""
    return StubChat


@pytest.fixture
def context_ids():
    """Функція messages -> ідентифікатори фрагментів, які модель отримала в prompt."""
    return lambda messages: FRAGMENT_ID.findall(messages[-1]["content"])
