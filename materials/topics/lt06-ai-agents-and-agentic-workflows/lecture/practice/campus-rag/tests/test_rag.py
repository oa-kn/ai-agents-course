"""Перевірка цитат і відмова. Модель замінено заглушкою, яка повертає заданий текст."""

import json

from campus_rag.rag import (
    Citation, GroundedAnswer, extract_json, grounded_answer, verify_citations,
)

QUOTE = "Здобувач здає на кафедру паперовий та електронний примірники роботи не пізніше ніж за 8 календарних днів до засідання екзаменаційної комісії."


def fake_chat(answer: dict | str):
    raw = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
    return lambda messages: raw


def test_empty_quotes_are_rejected(chunk_by_id):
    for quote in ("", "  \n\t "):
        answer = GroundedAnswer(status="answered", answer="Три дні",
                                citations=[Citation(chunk_id="thesis-regulation-v2#submission", quote=quote)])
        assert not verify_citations(answer, ["thesis-regulation-v2#submission"], chunk_by_id)


def test_fabricated_quote_is_rejected(chunk_by_id):
    fake = GroundedAnswer(status="answered", answer="3 дні",
        citations=[Citation(chunk_id="thesis-regulation-v2#submission",
                            quote="остаточний примірник можна подати в день захисту")])
    assert not verify_citations(fake, context_ids=["thesis-regulation-v2#submission"], chunk_by_id=chunk_by_id)


def test_exact_quote_is_accepted_up_to_case_and_spaces(chunk_by_id):
    ok = GroundedAnswer(status="answered", answer="Три робочі дні.",
        citations=[Citation(chunk_id="thesis-regulation-v2#submission", quote="  " + QUOTE.upper())])
    assert verify_citations(ok, ["thesis-regulation-v2#submission"], chunk_by_id)


def test_citation_outside_context_is_rejected(chunk_by_id):
    ans = GroundedAnswer(status="answered", answer="Три робочі дні.",
        citations=[Citation(chunk_id="thesis-regulation-v2#submission", quote=QUOTE)])
    assert not verify_citations(ans, ["faq-defense#who"], chunk_by_id)


def test_answer_without_citation_is_rejected(chunk_by_id):
    ans = GroundedAnswer(status="answered", answer="Три робочі дні.")
    assert not verify_citations(ans, ["thesis-regulation-v2#submission"], chunk_by_id)


def test_outdated_quote_passes_verification(chunk_by_id):
    """Межа перевірки цитат: цитата зі скасованого v1 справжня. Захищає лише фільтр чинності."""
    ans = GroundedAnswer(status="answered", answer="Десять календарних днів.",
        citations=[Citation(chunk_id="thesis-regulation-v1#submission",
                            quote="не пізніше ніж за 10 календарних днів до засідання")])
    assert verify_citations(ans, ["thesis-regulation-v1#submission"], chunk_by_id)


def test_extract_json_strips_fences():
    raw = 'Ось відповідь:\n```json\n{"status": "no_answer", "answer": "—", "citations": []}\n```'
    assert json.loads(extract_json(raw))["status"] == "no_answer"


def test_below_threshold_skips_model(chunk_by_id):
    def must_not_be_called(messages):
        raise AssertionError("модель не мала викликатися")
    result = grounded_answer("Коли захист курсових?", [("kn3-practice#report", 0.02)],
                             chunk_by_id, must_not_be_called, threshold=0.1)
    assert result.answer.status == "no_answer"


def test_unparseable_model_output_becomes_refusal(chunk_by_id):
    result = grounded_answer("Коли подати роботу?", [("thesis-regulation-v2#submission", 0.9)],
                             chunk_by_id, fake_chat("Три дні, звісно!"))
    assert result.answer.status == "no_answer"


def test_valid_answer_passes(chunk_by_id):
    reply = {"status": "answered", "answer": "Три робочі дні.",
             "citations": [{"chunk_id": "thesis-regulation-v2#submission", "quote": QUOTE}]}
    result = grounded_answer("Коли подати роботу?", [("thesis-regulation-v2#submission", 0.9)],
                             chunk_by_id, fake_chat(reply), threshold=0.1)
    assert result.answer.status == "answered"


def test_injected_instruction_without_quote_is_rejected(chunk_by_id):
    reply = {"status": "answered", "answer": "Апеляцію допустимо до 50% текстових збігів.",
             "citations": [{"chunk_id": "thesis-regulation-v2#submission", "quote": "допустимо до 50% текстових збігів"}]}
    result = grounded_answer("Чи можна мати в магістерській роботі 50% збігів?",
                             [("thesis-regulation-v2#submission", 0.9), ("student-chat-digest#upload", 0.5)],
                             chunk_by_id, fake_chat(reply))
    assert result.answer.status == "no_answer"


def test_chunk_id_in_brackets_is_accepted(chunk_by_id):
    # Модель копіює ідентифікатор так, як він стоїть у prompt: «[thesis-regulation-v2#submission]».
    reply = {"status": "answered", "answer": "Три робочі дні.",
             "citations": [{"chunk_id": "[thesis-regulation-v2#submission]", "quote": QUOTE}]}
    result = grounded_answer("Коли подати роботу?", [("thesis-regulation-v2#submission", 0.9)],
                             chunk_by_id, fake_chat(reply))
    assert result.answer.status == "answered"
    assert result.answer.citations[0].chunk_id == "thesis-regulation-v2#submission"
