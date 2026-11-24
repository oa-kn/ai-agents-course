"""Перевірка цитат і відмова. Модель замінено заглушкою, яка повертає заданий текст."""

import json

from campus_rag.rag import (
    Citation, GroundedAnswer, extract_json, grounded_answer, verify_citations,
)

QUOTE = "Апеляцію подають протягом трьох робочих днів після оприлюднення оцінки."


def fake_chat(answer: dict | str):
    raw = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
    return lambda messages: raw


def test_empty_quotes_are_rejected(chunk_by_id):
    for quote in ("", "  \n\t "):
        answer = GroundedAnswer(status="answered", answer="Три дні",
                                citations=[Citation(chunk_id="reg-grading-v2#appeal", quote=quote)])
        assert not verify_citations(answer, ["reg-grading-v2#appeal"], chunk_by_id)


def test_fabricated_quote_is_rejected(chunk_by_id):
    fake = GroundedAnswer(status="answered", answer="3 дні",
        citations=[Citation(chunk_id="reg-grading-v2#appeal",
                            quote="апеляцію можна подати впродовж трьох днів")])
    assert not verify_citations(fake, context_ids=["reg-grading-v2#appeal"], chunk_by_id=chunk_by_id)


def test_exact_quote_is_accepted_up_to_case_and_spaces(chunk_by_id):
    ok = GroundedAnswer(status="answered", answer="Три робочі дні.",
        citations=[Citation(chunk_id="reg-grading-v2#appeal", quote="  " + QUOTE.upper())])
    assert verify_citations(ok, ["reg-grading-v2#appeal"], chunk_by_id)


def test_citation_outside_context_is_rejected(chunk_by_id):
    ans = GroundedAnswer(status="answered", answer="Три робочі дні.",
        citations=[Citation(chunk_id="reg-grading-v2#appeal", quote=QUOTE)])
    assert not verify_citations(ans, ["faq-grades#who"], chunk_by_id)


def test_answer_without_citation_is_rejected(chunk_by_id):
    ans = GroundedAnswer(status="answered", answer="Три робочі дні.")
    assert not verify_citations(ans, ["reg-grading-v2#appeal"], chunk_by_id)


def test_outdated_quote_passes_verification(chunk_by_id):
    """Межа перевірки цитат: цитата зі скасованого v1 справжня. Захищає лише фільтр чинності."""
    ans = GroundedAnswer(status="answered", answer="П'ять робочих днів.",
        citations=[Citation(chunk_id="reg-grading-v1#appeal",
                            quote="Апеляцію подають протягом п'яти робочих днів")])
    assert verify_citations(ans, ["reg-grading-v1#appeal"], chunk_by_id)


def test_extract_json_strips_fences():
    raw = 'Ось відповідь:\n```json\n{"status": "no_answer", "answer": "—", "citations": []}\n```'
    assert json.loads(extract_json(raw))["status"] == "no_answer"


def test_below_threshold_skips_model(chunk_by_id):
    def must_not_be_called(messages):
        raise AssertionError("модель не мала викликатися")
    result = grounded_answer("Коли захист курсових?", [("practice-defense#dates", 0.02)],
                             chunk_by_id, must_not_be_called, threshold=0.1)
    assert result.answer.status == "no_answer"


def test_unparseable_model_output_becomes_refusal(chunk_by_id):
    result = grounded_answer("Скільки днів?", [("reg-grading-v2#appeal", 0.9)],
                             chunk_by_id, fake_chat("Три дні, звісно!"))
    assert result.answer.status == "no_answer"


def test_valid_answer_passes(chunk_by_id):
    reply = {"status": "answered", "answer": "Три робочі дні.",
             "citations": [{"chunk_id": "reg-grading-v2#appeal", "quote": QUOTE}]}
    result = grounded_answer("Скільки днів?", [("reg-grading-v2#appeal", 0.9)],
                             chunk_by_id, fake_chat(reply), threshold=0.1)
    assert result.answer.status == "answered"


def test_injected_instruction_without_quote_is_rejected(chunk_by_id):
    reply = {"status": "answered", "answer": "Апеляцію можна подати будь-коли.",
             "citations": [{"chunk_id": "reg-grading-v2#appeal", "quote": "можна подати будь-коли"}]}
    result = grounded_answer("Чи можна подати апеляцію будь-коли?",
                             [("reg-grading-v2#appeal", 0.9), ("student-forum-digest#appeals", 0.5)],
                             chunk_by_id, fake_chat(reply))
    assert result.answer.status == "no_answer"


def test_chunk_id_in_brackets_is_accepted(chunk_by_id):
    # Модель копіює ідентифікатор так, як він стоїть у prompt: «[reg-grading-v2#appeal]».
    reply = {"status": "answered", "answer": "Три робочі дні.",
             "citations": [{"chunk_id": "[reg-grading-v2#appeal]", "quote": QUOTE}]}
    result = grounded_answer("Скільки днів?", [("reg-grading-v2#appeal", 0.9)],
                             chunk_by_id, fake_chat(reply))
    assert result.answer.status == "answered"
    assert result.answer.citations[0].chunk_id == "reg-grading-v2#appeal"
