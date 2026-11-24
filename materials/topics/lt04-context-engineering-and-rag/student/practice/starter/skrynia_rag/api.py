"""Сервіс «Скрині» з API: ваші функції пошуку й відповіді як запити, зі сторінкою Swagger.

Готова частина, її не змінюють. Вона лише викликає те, що ви реалізуєте в результатах 1–3:
split_document, SkryniaIndex, search, verify_citations, answer. Запуск (README.md, розділ «Сервіс і API»):
    python -m uvicorn skrynia_rag.api:app --port 8402
Swagger: http://127.0.0.1:8402/docs. Запити для VS Code — requests/skrynia.http.

Так само влаштовано лекційний застосунок «Кампус»: ті самі адреси /info, /search, /answer, /verify-citation.
Поки результат не реалізовано, відповідний запит повертає 501 із назвою функції, яку треба дописати.
Пошук і відповіді рахуються на дату перевірки EVAL_TODAY, як у check.py.
"""

from __future__ import annotations

import os
import re
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .config import EVAL_TODAY

_state: dict = {}


class UTF8JSONResponse(JSONResponse):
    """JSON з явним charset: без нього Windows PowerShell 5.1 показує кирилицю спотвореною."""
    media_type = "application/json; charset=utf-8"


app = FastAPI(title="Бот підтримки «Скриня»", default_response_class=UTF8JSONResponse,
              description="Пошук і відповіді з перевіреними цитатами — ваші функції з результатів 1–3.")


def _todo(err: NotImplementedError) -> HTTPException:
    return HTTPException(status_code=501, detail=f"Ще не реалізовано: {err}")


def init(index=None, chat=None, unknown_path=None) -> None:
    """Тести передають сюди індекс на заглушці векторів, заглушку моделі й тимчасовий журнал."""
    _state.clear()
    for key, value in {"index": index, "chat": chat, "unknown_path": unknown_path}.items():
        if value is not None:
            _state[key] = value


def get_index():
    """Індекс будується під час першого запиту: так сервіс стартує, навіть якщо результат 1 ще не готовий."""
    if "index" not in _state:
        from .corpus import load_chunks
        from .embeddings import get_embedder
        from .index import SkryniaIndex

        try:
            _state["index"] = SkryniaIndex(load_chunks(), get_embedder(os.getenv("SKRYNIA_EMBEDDER", "e5")))
        except NotImplementedError as err:
            raise _todo(err) from err
    return _state["index"]


def get_chat():
    if "chat" not in _state:
        from .llm import make_chat

        try:
            _state["chat"] = make_chat()
        except (RuntimeError, ValueError) as err:            # немає ключа або невідомий провайдер
            raise HTTPException(status_code=503, detail=str(err)) from err
    return _state["chat"]


def _redact(text: str) -> str:
    return re.sub(r"(sk|key)-[A-Za-z0-9_\-*.]{6,}", r"\1-…", text)


def _fragment(cid: str, score: float | None = None) -> dict:
    c = get_index().chunk_by_id[cid]
    row = {"chunk_id": cid, "документ": c.title, "розділ": c.heading, "доступ": c.audience,
           "чинний": f"{c.valid_from} … {c.valid_to}", "джерело": c.source}
    if score is not None:
        row["оцінка"] = round(float(score), 4)
    return row


@app.get("/info", tags=["0. Сервіс"], summary="Провайдер і модель генерації, кількість фрагментів")
def info() -> dict:
    from .config import load_env

    load_env()
    provider = (os.getenv("LLM_PROVIDER") or "openrouter").strip().lower()
    model_var = "OPENAI_MODEL" if provider == "openai" else "OPENROUTER_MODEL"
    body = {"провайдер": provider, "модель": os.getenv(model_var) or "(типова з skrynia_rag/llm.py)",
            "дата перевірки": EVAL_TODAY.isoformat()}
    try:
        body["фрагментів в індексі"] = len(get_index().chunks)
    except HTTPException as err:
        body["індекс"] = err.detail
    return body


class SearchRequest(BaseModel):
    query: str = Field("Скільки коштує тариф Pro?", examples=["Що означає помилка SK-413?"])
    role: Literal["user", "admin"] = "user"
    k: int = Field(3, ge=1, le=10)
    mode: str = Field("vector", description="vector — базовий рівень; hybrid — поглиблений рівень, завдання 1")


@app.post("/search", tags=["Результат 2. Пошук"], summary="Top-k дозволених і чинних фрагментів (ваша search)")
def search_endpoint(req: SearchRequest) -> dict:
    from .search import search

    index = get_index()
    try:
        hits = search(index, req.query, req.role, EVAL_TODAY, k=req.k, mode=req.mode)
    except NotImplementedError as err:
        raise _todo(err) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    return {"запит": req.query, "роль": req.role, "режим": req.mode,
            "фрагменти": [_fragment(cid, score) for cid, score in hits]}


class AnswerRequest(BaseModel):
    question: str = Field("Скільки коштує тариф Pro?", examples=["Що означає помилка SK-413?",
                                                                "Чи можна оплатити підписку криптовалютою?"])
    role: Literal["user", "admin"] = "user"
    mode: str = "vector"


@app.post("/answer", tags=["Результат 3. Відповідь"],
          summary="Відповідь із перевіреними цитатами або відмова з причиною (ваша answer)")
def answer_endpoint(req: AnswerRequest) -> dict:
    from .answer import answer

    index, chat = get_index(), get_chat()
    calls = {"n": 0}

    def counted(messages: list[dict]) -> str:
        calls["n"] += 1
        try:
            return chat(messages)
        except Exception as err:                          # 401, 429, мережа: причина замість 500
            raise HTTPException(status_code=502, detail=_redact(
                f"Модель генерації недоступна: {type(err).__name__}: {str(err)[:300]}")) from err

    try:
        extra = {"unknown_path": _state["unknown_path"]} if "unknown_path" in _state else {}
        r = answer(req.question, req.role, index, counted, today=EVAL_TODAY, mode=req.mode, **extra)
    except NotImplementedError as err:
        raise _todo(err) from err
    return {"питання": req.question, "роль": req.role, "статус": r.status, "відповідь": r.text,
            "цитати": [c.model_dump() for c in r.citations], "причина": r.reason,
            "контекст": [_fragment(cid) for cid in r.context_ids],
            "найкраща оцінка": None if r.top_score is None else round(float(r.top_score), 4),
            "викликів моделі": calls["n"],
            "відповідь моделі до перевірки": r.model_answer.model_dump() if r.model_answer else None}


class CitationRequest(BaseModel):
    chunk_id: str = "tariffs-2026#plans"
    quote: str = Field("Pro коштує дешевше", description="цитата, яку нібито повернула модель")


@app.post("/verify-citation", tags=["Результат 3. Відповідь"],
          summary="Чи прийме ваша verify_citations цю цитату (без моделі)")
def verify_citation(req: CitationRequest) -> dict:
    from .answer import Citation, GroundedAnswer, verify_citations

    index = get_index()
    if req.chunk_id not in index.chunk_by_id:
        raise HTTPException(status_code=404, detail=f"Немає фрагмента {req.chunk_id}")
    chunk = index.chunk_by_id[req.chunk_id]
    ans = GroundedAnswer(status="answered", answer="—", citations=[Citation(chunk_id=req.chunk_id, quote=req.quote)])
    try:
        accepted = verify_citations(ans, {req.chunk_id: chunk})
    except NotImplementedError as err:
        raise _todo(err) from err
    return {"цитата": req.quote, "прийнято": accepted, "текст фрагмента": chunk.text}


@app.get("/unknown-questions", tags=["Результат 3. Відповідь"],
         summary="Журнал питань без відповіді: що додати в довідку")
def unknown_questions() -> dict:
    from .unknown import load_unknown_questions

    rows = load_unknown_questions(_state["unknown_path"]) if "unknown_path" in _state else load_unknown_questions()
    return {"записів": len(rows), "останні": rows[-10:]}


# --- що є в довідці і про що можна питати (готово; не залежить від ваших функцій) -----------

def _doc_state(audience: str, valid_from: str, valid_to: str | None, role: str) -> str:
    t, to = EVAL_TODAY.isoformat(), valid_to or "9999-12-31"
    if not valid_from <= t <= to:
        return f"нечинний на {t} (діяв {valid_from} … {to})"
    if audience == "admin" and role != "admin":
        return "лише для admin"
    return "доступний"


@app.get("/documents", tags=["0. Довідка"],
         summary="Що є в довідці: документи й розділи і чи має їх бачити роль на дату перевірки")
def documents(role: Literal["user", "admin"] = "user") -> dict:
    from .corpus import load_documents

    rows = [{"doc_id": d.doc_id, "назва": d.title, "доступ": d.audience, "джерело": d.source,
             "чинний": f"{d.valid_from} … {d.valid_to or '…'}",
             "для цієї ролі": _doc_state(d.audience, d.valid_from, d.valid_to, role),
             "розділи": [f"{d.doc_id}#{anchor} — {heading}" for heading, anchor, _ in d.sections()]}
            for d in load_documents()]
    return {"роль": role, "дата перевірки": EVAL_TODAY.isoformat(),
            "доступних документів": sum(r["для цієї ролі"] == "доступний" for r in rows), "документи": rows,
            "підказка": "так має працювати ваш пошук: роль бачить лише «доступний»; приклади питань — GET /questions"}


@app.get("/documents/{doc_id}", tags=["0. Довідка"], summary="Текст документа за розділами")
def document(doc_id: str) -> dict:
    from .corpus import load_documents

    for d in load_documents():
        if d.doc_id == doc_id:
            return {"doc_id": d.doc_id, "назва": d.title, "доступ": d.audience, "джерело": d.source,
                    "чинний": f"{d.valid_from} … {d.valid_to or '…'}",
                    "розділи": [{"chunk_id": f"{d.doc_id}#{anchor}", "заголовок": heading, "текст": text}
                                for heading, anchor, text in d.sections()]}
    raise HTTPException(status_code=404, detail=f"Немає документа {doc_id}; перелік — GET /documents")


@app.get("/questions", tags=["0. Довідка"], summary="Еталонні питання з очікуваним статусом")
def questions() -> dict:
    from .corpus import load_questions

    rows = [{"id": q.id, "питання": q.question, "роль": q.role, "тип": q.type,
             "очікуваний статус": q.expected_status, "де відповідь": q.relevant} for q in load_questions()]
    return {"питань": len(rows), "питання": rows}
