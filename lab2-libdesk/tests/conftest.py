"""Спільні заглушки для тестів. Справжні моделі HF і LLM у тестах не викликаються (це mock)."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from libdesk import config  # noqa: E402
from libdesk.corpus import load_corpus  # noqa: E402
from libdesk.retrieval import Retriever, words  # noqa: E402
from libdesk.search_service import SearchService  # noqa: E402

TODAY = date(2026, 11, 22)


class FakeEmbedder:
    """Детерміновані «вектори» з хешованих триграм символів — замінник E5 у тестах."""

    name = "fake-trigram"

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(256)
        for w in words(text):
            w = f"#{w}#"
            for i in range(len(w) - 2):
                v[int(hashlib.md5(w[i:i + 3].encode()).hexdigest(), 16) % 256] += 1
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_passages(self, texts):
        return np.array([self._vec(t) for t in texts])

    def embed_query(self, text):
        return self._vec(text)


class FakeReranker:
    name = "fake-overlap"

    def score(self, query, texts):
        q = set(words(query))
        return [len(q & set(words(t))) / (1 + len(set(words(t)))) for t in texts]


class BrokenReranker:
    name = "broken"

    def score(self, query, texts):
        raise RuntimeError("reranker crashed")


@pytest.fixture(scope="session")
def chunks():
    return load_corpus(config.DOCS_DIR)


@pytest.fixture(scope="session")
def retriever(chunks):
    return Retriever(chunks, FakeEmbedder(), FakeReranker())


@pytest.fixture(scope="session")
def search(retriever):
    return SearchService(retriever)


@pytest.fixture
def questions():
    with config.EVAL_SET.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


# --- фальшивий клієнт Responses API ------------------------------------------------------------

def text_response(text: str):
    return SimpleNamespace(output_text=text, output=[SimpleNamespace(
        type="message", model_dump=lambda **_: {"type": "message", "role": "assistant",
                                                 "content": [{"type": "output_text", "text": text}]})])


def call_response(*calls: tuple[str, dict | str], text: str = ""):
    items = []
    for i, (name, args) in enumerate(calls, 1):
        arguments = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
        item = {"type": "function_call", "name": name, "arguments": arguments, "call_id": f"call_{i}"}
        items.append(SimpleNamespace(**item, model_dump=(lambda d=item: (lambda **_: dict(d)))()))
    return SimpleNamespace(output_text=text, output=items)


class ScriptedResponses:
    """client.responses.create повертає підготовлені відповіді по черзі й запам'ятовує запити."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests: list[dict] = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(kwargs)
        return reply


class FakeClient:
    def __init__(self, *replies):
        self.responses = ScriptedResponses(*replies)


class Clock:
    def __init__(self, now: datetime | None = None):
        self.now = now or datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now
