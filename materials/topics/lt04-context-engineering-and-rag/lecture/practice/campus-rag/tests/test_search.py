"""Правила доступу й чинності перевіряються кодом, а не проханням у prompt."""

import pytest

from campus_rag.corpus import load_questions
from campus_rag.index import build_inverted_index, rrf
from campus_rag.search import search

from conftest import TODAY


@pytest.mark.parametrize("version", ["v2", "v3", "v4"])
def test_staff_chunk_never_reaches_student(index, reranker, version):
    for q in load_questions():                       # усі 20 питань еталонного набору
        ids = [cid for cid, _ in search(index, q.text, role="student", today=TODAY, k=20,
                                        version=version, reranker=reranker)]
        assert not any(index.chunk_by_id[cid].access == "staff" for cid in ids)


@pytest.mark.parametrize("version", ["v2", "v3", "v4"])
def test_outdated_rule_is_filtered(index, reranker, version):
    ids = [cid for cid, _ in search(index, "Скільки днів є на апеляцію?", "student", TODAY,
                                    k=20, version=version, reranker=reranker)]
    assert "reg-grading-v1#appeal" not in ids


def test_staff_sees_staff_chunks(index):
    ids = [cid for cid, _ in index.vector_search("протокол апеляційної комісії", "staff", TODAY, k=20)]
    assert "staff-grading-guide#appeals" in ids


def test_unfiltered_versions_can_leak(index):
    """v1 без фільтрів: саме тому фільтри з'являються у v2."""
    ids = [cid for cid, _ in index.bm25_search("протокол апеляції", k=3)]
    assert "staff-grading-guide#appeals" in ids


def test_filter_before_ranking_keeps_k_results(index):
    hits = index.bm25_search_filtered("апеляції оцінювання", "student", TODAY, k=3)
    assert len(hits) == 3


def test_bm25_finds_exact_code_first(index):
    assert index.bm25_search("E-1042", k=1)[0][0] == "sync-error-e1042#meaning"


def test_inverted_index_splits_code(chunks):
    inv = build_inverted_index(chunks)
    assert "sync-error-e1042#meaning" in inv["1042"]


def test_rrf_matches_lecture_example():
    bm25 = ["E-1042", "FAQ", "reg"]
    vectors = ["FAQ", "reg", "E-1042"]
    fused = dict(rrf(bm25, vectors))
    assert fused["FAQ"] == pytest.approx(1 / 62 + 1 / 61)
    assert round(fused["FAQ"], 5) == 0.03252
    assert round(fused["E-1042"], 5) == 0.03227
    assert round(fused["reg"], 5) == 0.03200
    assert [cid for cid, _ in rrf(bm25, vectors)] == ["FAQ", "E-1042", "reg"]
