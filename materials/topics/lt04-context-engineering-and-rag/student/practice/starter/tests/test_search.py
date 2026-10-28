"""Результат 2: фільтри доступу й чинності спрацьовують до ранжування."""

from dataclasses import replace
from datetime import date

import pytest

from skrynia_rag.config import EVAL_TODAY
from skrynia_rag.search import is_allowed, search


@pytest.mark.parametrize("role, audience, expected", [
    ("user", "user", True),
    ("user", "admin", False),
    ("admin", "user", True),
    ("admin", "admin", True),
    ("guest", "user", False),          # невідома роль не бачить нічого
])
def test_is_allowed_by_role(by_id, role, audience, expected):
    chunk = replace(by_id["sharing#links"], audience=audience)
    assert is_allowed(chunk, role, EVAL_TODAY) is expected


@pytest.mark.parametrize("chunk_id, day, expected", [
    ("tariffs-2025#plans", date(2025, 6, 1), True),
    ("tariffs-2025#plans", date(2026, 1, 31), True),     # останній день чинності включно
    ("tariffs-2025#plans", date(2026, 2, 1), False),
    ("tariffs-2026#plans", date(2026, 1, 31), False),    # новий тариф ще не діє
    ("tariffs-2026#plans", date(2026, 2, 1), True),
    ("tariffs-2026#plans", EVAL_TODAY, True),
])
def test_is_allowed_by_validity(by_id, chunk_id, day, expected):
    assert is_allowed(by_id[chunk_id], "user", day) is expected


def test_user_gets_k_results_without_admin_chunks(index, by_id):
    query = by_id["admin-runbook#manual-refund"].text     # без фільтра цей фрагмент був би першим
    top = search(index, query, "user", EVAL_TODAY, k=3)
    assert len(top) == 3                                  # фільтр після top-3 дав би лише 2
    assert all(index.chunk_by_id[cid].audience == "user" for cid, _ in top)


def test_admin_sees_internal_runbook(index, by_id):
    query = by_id["admin-runbook#manual-refund"].text
    top = search(index, query, "admin", EVAL_TODAY, k=3)
    assert top[0][0] == "admin-runbook#manual-refund"


@pytest.mark.parametrize("role", ["user", "admin"])
def test_cancelled_tariff_is_never_returned(index, by_id, role):
    query = by_id["tariffs-2025#plans"].text
    top = search(index, query, role, EVAL_TODAY, k=3)
    assert len(top) == 3
    assert not any(cid.startswith("tariffs-2025") for cid, _ in top)


def test_public_questions_have_no_leaks(index, questions):
    for q in questions:
        for cid, _ in search(index, q.question, q.role, EVAL_TODAY, k=10):
            chunk = index.chunk_by_id[cid]
            assert q.role == "admin" or chunk.audience == "user", (q.id, cid)
            assert chunk.valid_from <= EVAL_TODAY.isoformat() <= chunk.valid_to, (q.id, cid)
