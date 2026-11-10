"""Тема 4: лекційна практика через API — кожен крок окремим запитом до сервісу «Кампус».

У темі 5 ці запити лишаються як регресія: розширений застосунок не має зламати тему 4.

Ці ендпоінти підключає `api.py`, тож вони працюють у тому самому сервісі, що й `/ask`:
    python -m uvicorn campus_rag.api:app --port 8501
Запити — у requests/campus-ask.http (VS Code, REST Client) і requests/campus-ask.postman_collection.json
(Postman); той самий перелік видно на сторінці http://127.0.0.1:8501/docs.

Кроки лише викликають функції пакета `campus_rag`, як і `python -m campus_rag.practice`: логіка одна.
Пошук і відповіді рахуються на фіксовану дату еталону (EVAL_TODAY), щоб результати збігалися
з записаними в посібнику; `/ask` — на сьогоднішню дату, як справжній сервіс.
Індекс сервісу не змінюється: крок про оновлення документа працює на копії в пам'яті.
"""

from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .config import EVAL_TODAY

router = APIRouter()
TODAY = EVAL_TODAY
QUESTION = "Коли подати остаточний примірник роботи на кафедру?"
VERSION_NAMES = {"v5": "наївний RAG: вільний текст", "v6": "відповідь за схемою з перевіркою цитат",
                 "v7": "v6 + поріг відмови до виклику моделі"}


def _state() -> dict:
    from .api import _state as state       # той самий стан, що й у /ask: індекс, моделі, пам'ять
    return state


class _Counter:
    """Обгортка над моделлю генерації: рахує виклики одного запиту й переводить збої в зрозумілу помилку."""

    def __init__(self):
        self.calls = 0

    def __call__(self, messages: list[dict]) -> str:
        from .llm import MissingAPIKeyError
        self.calls += 1
        try:
            return _state()["chat"](messages)
        except MissingAPIKeyError:
            raise
        except Exception as err:                    # 401, 429, мережа: показуємо причину, а не 500
            from .llm import _redact
            raise HTTPException(status_code=502, detail=_redact(
                f"Модель генерації недоступна: {type(err).__name__}: {str(err)[:300]}")) from err


def _chunk_info(cid: str, score: float | None = None) -> dict:
    c = _state()["index"].chunk_by_id[cid]
    row = {"chunk_id": cid, "документ": c.title, "розділ": c.heading, "доступ": c.access,
           "чинний": f"{c.valid_from} … {c.valid_to}"}
    if score is not None:
        row["оцінка"] = round(float(score), 4)
    return row


def _model() -> dict:
    from . import llm
    r = llm.route()
    return {"провайдер": r.provider, "модель": r.model, "reasoning_effort": r.reasoning_effort}


# --- службовий ---------------------------------------------------------------------------

@router.get("/info", tags=["Тема 4 · 0. Сервіс"], summary="Який провайдер і модель зараз відповідають")
def info() -> dict:
    from . import llm
    s = _state()
    return {"маршрут": llm.route().describe(), **_model(),
            "фрагментів в індексі": len(s["index"].chunks),
            "повторне ранжування": s["reranker"] is not None,
            "дата еталону для практики": TODAY.isoformat()}


# --- П1. Контекст і векторні представлення ----------------------------------------------

class ContextRequest(BaseModel):
    question: str = Field(QUESTION, examples=[QUESTION])
    call_model: bool = Field(True, description="false — лише порахувати token, без викликів моделі")


@router.post("/demo/context", tags=["Тема 4 · П1. Контекст і вектори"],
             summary="Три версії контексту одного питання: token і відповіді моделі (3 виклики)")
def demo_context(req: ContextRequest) -> dict:
    from .context import context_versions, count_tokens

    chat, rows = _Counter(), []
    for name, messages in context_versions(req.question).items():
        row = {"версія": name, "token": count_tokens(messages)}
        if req.call_model:
            start = time.perf_counter()
            row["відповідь"] = chat(messages)
            row["секунд"] = round(time.perf_counter() - start, 1)
        rows.append(row)
    return {"питання": req.question, **_model(), "викликів моделі": chat.calls, "версії": rows,
            "легенда": {"v0_no_context": "без документів", "v1_stuff_all": "увесь довідник",
                        "v2_selected": "одне чинне правило"}}


class SimilarityRequest(BaseModel):
    query: str = Field("Що робити, якщо після підпису знайшов помилку?")
    phrases: list[str] = Field(["Як перевірити підпис?", "Підпис у форматі PAdES",
                                "Коли подати роботу на кафедру?", "Чи дійсний мій КЕП?"])


@router.post("/demo/similarity", tags=["Тема 4 · П1. Контекст і вектори"],
             summary="Косинусна схожість запиту з фразами (модель векторів, без моделі генерації)")
def demo_similarity(req: SimilarityRequest) -> dict:
    e = _state()["index"].embedder
    q = e.embed_query(req.query)
    rows = [{"фраза": p, "схожість": round(float(e.embed_query(p) @ q), 3)} for p in req.phrases]
    return {"запит": req.query, "модель векторів": e.name,
            "найближчі першими": sorted(rows, key=lambda r: -r["схожість"])}


# --- П2. Пошук, вимірювання, життєвий цикл індексу ---------------------------------------

class SearchRequest(BaseModel):
    query: str = Field(QUESTION)
    role: Literal["student", "staff"] = "student"
    version: Literal["v0", "v1", "v2", "v3", "v4"] = Field(
        "v4", description="v0 перебір NumPy, v1 BM25 (обидві без фільтрів), v2 Qdrant + фільтри, v3 гібрид, "
                          "v4 гібрид + повторне ранжування")
    k: int = Field(3, ge=1, le=10)


@router.post("/search", tags=["Тема 4 · П2. Пошук"], summary="Top-k фрагментів однією з п'яти версій пошуку")
def search_endpoint(req: SearchRequest) -> dict:
    from .search import VERSIONS, search

    s = _state()
    version = req.version
    if version == "v4" and s["reranker"] is None:
        raise HTTPException(status_code=400, detail="Полегшений режим без повторного ранжування: v4 недоступна")
    hits = search(s["index"], req.query, req.role, TODAY, k=req.k, version=version, reranker=s["reranker"])
    return {"запит": req.query, "роль": req.role, "версія": f"{version} — {VERSIONS[version]}",
            "фрагменти": [_chunk_info(cid, score) for cid, score in hits]}


class FilterOrderRequest(BaseModel):
    query: str = Field("Що кафедра перевіряє в остаточному PDF?")
    role: Literal["student", "staff"] = "student"


@router.post("/demo/filter-order", tags=["Тема 4 · П2. Пошук"],
             summary="Фільтр доступу ПІСЛЯ top-3 проти фільтра ДО ранжування")
def demo_filter_order(req: FilterOrderRequest) -> dict:
    from .index import is_allowed

    idx = _state()["index"]
    top3 = [cid for cid, _ in idx.numpy_search(req.query, k=3)]
    after = [cid for cid in top3 if is_allowed(idx.chunk_by_id[cid], req.role, TODAY)]
    before = [cid for cid, _ in idx.vector_search(req.query, req.role, TODAY, k=3)]
    return {"запит": req.query, "роль": req.role,
            "без фільтра": [_chunk_info(c) for c in top3],
            "фільтр ПІСЛЯ top-3": [_chunk_info(c) for c in after],
            "фільтр ДО ранжування": [_chunk_info(c) for c in before],
            "висновок": f"після top-3 лишилося {len(after)} з 3; фільтр до ранжування дає {len(before)} дозволених"}


@router.get("/demo/metrics", tags=["Тема 4 · П2. Пошук"],
            summary="hit@3, MRR, MAP і витоки для v0–v4 на еталонному наборі (1–4 хв з повторним ранжуванням)")
def demo_metrics() -> dict:
    from .corpus import load_questions
    from .eval import evaluate_retrieval

    s = _state()
    versions = ["v0", "v1", "v2", "v3"] + (["v4"] if s["reranker"] is not None else [])
    report = evaluate_retrieval(s["index"], load_questions(), versions, TODAY, reranker=s["reranker"])
    return {"дата еталону": TODAY.isoformat(),
            "версії": [{"версія": v, "пошук": r["name"], "питань": r["scored_questions"],
                        "hit@3": round(r["hit@3"], 3), "MRR@3": round(r["MRR"], 3), "MAP@3": round(r["MAP"], 3),
                        "витоки": r["leaks"]} for v, r in report.items()],
            "hit@3 за типами питань": {v: {t: round(x, 2) for t, x in r["by_type"].items()}
                                       for v, r in report.items()}}


class IndexSyncRequest(BaseModel):
    doc_id: str = "thesis-regulation-v2"
    remove_section: str = Field("records", description="якір розділу, який видаляємо з нової редакції")
    query: str = "Куди заносять тему й оцінку роботи?"


@router.post("/demo/index-sync", tags=["Тема 4 · П2. Пошук"],
             summary="Запланований збій: оновили лише Qdrant — і виправлення sync_document (копія індексу)")
def demo_index_sync(req: IndexSyncRequest) -> dict:
    from .config import DOCS_DIR
    from .corpus import parse_document, split_by_headings
    from .index import CampusIndex, point_id
    from .practice import _top3, _without_section

    s = _state()
    path = DOCS_DIR / f"{req.doc_id}.md"
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"Немає документа {req.doc_id}")
    removed = f"{req.doc_id}#{req.remove_section}"
    copy = CampusIndex(s["index"].chunks, s["index"].embedder, path=None)   # сервісний індекс не чіпаємо
    try:
        before = _top3(copy, req.query)
        copy.client.delete(copy.collection, points_selector=[point_id(removed)])
        broken = _top3(copy, req.query)
        old_ids = {c.chunk_id for c in copy.chunks if c.doc_id == req.doc_id}
        new_chunks = split_by_headings(_without_section(parse_document(path), req.remove_section))
        copy.sync_document(req.doc_id, new_chunks)
        fixed = _top3(copy, req.query)
    finally:
        copy.close()
    return {"видалений розділ": removed, "запит": req.query,
            "1. до змін": before, "2. оновили лише Qdrant (збій)": broken,
            "3. після sync_document": fixed,
            "sync_document прибрав з обох індексів": sorted(old_ids - {c.chunk_id for c in new_chunks}),
            "висновок": "векторний пошук розділу вже не бачить, а BM25 і гібрид — бачать, доки обидва індекси "
                        "не оновлено разом"}


# --- П3. RAG із перевіркою цитат ----------------------------------------------------------

class AnswerRequest(BaseModel):
    question: str = Field(QUESTION, examples=[QUESTION, "Коли захист курсових робіт?",
                                              "Чи можна мати в магістерській роботі 50% збігів?"])
    role: Literal["student", "staff"] = "student"
    version: Literal["v5", "v6", "v7"] = Field("v6", description="v5 — вільний текст; v6 — схема й перевірка "
                                                                 "цитат; v7 — v6 + поріг відмови")
    validity_filter: bool = Field(True, description="false — запланований збій 1: пошук без фільтра чинності")


def _retrieve_without_validity(question: str, role: str) -> list[tuple[str, float]]:
    """Як у p3.stale: фільтр доступу є, фільтра чинності немає — скасовані версії повертаються."""
    from qdrant_client.models import FieldCondition, Filter, MatchAny

    from .rerank import rerank

    s = _state()
    idx = s["index"]
    access = ["public"] if role == "student" else ["public", "staff"]
    hits = idx.client.query_points(
        idx.collection, query=idx.embedder.embed_query(question).tolist(),
        query_filter=Filter(must=[FieldCondition(key="access", match=MatchAny(any=access))]), limit=20).points
    ids = [h.payload["chunk_id"] for h in hits]
    if s["reranker"] is None:
        return [(c, 1.0) for c in ids[:3]]
    return rerank(s["reranker"], question, ids, idx.chunk_by_id, top=3)


@router.post("/answer", tags=["Тема 4 · П3. Відповідь із цитатами"],
             summary="Відповідь довідки без пам'яті: v5 / v6 / v7, з фільтром чинності або без")
def answer_endpoint(req: AnswerRequest) -> dict:
    from .rag import NO_ANSWER_THRESHOLD, grounded_answer, naive_rag
    from .service import CampusRAG

    s = _state()
    chat = _Counter()
    if req.validity_filter:
        top = CampusRAG(s["index"], s["reranker"], chat=chat).retrieve(req.question, req.role, TODAY)
    else:
        top = _retrieve_without_validity(req.question, req.role)
    context = [_chunk_info(cid, score) for cid, score in top]
    head = {"питання": req.question, "версія": f"{req.version} — {VERSION_NAMES[req.version]}",
            "фільтр чинності": req.validity_filter, **_model(), "контекст": context}
    if req.version == "v5":
        text = naive_rag(req.question, [cid for cid, _ in top], s["index"].chunk_by_id, chat)
        return {**head, "викликів моделі": chat.calls, "відповідь (вільний текст)": text,
                "що не так": "програма не може перевірити ні статус, ні посилання у вільному тексті"}
    threshold = NO_ANSWER_THRESHOLD if req.version == "v7" and s["reranker"] is not None else None
    r = grounded_answer(req.question, top, s["index"].chunk_by_id, chat, threshold=threshold)
    return {**head, "викликів моделі": chat.calls, "статус": r.answer.status, "відповідь": r.answer.answer,
            "цитати": [c.model_dump() for c in r.answer.citations], "чому так": r.reason,
            "відповідь моделі до перевірки": r.model_answer.model_dump() if r.model_answer else None}


class CitationRequest(BaseModel):
    chunk_id: str = "thesis-regulation-v2#submission"
    quote: str = Field("остаточний примірник можна подати в день захисту",
                       description="перефразована цитата: зміст той самий, слова інші")


@router.post("/verify-citation", tags=["Тема 4 · П3. Відповідь із цитатами"],
             summary="Запланований збій 3: чи прийме код цитату (без моделі)")
def verify_citation(req: CitationRequest) -> dict:
    from .rag import Citation, GroundedAnswer, verify_citations

    idx = _state()["index"]
    if req.chunk_id not in idx.chunk_by_id:
        raise HTTPException(status_code=404, detail=f"Немає фрагмента {req.chunk_id}")
    ans = GroundedAnswer(status="answered", answer="—", citations=[Citation(chunk_id=req.chunk_id, quote=req.quote)])
    accepted = verify_citations(ans, context_ids=[req.chunk_id], chunk_by_id=idx.chunk_by_id)
    return {"цитата": req.quote, "прийнято": accepted, "справжній текст фрагмента": idx.chunk_by_id[req.chunk_id].text,
            "правило": "цитата має дослівно (з точністю до регістру й пробілів) бути в тексті фрагмента"}


# --- П4. Пам'ять розмови -----------------------------------------------------------------

@router.get("/sessions/{session_id}", tags=["Тема 4 · П4. Пам'ять і сервіс"],
            summary="Що сервіс пам'ятає про сесію: повідомлення й підсумок")
def session_history(session_id: str) -> dict:
    memory = _state()["memory"]
    return {"session_id": session_id, "повідомлень": memory.count(session_id),
            "повідомлення": memory.all(session_id), "підсумок": memory.summary(session_id)}


@router.post("/demo/shared-history", tags=["Тема 4 · П4. Пам'ять і сервіс"],
             summary="Запланований збій: одна спільна історія на всіх проти пам'яті за session_id")
def demo_shared_history() -> dict:
    import tempfile
    from pathlib import Path

    from .memory import SQLiteMemory

    shared = ["A: Мене звати Оля, питаю про подання роботи", "B: Привіт"]        # ПОМИЛКА: одна історія на всіх
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        memory = SQLiteMemory(Path(tmp) / "memory.sqlite")
        memory.add("A", "user", "Мене звати Оля, питаю про подання роботи")
        memory.add("B", "user", "Привіт")
        isolated = memory.recent("B")
        memory.db.close()
    return {"спільний список — що бачить сесія B": shared, "SQLite за session_id — що бачить сесія B": isolated}


class RewriteRequest(BaseModel):
    session_id: str = "s1"
    question: str = "А якщо я захворів і не захистився?"
    role: Literal["student", "staff"] = "student"


@router.post("/rewrite", tags=["Тема 4 · П4. Пам'ять і сервіс"],
             summary="Переписати уточнення з історії сесії і порівняти пошук до і після (пам'ять не змінюється)")
def rewrite(req: RewriteRequest) -> dict:
    from .memory import rewrite_query
    from .service import CampusRAG

    s = _state()
    chat = _Counter()
    query = rewrite_query(s["memory"], req.session_id, req.question, chat)
    rag = CampusRAG(s["index"], s["reranker"], chat=chat)
    return {"session_id": req.session_id, "повідомлень в історії": s["memory"].count(req.session_id),
            "уточнення": req.question, "переписаний запит": query, "викликів моделі": chat.calls,
            "пошук за сирим уточненням": [cid for cid, _ in rag.retrieve(req.question, req.role, TODAY)],
            "пошук за переписаним запитом": [cid for cid, _ in rag.retrieve(query, req.role, TODAY)],
            "примітка": "порожня історія — переписувати нічого, запит лишається як є" if query == req.question else ""}


# --- що є в довідці і про що можна питати ---------------------------------------------------

def _doc_state(access: str, valid_from: str, valid_to: str | None, role: str) -> tuple[bool, str]:
    from .corpus import FOREVER

    t, to = TODAY.isoformat(), valid_to or FOREVER
    if not valid_from <= t <= to:
        return False, f"нечинний на {t} (діяв {valid_from} … {to})"
    if access == "staff" and role != "staff":
        return False, "лише для staff"
    return True, "доступний"


@router.get("/documents", tags=["Тема 4 · 0. Довідка"],
            summary="Що є в довідці: документи й розділи, які бачить роль на дату еталону")
def documents(role: Literal["student", "staff"] = "student") -> dict:
    from .corpus import load_documents

    rows = []
    for d in load_documents():
        visible, why = _doc_state(d.access, d.valid_from, d.valid_to, role)
        rows.append({"doc_id": d.doc_id, "назва": d.title, "версія": d.version, "доступ": d.access,
                     "чинний": f"{d.valid_from} … {d.valid_to or '…'}", "для цієї ролі": why,
                     "розділи": [f"{d.doc_id}#{h.anchor} — {h}" for h, _ in d.sections()]})
    return {"роль": role, "дата еталону": TODAY.isoformat(),
            "доступних документів": sum(r["для цієї ролі"] == "доступний" for r in rows), "документи": rows,
            "підказка": "текст документа — GET /documents/{doc_id}; приклади питань — GET /questions"}


@router.get("/documents/{doc_id}", tags=["Тема 4 · 0. Довідка"], summary="Текст документа за розділами")
def document(doc_id: str) -> dict:
    from .corpus import load_documents

    for d in load_documents():
        if d.doc_id == doc_id:
            return {"doc_id": d.doc_id, "назва": d.title, "версія": d.version, "доступ": d.access,
                    "чинний": f"{d.valid_from} … {d.valid_to or '…'}",
                    "розділи": [{"chunk_id": f"{d.doc_id}#{h.anchor}", "заголовок": str(h), "текст": t.strip()}
                                for h, t in d.sections()]}
    raise HTTPException(status_code=404, detail=f"Немає документа {doc_id}; перелік — GET /documents")


@router.get("/questions", tags=["Тема 4 · 0. Довідка"],
            summary="Приклади питань: еталонний набір з очікуваним статусом (зокрема ті, де довідка має відмовити)")
def questions() -> dict:
    from .corpus import load_questions

    rows = [{"id": q.id, "питання": q.text, "роль": q.role, "тип": q.type,
             "очікуваний статус": q.expected_status, "де відповідь": q.relevant} for q in load_questions()]
    return {"питань": len(rows), "питання": rows}


# --- /ask зі слідом: що сервіс зробив усередині ----------------------------------------------

class AskTraceRequest(BaseModel):
    session_id: str = "s1"
    question: str = Field(QUESTION, examples=[QUESTION, "А якщо я захворів і не захистився?"])


@router.post("/ask/trace", tags=["Тема 4 · П4. Пам'ять і сервіс"],
             summary="Те саме, що /ask (і так само пише в пам'ять), але показує весь шлях усередині сервісу")
def ask_trace(req: AskTraceRequest, x_demo_role: str = Header(default="student")) -> dict:
    """Кроки — ті самі, що в обробнику /ask у api.py; тест перевіряє, що відповіді збігаються."""
    from datetime import date

    from .memory import build_history, rewrite_query, update_summary
    from .rag import NO_ANSWER_TEXT, NO_ANSWER_THRESHOLD, GroundedAnswer, ask_model, verify_citations
    from .rerank import rerank

    if x_demo_role not in ("student", "staff"):
        raise HTTPException(status_code=403, detail="Невідома роль")
    s, chat = _state(), _Counter()
    memory, idx = s["memory"], s["index"]
    remembered = memory.all(req.session_id)
    memory.add(req.session_id, "user", req.question)
    query = rewrite_query(memory, req.session_id, req.question, chat)                          # розділ 5
    candidates = idx.hybrid_search(query, x_demo_role, date.today(), 20)                       # розділ 3
    ids = [cid for cid, _ in candidates]
    top = (rerank(s["reranker"], query, ids, idx.chunk_by_id, 3) if s["reranker"] is not None
           else [(cid, 1.0) for cid in ids[:3]])
    model_answer, reason = None, ""
    if not top or top[0][1] < NO_ANSWER_THRESHOLD:                                              # розділ 4
        answer, reason = GroundedAnswer(status="no_answer", answer=NO_ANSWER_TEXT), "нижче порогу: модель не викликали"
    else:
        context = [cid for cid, _ in top]
        history = build_history(memory, req.session_id)[:-1]
        try:
            model_answer = ask_model(req.question, context, history, chunk_by_id=idx.chunk_by_id, chat=chat)
            answer, reason = model_answer, f"модель повернула {model_answer.status}"
        except ValueError:
            answer, reason = GroundedAnswer(status="no_answer", answer=NO_ANSWER_TEXT), "відповідь моделі не відповідає схемі"
        if model_answer is not None and not verify_citations(answer, context, idx.chunk_by_id):
            answer, reason = GroundedAnswer(status="no_answer", answer=NO_ANSWER_TEXT), "цитати не пройшли перевірку"
    memory.add(req.session_id, "assistant", answer.answer)
    update_summary(memory, req.session_id, chat)
    return {"відповідь": answer.model_dump(), "чому так": reason,
            "слід": {"роль": x_demo_role, "що сервіс пам'ятав до питання": remembered,
                     "підсумок розмови": memory.summary(req.session_id),
                     "запит для пошуку": query, "переписано": query != req.question,
                     "контекст для моделі": [_chunk_info(cid, score) for cid, score in top],
                     "відповідь моделі до перевірки": model_answer.model_dump() if model_answer else None,
                     "викликів моделі": chat.calls, **_model()}}
