"""Результат 1: фрагменти з метаданими й векторний пошук."""

import re

import numpy as np

from skrynia_rag.config import DOCS_DIR
from skrynia_rag.corpus import FOREVER, load_documents, split_document


def sections_in_files() -> int:
    """Кількість розділів, порахована прямо з файлів, без коду, який перевіряємо."""
    return sum(len(re.findall(r"^## ", p.read_text(encoding="utf-8"), re.M)) for p in DOCS_DIR.glob("*.md"))


def test_one_chunk_per_section(chunks):
    assert len(chunks) == sections_in_files() == 37


def test_chunk_ids_follow_section_anchors():
    doc = next(d for d in load_documents() if d.doc_id == "tariffs-2026")
    assert [c.chunk_id for c in split_document(doc)] == [
        "tariffs-2026#plans", "tariffs-2026#billing", "tariffs-2026#trash", "tariffs-2026#over-quota",
    ]


def test_chunk_ids_are_unique(chunks):
    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids))


def test_metadata_is_copied_from_document(by_id):
    old = by_id["tariffs-2025#plans"]
    assert (old.valid_from, old.valid_to, old.audience) == ("2025-01-01", "2026-01-31", "user")
    assert by_id["tariffs-2026#plans"].valid_to == FOREVER
    assert by_id["admin-runbook#manual-refund"].audience == "admin"
    assert by_id["forum-free-space#free-space"].source == "forum"
    assert by_id["sharing#links"].source == "official"


def test_chunk_text_is_self_contained(by_id):
    chunk = by_id["error-codes#sk-507"]
    assert chunk.text.startswith("Коди помилок «Скрині» › SK-507: закінчилося місце\n")
    assert "обсяг файлів досяг квоти тарифу" in chunk.text
    assert "{#" not in chunk.text


def test_index_has_one_normalized_vector_per_chunk(index):
    assert index.vectors.shape == (37, 384)
    assert np.allclose(np.linalg.norm(index.vectors, axis=1), 1.0)


def test_vector_search_ranks_exact_text_first(index, by_id):
    top = index.vector_search(by_id["sharing#revoke"].text, k=5)
    assert len(top) == 5
    assert top[0][0] == "sharing#revoke"
    scores = [score for _, score in top]
    assert scores == sorted(scores, reverse=True)


def test_vector_search_mask_excludes_rows_before_ranking(index, by_id):
    allowed = np.array([c.audience == "user" for c in index.chunks])
    top = index.vector_search(by_id["admin-runbook#manual-refund"].text, k=3, allowed=allowed)
    assert len(top) == 3
    assert all(index.chunk_by_id[cid].audience == "user" for cid, _ in top)
