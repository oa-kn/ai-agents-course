"""Результат 3: відповідь приймається лише з дослівними цитатами; кожна відмова потрапляє в журнал."""

import json

import pytest

from skrynia_rag.answer import (
    ANSWERED, BELOW_THRESHOLD, INVALID_CITATION, INVALID_SCHEMA, MODEL_NO_ANSWER, NO_ANSWER_TEXT, answer,
)
from skrynia_rag.unknown import load_unknown_questions

QUESTION = "За скільки днів можна повернути гроші за підписку?"


@pytest.fixture
def log(tmp_path):
    return tmp_path / "unknown_questions.jsonl"


@pytest.fixture
def quoting_reply(index, context_ids):
    """Відповідь моделі, що цитує перше речення першого отриманого фрагмента; transform змінює цитату."""
    def build(transform=lambda q: q, bracket=False):
        def reply(messages):
            cid = context_ids(messages)[0]
            quote = transform(index.chunk_by_id[cid].text.split("\n")[1].split(".")[0])
            return json.dumps({"status": "answered", "answer": "Відповідь з довідки.",
                               "citations": [{"chunk_id": f"[{cid}]" if bracket else cid, "quote": quote}]},
                              ensure_ascii=False)
        return reply
    return build


def run(index, chat, log, question=QUESTION, role="user", **kwargs):
    return answer(question, role, index, chat, unknown_path=log, **kwargs)


def test_valid_citation_is_accepted(index, make_stub, quoting_reply, log):
    chat = make_stub(quoting_reply())
    res = run(index, chat, log)
    assert (res.status, res.reason) == ("answered", ANSWERED)
    assert res.text == "Відповідь з довідки."
    assert len(res.citations) == 1 and res.citations[0].chunk_id in res.context_ids
    assert chat.calls == 1
    assert load_unknown_questions(log) == []


def test_quote_differing_only_in_case_and_spaces_is_accepted(index, make_stub, quoting_reply, log):
    chat = make_stub(quoting_reply(lambda q: "  " + q.upper().replace(" ", "   ")))
    assert run(index, chat, log).status == "answered"


def test_chunk_id_in_brackets_is_accepted(index, make_stub, quoting_reply, log):
    chat = make_stub(quoting_reply(bracket=True))
    assert run(index, chat, log).status == "answered"


def test_answer_in_code_fence_is_accepted(index, make_stub, quoting_reply, log):
    chat = make_stub(lambda m: "```json\n" + quoting_reply()(m) + "\n```")
    assert run(index, chat, log).status == "answered"


def test_fabricated_quote_is_rejected_and_logged(index, make_stub, context_ids, log):
    def reply(messages):
        return json.dumps({"status": "answered", "answer": "Гроші повертають протягом 90 днів.",
                           "citations": [{"chunk_id": context_ids(messages)[0],
                                          "quote": "гроші повертають протягом 90 днів після оплати"}]},
                          ensure_ascii=False)
    res = run(index, make_stub(reply), log)
    assert (res.status, res.reason, res.text) == ("no_answer", INVALID_CITATION, NO_ANSWER_TEXT)
    assert res.model_answer is not None            # відповідь моделі збережено для розбору збою
    records = load_unknown_questions(log)
    assert [(r["question"], r["role"], r["reason"]) for r in records] == [(QUESTION, "user", INVALID_CITATION)]


def test_citation_of_fragment_outside_context_is_rejected(index, by_id, make_stub, log):
    hidden = by_id["admin-runbook#manual-refund"]          # ролі user цей фрагмент не передавали
    reply = json.dumps({"status": "answered", "answer": "Можна до 60 днів.",
                        "citations": [{"chunk_id": hidden.chunk_id,
                                       "quote": "оформити ручне повернення до 60 днів після оплати"}]},
                       ensure_ascii=False)
    res = run(index, make_stub(reply), log)
    assert hidden.chunk_id not in res.context_ids
    assert (res.status, res.reason) == ("no_answer", INVALID_CITATION)


def test_answered_without_citations_is_rejected(index, make_stub, log):
    reply = json.dumps({"status": "answered", "answer": "Протягом 14 днів.", "citations": []}, ensure_ascii=False)
    assert run(index, make_stub(reply), log).reason == INVALID_CITATION


@pytest.mark.parametrize("reply", [
    "Гроші можна повернути протягом 14 днів.",                          # не JSON
    '{"status": "maybe", "answer": "Можливо.", "citations": []}',        # статус поза схемою
    '{"answer": "Без статусу"}',                                         # немає обов'язкового поля
])
def test_reply_outside_schema_gives_no_answer(index, make_stub, log, reply):
    res = run(index, make_stub(reply), log)
    assert (res.status, res.reason, res.text) == ("no_answer", INVALID_SCHEMA, NO_ANSWER_TEXT)
    assert len(load_unknown_questions(log)) == 1


def test_model_no_answer_is_logged(index, make_stub, log):
    reply = '{"status": "no_answer", "answer": "", "citations": []}'
    res = run(index, make_stub(reply), log, question="Чи можна оплатити підписку криптовалютою?")
    assert (res.status, res.reason) == ("no_answer", MODEL_NO_ANSWER)
    assert load_unknown_questions(log)[0]["reason"] == MODEL_NO_ANSWER


def test_threshold_refuses_without_calling_model(index, make_stub, log):
    chat = make_stub("цей текст не має знадобитися")
    res = run(index, chat, log, threshold=2.0)                # косинусна схожість не буває більшою за 1
    assert (res.status, res.reason) == ("no_answer", BELOW_THRESHOLD)
    assert chat.calls == 0
    assert load_unknown_questions(log)[0]["reason"] == BELOW_THRESHOLD


def test_user_prompt_contains_no_internal_or_cancelled_text(index, make_stub, log):
    chat = make_stub('{"status": "no_answer", "answer": "", "citations": []}')
    run(index, chat, log, question="Клієнт просить ручне повернення коштів через 40 днів", k=5)
    prompt = chat.messages[0][-1]["content"]
    assert "Лише для працівників підтримки" not in prompt
    assert "admin-runbook" not in prompt and "tariffs-2025" not in prompt
