"""Спільні заготовки тестів. Жоден тест не завантажує моделей і не ходить у мережу."""

from datetime import date

import pytest

from campus_rag.config import EVAL_TODAY
from campus_rag.corpus import load_chunks
from campus_rag.embeddings import HashEmbedder
from campus_rag.index import CampusIndex
from campus_rag.memory import SQLiteMemory
from campus_rag.rerank import KeywordOverlapReranker

TODAY: date = EVAL_TODAY


@pytest.fixture(scope="session")
def chunks():
    return load_chunks("headings")


@pytest.fixture(scope="session")
def chunk_by_id(chunks):
    return {c.chunk_id: c for c in chunks}


@pytest.fixture(scope="session")
def index(chunks):
    idx = CampusIndex(chunks, HashEmbedder(), path=None)      # Qdrant у пам'яті
    yield idx
    idx.close()


@pytest.fixture(scope="session")
def reranker():
    return KeywordOverlapReranker()


@pytest.fixture
def memory(tmp_path):
    return SQLiteMemory(tmp_path / "memory.sqlite")
