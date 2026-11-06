import pytest

from campus_rag.metrics import (
    average_precision, hit_at_k, mean, precision_at_k, recall_at_k, reciprocal_rank,
)


def test_lecture_hand_example():
    """Три запити: потрібне на місці 1, на місці 3 і поза top-3 (розділ 3.9)."""
    runs = [(["a", "x", "y"], {"a"}), (["x", "y", "a"], {"a"}), (["x", "y", "z", "a"], {"a"})]
    assert mean([hit_at_k(r, rel, 3) for r, rel in runs]) == pytest.approx(2 / 3)
    assert mean([reciprocal_rank(r, rel, 3) for r, rel in runs]) == pytest.approx((1 + 1 / 3) / 3)


def test_precision_and_recall():
    retrieved, relevant = ["a", "x", "y"], {"a", "b"}
    assert precision_at_k(retrieved, relevant, 3) == pytest.approx(1 / 3)
    assert recall_at_k(retrieved, relevant, 3) == pytest.approx(1 / 2)


def test_average_precision():
    assert average_precision(["a", "x"], {"a"}) == 1
    assert average_precision(["x", "a", "b"], {"a", "b"}) == pytest.approx((1 / 2 + 2 / 3) / 2)


def test_report_distinguishes_retrieval_denominator_and_answer_set(index):
    from campus_rag.corpus import load_questions
    from campus_rag.eval import evaluate_retrieval

    result = evaluate_retrieval(index, load_questions(), ["v0"], k=3)["v0"]
    assert result["total_questions"] == 20
    assert result["scored_questions"] == 16
    assert result["cutoff"] == 3
