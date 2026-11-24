from campus_rag.corpus import FOREVER, load_documents, load_chunks, load_questions
from campus_rag.rag import normalize

APPEAL = "апеляцію подають протягом трьох робочих днів після оприлюднення оцінки"


def test_corpus_has_twelve_documents_with_metadata():
    docs = load_documents()
    assert len(docs) == 12
    for d in docs:
        assert d.access in ("public", "staff")
        assert d.sections(), d.doc_id


def test_chunk_ids_are_unique_and_stable(chunks):
    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids))
    assert "reg-grading-v2#appeal" in ids
    assert "faq-grades#who" in ids


def test_chunks_inherit_document_metadata(chunk_by_id):
    staff = chunk_by_id["staff-grading-guide#appeals"]
    assert staff.access == "staff"
    old = chunk_by_id["reg-grading-v1#appeal"]
    assert (old.valid_from, old.valid_to) == ("2024-09-01", "2025-08-31")
    assert chunk_by_id["reg-grading-v2#appeal"].valid_to == FOREVER


def test_heading_chunk_carries_title_and_full_answer(chunk_by_id):
    text = chunk_by_id["reg-grading-v2#appeal"].text
    assert text.startswith("Регламент оцінювання v2 › Апеляція")
    assert APPEAL in normalize(text)


def test_fixed_split_cuts_the_appeal_sentence():
    fixed = [c for c in load_chunks("fixed") if c.doc_id == "reg-grading-v2"]
    assert not any(APPEAL in normalize(c.text) for c in fixed)
    seventh, eighth = fixed[6], fixed[7]                     # фрагменти 7 і 8, як на рисунку 14
    assert seventh.text.endswith("Апеляцію подають протягом ")
    assert eighth.text.startswith("трьох робочих днів")


def test_eval_set_points_to_existing_chunks(chunk_by_id):
    questions = load_questions()
    assert len(questions) == 20
    for q in questions:
        assert set(q.relevant) <= set(chunk_by_id), q.id
        assert q.expected_status in ("answered", "no_answer", "clarify")
