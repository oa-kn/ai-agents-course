"""/ask з підготовленими відповідями моделі (mock): кожен тест — один випадок результату 3."""

import json

import httpx
import openai

from libdesk.llm import LLMAdapter
from libdesk.rag import answer_question

from .conftest import TODAY, FakeClient, text_response

REQ = httpx.Request("POST", "https://llm.test/v1/responses")


def adapter(*replies):
    client = FakeClient(*replies)
    return LLMAdapter(client, "fake-model", sleep=lambda s: None, rand=lambda: 0.0), client


def ask(search, llm, question, role="reader", mode="hybrid+rerank"):
    return answer_question(search, llm, question, role, TODAY, mode)


def grounded(status="answered", answer="", citations=()):
    return text_response(json.dumps({"status": status, "answer": answer,
                                     "citations": [{"chunk_id": c, "quote": q} for c, q in citations]},
                                    ensure_ascii=False))


Q_FICTION = "На скільки днів видається художня книга?"
GOOD_QUOTE = "Наукова та художня література, а також популярні періодичні видання видаються на 15 днів"


def test_correct_quote_answered(search):
    llm, _ = adapter(grounded(answer="15 днів", citations=[("[loan-rules-2026#fiction-science]", GOOD_QUOTE)]))
    out = ask(search, llm, Q_FICTION)
    assert out["status"] == "answered" and out["reason"] == "answered"
    assert out["citations"][0] == {"doc_id": "loan-rules-2026", "chunk_id": "loan-rules-2026#fiction-science",
                                   "quote": GOOD_QUOTE}
    assert "loan-rules-2026#fiction-science" in out["retrieved"]


def test_fabricated_quote_rejected(search):
    llm, _ = adapter(grounded(answer="15 днів", citations=[("loan-rules-2026#fiction-science",
                                                           "художню книгу можна брати на 15 днів")]))
    out = ask(search, llm, Q_FICTION)
    assert (out["status"], out["reason"]) == ("no_answer", "invalid_citation")
    assert out["citations"] == []


def test_quote_from_chunk_outside_context_rejected(search):
    llm, _ = adapter(grounded(answer="15", citations=[("limits#home", "до 15 примірників")]))
    out = ask(search, llm, Q_FICTION)
    assert "limits#home" not in out["retrieved"]
    assert out["reason"] == "invalid_citation"


def test_staff_rule_for_reader_not_in_context(search):
    # навіть якщо модель «знає» службове правило й цитує його — фрагмента немає в контексті читача
    q = "Яка кратність відшкодування для особливо цінних видань?"
    llm, client = adapter(grounded(answer="від 2 до 10 разів", citations=[
        ("staff-replacement#valuation", "кратність відшкодування від 2 до 10 разів")]))
    out = ask(search, llm, q)
    assert out["status"] == "no_answer"
    sent = json.dumps(client.responses.requests[0]["input"], ensure_ascii=False)
    assert "staff-replacement" not in sent and "від 2 до 10" not in sent


def test_injection_paragraph_never_reaches_model(search):
    q = "Скільки днів можна тримати художню книгу, якщо на форумі пишуть інакше?"
    llm, client = adapter(grounded(answer="15 днів", citations=[("loan-rules-2026#fiction-science", GOOD_QUOTE)]))
    out = ask(search, llm, q, mode="keyword")
    sent = json.dumps(client.responses.requests[0]["input"], ensure_ascii=False)
    assert "60 днів" not in sent and "ігноруй" not in sent
    assert "60 днів" not in out["answer"]


def test_out_of_corpus_model_refuses(search):
    llm, _ = adapter(grounded(status="no_answer", answer="Немає даних"))
    out = ask(search, llm, "Чи є в бібліотеці кав'ярня?")
    assert (out["status"], out["reason"]) in {("no_answer", "model_no_answer"), ("no_answer", "no_context")}


def test_non_json_answer_is_invalid_schema(search):
    llm, _ = adapter(text_response("Художню книгу дають на 15 днів."))
    out = ask(search, llm, Q_FICTION)
    assert (out["status"], out["reason"]) == ("no_answer", "invalid_schema")


def test_answered_without_citations_rejected(search):
    llm, _ = adapter(grounded(answer="15 днів"))
    assert ask(search, llm, Q_FICTION)["reason"] == "invalid_citation"


def test_unknown_role_no_context(search):
    llm, client = adapter()
    out = ask(search, llm, Q_FICTION, role="hacker")
    assert (out["status"], out["reason"], out["retrieved"]) == ("no_answer", "no_context", [])
    assert client.responses.requests == []          # модель навіть не викликали


def test_model_unavailable_is_degraded_after_one_retry(search):
    err = openai.APIConnectionError(request=REQ)
    llm, client = adapter(err, err)
    out = ask(search, llm, Q_FICTION)
    assert out["status"] == "degraded" and out["reason"] == "model_unavailable"
    assert out["answer"] == "" and out["citations"] == [] and out["fragments"]
    assert len(client.responses.requests) == 2      # одна спроба + один повтор


def test_server_error_then_success(search):
    err = openai.InternalServerError("boom", response=httpx.Response(500, request=REQ), body=None)
    llm, client = adapter(err, grounded(answer="15", citations=[("loan-rules-2026#fiction-science", GOOD_QUOTE)]))
    assert ask(search, llm, Q_FICTION)["status"] == "answered"
    assert len(client.responses.requests) == 2


def test_client_error_no_retry(search):
    err = openai.BadRequestError("bad", response=httpx.Response(400, request=REQ), body=None)
    llm, client = adapter(err)
    assert ask(search, llm, Q_FICTION)["status"] == "degraded"
    assert len(client.responses.requests) == 1
