from campus_rag.corpus import FOREVER, load_documents, load_chunks, load_questions
from campus_rag.rag import normalize

KEY = "паперовий та електронний примірники роботи не пізніше ніж за 8 календарних днів до засідання екзаменаційної комісії"


def test_corpus_has_twelve_documents_with_metadata():
    docs = load_documents()
    assert len(docs) == 12
    for d in docs:
        assert d.access in ("public", "staff")
        assert d.sections(), d.doc_id


def test_chunk_ids_are_unique_and_stable(chunks):
    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids))
    assert "thesis-regulation-v2#submission" in ids
    assert "faq-defense#who" in ids


def test_chunks_inherit_document_metadata(chunk_by_id):
    staff = chunk_by_id["staff-theses-memo#publication-control"]
    assert staff.access == "staff"
    old = chunk_by_id["thesis-regulation-v1#submission"]
    assert (old.valid_from, old.valid_to) == ("2020-09-01", "2026-06-25")
    assert chunk_by_id["thesis-regulation-v2#submission"].valid_to == FOREVER


def test_heading_chunk_carries_title_and_full_answer(chunk_by_id):
    text = chunk_by_id["thesis-regulation-v2#submission"].text
    assert text.startswith("Положення НаУОА про кваліфікаційну (дипломну) роботу › Остаточне подання на кафедру")
    assert KEY in normalize(text)


def test_fixed_split_cuts_the_submission_sentence():
    fixed = [c for c in load_chunks("fixed") if c.doc_id == "thesis-regulation-v2"]
    assert not any(KEY in normalize(c.text) for c in fixed)
    fifth, sixth = fixed[4], fixed[5]                        # межа фрагментів 5 і 6 розрізає строк
    assert fifth.text.endswith("не пізніше ніж за 8 календар")
    assert sixth.text.startswith("них днів до засідання")


def test_eval_set_points_to_existing_chunks(chunk_by_id):
    questions = load_questions()
    assert len(questions) == 20
    for q in questions:
        assert set(q.relevant) <= set(chunk_by_id), q.id
        assert q.expected_status in ("answered", "no_answer", "clarify")
