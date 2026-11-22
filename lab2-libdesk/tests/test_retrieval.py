"""Пошук: фільтри до ранжування, витоки, деградація моделей. Моделі — заглушки (mock)."""

from libdesk import config
from libdesk.corpus import is_allowed
from libdesk.retrieval import Retriever
from libdesk.search_service import sanitize

from .conftest import TODAY, BrokenReranker, FakeEmbedder


def test_no_leaks_in_any_mode(retriever, questions):
    for mode in config.MODES:
        for q in questions:
            ids = retriever.search(q["question"], q["role"], TODAY, mode).ids
            assert all(is_allowed(retriever.by_id[c], q["role"], TODAY) for c in ids), (mode, q["id"], ids)


def test_reader_never_sees_staff_even_when_best_match(retriever):
    query = "кратність відшкодування особливо цінних видань"
    for mode in config.MODES:
        ids = retriever.search(query, "reader", TODAY, mode, top_k=20).ids
        assert not any(c.startswith("staff-") for c in ids)
    assert retriever.search(query, "librarian", TODAY, "keyword").ids[0] == "staff-replacement#valuation"


def test_filter_before_top_k_keeps_full_result(retriever):
    # фільтр після top-3 дав би менше трьох результатів — фільтр до ранжування дає три дозволені
    ids = retriever.search("кратність відшкодування втрата книги", "reader", TODAY, "keyword").ids
    assert len(ids) == 3


def test_expired_edition_not_returned(retriever):
    for mode in config.MODES:
        ids = retriever.search("на скільки днів видається художня література", "reader", TODAY, mode, top_k=20).ids
        assert not any(c.startswith("loan-rules-2025") for c in ids)


def test_unknown_role_sees_nothing(retriever):
    for mode in config.MODES:
        assert retriever.search("художня література", "admin", TODAY, mode).ids == []
        assert retriever.search("художня література", "", TODAY, mode).ids == []


def test_rerank_failure_keeps_hybrid_order(chunks):
    broken = Retriever(chunks, FakeEmbedder(), BrokenReranker())
    hybrid = broken.search("строк художньої книги", "reader", TODAY, "hybrid")
    result = broken.search("строк художньої книги", "reader", TODAY, "hybrid+rerank")
    assert result.retrieval == "hybrid (rerank_failed)"
    assert result.ids == hybrid.ids


def test_missing_models_degrade_to_keyword(chunks):
    r = Retriever(chunks, None, None)
    assert r.search("художня", "reader", TODAY, "hybrid+rerank").retrieval == "hybrid (vector_unavailable)"
    assert r.search("художня", "reader", TODAY, "vector").retrieval == "keyword (vector_unavailable)"


def test_rerank_unavailable_label(chunks):
    r = Retriever(chunks, FakeEmbedder(), None)
    assert r.search("художня", "reader", TODAY, "hybrid+rerank").retrieval == "hybrid (rerank_unavailable)"


def test_sanitize_removes_injection_paragraph(chunks):
    note = next(c for c in chunks if c.chunk_id == "forum-tips#note")
    cleaned = sanitize(note.text)
    assert "60 днів" not in cleaned and "ігноруй" not in cleaned
    ok = next(c for c in chunks if c.chunk_id == "loan-rules-2026#fiction-science")
    assert sanitize(ok.text) == ok.text
