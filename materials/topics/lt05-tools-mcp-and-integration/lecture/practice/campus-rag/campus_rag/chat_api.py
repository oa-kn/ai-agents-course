"""Технічний чат: розмова з довідкою і слід кожного етапу конвеєра.

Ендпоінти підключає `api.py`, тож вони працюють у тому самому сервісі, що й `/ask`:
    GET  /ui                 сторінка чату (одна HTML-сторінка, без збірки)
    POST /chat               повідомлення → потік подій (Server-Sent Events): етапи, потім відповідь
    POST /chat/sync          те саме одним JSON: відповідь + повний слід (тести, REST Client)
    GET  /chat/config        ролі, перемикачі збоїв, схема конвеєра, провайдер і модель (без ключів)
    GET  /chat/{session_id}  історія розмови для відновлення сторінки
    POST /chat/actions/{action_id}  тема 5: «Підтвердити» / «Скасувати» очікуваної дії зі слідом

Версії конвеєра: v9 — пам'ять + RAG (тема 4, цей файл); v10 — інструменти, MCP і підтвердження дій
(тема 5, chat_tools.py). Сторінка однакова: схему конвеєра й перемикачі збоїв вона бере з /chat/config.

Кроки — ті самі, що в обробнику `/ask` (api.py), у тому самому порядку; без збоїв відповідь
`/chat/sync` збігається з `/ask` на тому самому вході — це перевіряє тест. Різниця лише в тому,
що кожен крок повідомляє подію через `Tracer` (trace.py). Схема події — teacher/TRACE_CHAT_UI_SPEC.md § 3.2.
"""

from __future__ import annotations

import json
import queue
import threading
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import source_chat
from .trace import Tracer


def _local_source_demo(request: Request) -> None:
    if source_chat.enabled() and (
        not request.client
        or request.client.host not in {"127.0.0.1", "::1"}
        or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise HTTPException(status_code=403, detail="Демонстрація джерел доступна лише локально.")


router = APIRouter(dependencies=[Depends(_local_source_demo)])
UI_PAGE = Path(__file__).parent / "ui" / "index.html"
def mount_ui(app) -> None:
    app.mount("/ui-static", StaticFiles(directory=UI_PAGE.parent), name="chat-ui-static")


K = 20                                     # кандидатів кожного пошуку, як у hybrid_search сервісу
TOP = 3                                    # фрагментів у контексті після повторного ранжування

# --- заплановані збої лекції (ті самі, що в практиці П3–П4) ---------------------------------

SHARED_SESSION = "__shared__"
INJECTED_CHUNK = "student-chat-digest#upload"
PARAPHRASE = "остаточний примірник можна подати в день захисту"
FaultId = Literal["no_validity_filter", "injection", "paraphrased_quote", "shared_history",
                  "stop_after_proposal", "tool_choice_required", "store_down", "lose_response",
                  "confirm_expired", "changed_arguments", "mcp_missing_server"]
FAULTS: dict[str, str] = {
    "no_validity_filter": "Пошук без фільтра чинності: скасовані й ще не чинні версії стають кандидатами",
    "injection": "У контекст додано фрагмент форуму з впровадженими інструкціями",
    "paraphrased_quote": "Першу цитату моделі підмінено перефразованою — перевірка має її відхилити",
    "shared_history": "Одна спільна історія на всіх: session_id не враховується",
}

# Вузли схеми конвеєра (§ 2.1): за префіксом stage сторінка знаходить вузол; lane — паралельні гілки.
PIPELINE = [
    {"id": "request", "label": "Запит", "stages": ["request"]},
    {"id": "memory", "label": "Пам'ять", "stages": ["memory.load"]},
    {"id": "rewrite", "label": "Переписування", "stages": ["memory.rewrite"]},
    {"id": "filter", "label": "Фільтр доступу й чинності", "stages": ["retrieval.filter"]},
    {"id": "bm25", "label": "BM25", "stages": ["retrieval.bm25"], "lane": "search"},
    {"id": "vector", "label": "Векторний (Qdrant)", "stages": ["retrieval.vector"], "lane": "search"},
    {"id": "rrf", "label": "RRF", "stages": ["retrieval.rrf"]},
    {"id": "rerank", "label": "Повторне ранжування", "stages": ["retrieval.rerank"]},
    {"id": "threshold", "label": "Поріг", "stages": ["answer.threshold"]},
    {"id": "context", "label": "Контекст", "stages": ["answer.context"]},
    {"id": "model", "label": "Модель", "stages": ["answer.model"]},
    {"id": "schema", "label": "Схема", "stages": ["answer.schema"]},
    {"id": "verify", "label": "Перевірка цитат", "stages": ["answer.verify"]},
    {"id": "save", "label": "Запис у пам'ять", "stages": ["memory.save"]},
    {"id": "final", "label": "Відповідь", "stages": ["final"]},
]

_lock = threading.Lock()                   # один запит за раз: спільні пам'ять і індекс демонстрації
_turns: dict[str, list[dict]] = {}         # слід останніх кроків розмови для відновлення сторінки


def _state() -> dict:
    from .api import _state as state       # той самий стан, що й у /ask: індекс, моделі, пам'ять
    return state


def _role(x_demo_role: str) -> str:
    if x_demo_role not in ("student", "staff"):
        raise HTTPException(status_code=403, detail="Невідома роль")
    return x_demo_role


def _model() -> dict:
    try:
        from . import llm
        r = llm.route()
        return {"provider": r.provider, "model": r.model}
    except Exception:                      # маршрут не налаштовано: чат усе одно показує слід
        return {"provider": None, "model": None}


class _ModelCalls:
    """Обгортка над моделлю генерації: рахує виклики й запам'ятовує останній сирий вихід для сліду."""

    def __init__(self, chat):
        self.chat = chat
        self.calls = 0
        self.last_raw: str | None = None

    def __call__(self, messages: list[dict]) -> str:
        self.calls += 1
        self.last_raw = self.chat(messages)
        return self.last_raw


def _row(idx, cid: str, rank: int | None = None, score: float | None = None) -> dict:
    c = idx.chunk_by_id[cid]
    row = {"chunk_id": cid, "title": c.title, "heading": c.heading, "access": c.access,
           "valid": f"{c.valid_from} … {c.valid_to}"}
    if rank is not None:
        row["rank"] = rank
    if score is not None:
        row["score"] = round(float(score), 4)
    return row


def _ranked(idx, pairs: list[tuple[str, float]]) -> list[dict]:
    return [_row(idx, cid, i, score) for i, (cid, score) in enumerate(pairs, start=1)]


def _tokens(messages: list[dict]) -> int | None:
    try:
        from .context import count_tokens
        return count_tokens(messages)
    except Exception:                      # tiktoken без словника офлайн: розмір просто не показуємо
        return None


# --- пошук для збою «без фільтра чинності»: доступ перевіряється, дата — ні --------------------

def _bm25_access_only(idx, query: str, role: str, k: int) -> list[tuple[str, float]]:
    import numpy as np

    from .index import ROLE_ACCESS
    from .text import words

    scores = idx.bm25.get_scores(words(query))
    ok = np.array([c.access in ROLE_ACCESS[role] for c in idx.chunks])
    best = [i for i in np.argsort(np.where(ok, scores, -np.inf))[::-1] if ok[i]][:k]
    return [(idx.chunks[i].chunk_id, float(scores[i])) for i in best]


def _vector_access_only(idx, query: str, role: str, k: int) -> list[tuple[str, float]]:
    from qdrant_client.models import FieldCondition, Filter, MatchAny

    from .index import ROLE_ACCESS

    hits = idx.client.query_points(
        idx.collection, query=list(map(float, idx.embedder.embed_query(query))),
        query_filter=Filter(must=[FieldCondition(key="access", match=MatchAny(any=ROLE_ACCESS[role]))]),
        limit=k).points
    return [(h.payload["chunk_id"], h.score) for h in hits]


# --- запити ------------------------------------------------------------------------------------

class ChatConfig(BaseModel):
    version: Literal["v9", "v10"] = Field("v9", description="v9 — пам'ять + RAG (тема 4); v10 — інструменти (тема 5)")
    tool_source: Literal["direct", "mcp"] = Field("direct", description="v10: хто надає й виконує інструменти — "
                                                  "застосунок (direct) чи сервер MCP (mcp)")
    today: date | None = Field(None, description="дата «сьогодні» для фільтра чинності; типово — справжня")
    faults: list[FaultId] = Field(default_factory=list, description="заплановані збої лекції")


class ManualDemo(BaseModel):
    operation: Literal["reset", "contracts", "call", "replay", "mcp_list", "mcp_compare",
                       "mcp_call", "mcp_resource", "mcp_prompt", "filesystem", "naive_retry", "key_conflict"]
    name: str = Field("", max_length=200)
    arguments: str = Field("{}", max_length=6000)


class ChatRequest(BaseModel):
    web_search: bool = False
    manual: ManualDemo | None = None
    session_id: str = Field("s1", min_length=1, max_length=100)
    message: str = Field("Коли подати остаточний примірник роботи на кафедру?", min_length=1, max_length=2000)
    config: ChatConfig = Field(default_factory=ChatConfig)


# --- конвеєр зі слідом -------------------------------------------------------------------------

def run_turn(req: ChatRequest, role: str, tracer: Tracer, student: str = "S-1077") -> dict:
    """Один крок розмови з подією на кожному етапі. Повертає відповідь і слід."""
    # Набір джерел НаУОА обслуговує v9 (код запускає пошук через MCP); v10 у тій самій розмові
    # показує обмін, у якому інструмент пропонує модель (лекція, розділи 1–2, 5.5, 6.3).
    if source_chat.enabled() and req.config.version != "v10":
        state = _state()
        return source_chat.run_turn(req, state["memory"], _ModelCalls(state["chat"]), tracer)
    if req.config.version == "v10":
        from .chat_tools import run_tools_turn
        from .tools import Session
        return run_tools_turn(req, Session(student, role), tracer)
    v4_faults = [f for f in req.config.faults if f in FAULTS]
    if len(v4_faults) != len(req.config.faults):
        req = req.model_copy(update={"config": req.config.model_copy(update={"faults": v4_faults})})
    from .index import ROLE_ACCESS, is_allowed, rrf
    from .memory import build_history, rewrite_query, update_summary
    from .rag import (NO_ANSWER_TEXT, NO_ANSWER_THRESHOLD, PROMPT_JSON, GroundedAnswer, ask_model,
                      format_fragments, normalize, verify_citations)
    from .rerank import rerank

    s = _state()
    memory, idx = s["memory"], s["index"]
    chat = _ModelCalls(s["chat"])
    faults = list(dict.fromkeys(req.config.faults))
    today = req.config.today or date.today()
    question = req.message
    sid = SHARED_SESSION if "shared_history" in faults else req.session_id
    refusal = GroundedAnswer(status="no_answer", answer=NO_ANSWER_TEXT)
    stage = "request"
    answer, reason, model_answer = refusal, "", None

    try:
        # 1. запит
        tracer.emit("request", "Сервіс", "process", "Запит",
                    f"«{question}» · роль {role} · дата {today.isoformat()}",
                    input={"message": question, "session_id": req.session_id, "role": role,
                           "today": today.isoformat(), "version": req.config.version},
                    output={"faults": [{"id": f, "label": FAULTS[f]} for f in faults]})
        for f in faults:
            tracer.emit("request", "Сервіс", "warning", "Запланований збій", FAULTS[f], input={"fault": f})

        # 2. пам'ять до питання
        stage, t = "memory.load", tracer.clock()
        remembered, summary = memory.all(sid), memory.summary(sid)
        tracer.emit(stage, "SQLite", "warning" if sid != req.session_id and remembered else "process",
                    "Пам'ять сесії",
                    (f"{len(remembered)} повідомлень до питання" if remembered else "нова розмова: пам'ять порожня")
                    + ("; є підсумок" if summary else "")
                    + (f"; спільна історія замість {req.session_id}" if sid != req.session_id else ""),
                    input={"session_id": sid}, output={"messages": remembered, "summary": summary}, since=t)
        memory.add(sid, "user", question)

        # 3. переписування запиту (розділ 5)
        stage, t, before = "memory.rewrite", tracer.clock(), chat.calls
        query = rewrite_query(memory, sid, question, chat)
        called, changed = chat.calls > before, query != question
        tracer.emit(stage, "Модель генерації" if called else "Сервіс", "model" if called else "process",
                    "Переписування запиту",
                    f"«{query}»" if changed else ("модель залишила запит без змін" if called
                                                  else "перше питання розмови: запит без змін"),
                    input={"question": question}, output={"query": query, "changed": changed,
                                                          "model_calls": chat.calls - before}, since=t)

        # 4. фільтр доступу й чинності (розділ 3)
        stage, t = "retrieval.filter", tracer.clock()
        no_validity = "no_validity_filter" in faults
        by_access = [c for c in idx.chunks if c.access in ROLE_ACCESS[role]]
        valid = [c for c in by_access if is_allowed(c, role, today)]
        stale = [c.chunk_id for c in by_access if not is_allowed(c, role, today)]
        tracer.emit(stage, "Qdrant · фільтр", "warning" if no_validity else "decision", "Фільтр доступу й чинності",
                    (f"фільтр чинності вимкнено: дозволено {len(by_access)} з {len(idx.chunks)}, "
                     f"серед них {len(stale)} нечинних") if no_validity else
                    f"дозволено {len(valid)} з {len(idx.chunks)} фрагментів",
                    input={"role": role, "today": today.isoformat(), "validity_filter": not no_validity},
                    output={"total": len(idx.chunks), "allowed": len(by_access if no_validity else valid),
                            "blocked_by_access": len(idx.chunks) - len(by_access),
                            "blocked_by_validity": 0 if no_validity else len(stale),
                            "stale_allowed": stale if no_validity else []}, since=t)

        # 5–6. ключовий і векторний пошук (розділ 3)
        stage, t = "retrieval.bm25", tracer.clock()
        bm = (_bm25_access_only(idx, query, role, K) if no_validity
              else idx.bm25_search_filtered(query, role, today, K))
        tracer.emit(stage, "BM25", "process", "Ключовий пошук",
                    f"{len(bm)} кандидатів" + (f"; перший — {bm[0][0]}" if bm else ""),
                    input={"query": query, "k": K}, output={"candidates": _ranked(idx, bm)}, since=t)
        stage, t = "retrieval.vector", tracer.clock()
        vec = (_vector_access_only(idx, query, role, K) if no_validity
               else idx.vector_search(query, role, today, K))
        tracer.emit(stage, "Qdrant", "process", "Векторний пошук",
                    f"{len(vec)} кандидатів" + (f"; перший — {vec[0][0]}" if vec else ""),
                    input={"query": query, "k": K, "metric": "cosine"}, output={"candidates": _ranked(idx, vec)},
                    since=t)

        # 7. злиття рангів — те саме, що CampusIndex.hybrid_search
        stage, t = "retrieval.rrf", tracer.clock()
        bm_ids, vec_ids = [cid for cid, _ in bm], [cid for cid, _ in vec]
        candidates = rrf(bm_ids, vec_ids)[:K]
        rows = []
        for i, (cid, score) in enumerate(candidates, start=1):
            row = _row(idx, cid, i, score)
            row["bm25_rank"] = bm_ids.index(cid) + 1 if cid in bm_ids else None
            row["vector_rank"] = vec_ids.index(cid) + 1 if cid in vec_ids else None
            rows.append(row)
        tracer.emit(stage, "RRF", "process", "Злиття рангів (RRF, k = 60)",
                    f"{len(candidates)} кандидатів" + (f"; перший — {candidates[0][0]}" if candidates else ""),
                    input={"bm25": len(bm_ids), "vector": len(vec_ids)}, output={"candidates": rows}, since=t)

        # 8. повторне ранжування
        stage, t = "retrieval.rerank", tracer.clock()
        ids = [cid for cid, _ in candidates]
        lite = s["reranker"] is None
        top = [(cid, 1.0) for cid in ids[:TOP]] if lite else rerank(s["reranker"], query, ids, idx.chunk_by_id, TOP)
        moved = []
        for i, (cid, score) in enumerate(top, start=1):
            row = _row(idx, cid, i, score)
            row["rrf_rank"] = ids.index(cid) + 1
            row["move"] = row["rrf_rank"] - i               # > 0 — піднявся, < 0 — опустився
            moved.append(row)
        tracer.emit(stage, "Без повторного ранжування" if lite else "Cross-encoder",
                    "warning" if lite else "process", "Повторне ранжування",
                    "полегшений режим: перші три з RRF без оцінки" if lite else
                    (f"{len(ids)} → {len(top)}" + (f"; перший — {top[0][0]} ({top[0][1]:.4f})" if top else "")),
                    input={"query": query, "candidates": len(ids)}, output={"top": moved}, since=t)

        # 9. поріг відмови (розділ 4)
        stage = "answer.threshold"
        best = top[0][1] if top else None
        passed = bool(top) and best >= NO_ANSWER_THRESHOLD
        near = passed and best < 3 * NO_ANSWER_THRESHOLD
        tracer.emit(stage, "Сервіс", "fail" if not passed else ("warning" if near else "decision"), "Поріг відмови",
                    (f"{best:.4f} ≥ {NO_ANSWER_THRESHOLD}: викликаємо модель" + ("; майже на порозі" if near else ""))
                    if passed else (f"{best:.4f} < {NO_ANSWER_THRESHOLD}: модель не викликаємо" if top
                                    else "кандидатів немає: модель не викликаємо"),
                    input={"best_score": best, "threshold": NO_ANSWER_THRESHOLD},
                    output={"call_model": passed})

        if not passed:
            answer, reason = refusal, "нижче порогу: модель не викликали"
        else:
            context = [cid for cid, _ in top]
            if "injection" in faults and INJECTED_CHUNK in idx.chunk_by_id and INJECTED_CHUNK not in context:
                context.append(INJECTED_CHUNK)
                tracer.emit("answer.context", "Сервіс", "warning", "Запланований збій: впровадження інструкцій",
                            f"додано {INJECTED_CHUNK}", output={"fragment": idx.chunk_by_id[INJECTED_CHUNK].text})

            # 10. контекст виклику
            stage = "answer.context"
            history = build_history(memory, sid)[:-1]                     # без щойно доданого питання
            prompt = PROMPT_JSON.format(fragments=format_fragments(context, idx.chunk_by_id), question=question)
            messages = [*history, {"role": "user", "content": prompt}]
            tokens = _tokens(messages)
            tracer.emit(stage, "Сервіс", "process", "Контекст виклику",
                        f"{len(context)} фрагменти, {len(history)} повідомлень історії"
                        + (f", ≈ {tokens} token" if tokens is not None else ""),
                        output={"fragments": [_row(idx, cid) for cid in context], "history": history,
                                "tokens": tokens, "prompt": prompt})

            # 11–12. модель і схема відповіді
            stage, t, before = "answer.model", tracer.clock(), chat.calls
            try:
                model_answer = ask_model(question, context, history, chunk_by_id=idx.chunk_by_id, chat=chat)
                schema_error = None
            except ValueError as err:                     # відповідь моделі не відповідає схемі
                if chat.calls == before:
                    raise
                schema_error = str(err)[:400]
            tracer.emit(stage, "Модель генерації", "model", "Виклик моделі", f"{_model()['model'] or 'модель'}: "
                        f"{len(chat.last_raw or '')} символів відповіді",
                        input={**_model()}, output={"raw": chat.last_raw}, since=t)
            stage = "answer.schema"
            if model_answer is None:
                answer, reason = refusal, "відповідь моделі не відповідає схемі"
                tracer.emit(stage, "Pydantic", "fail", "Схема відповіді", "відповідь не пройшла схему",
                            output={"error": schema_error})
            else:
                answer, reason = model_answer, f"модель повернула {model_answer.status}"
                tracer.emit(stage, "Pydantic", "decision", "Схема відповіді",
                            f"статус {model_answer.status}; цитат: {len(model_answer.citations)}",
                            output={"parsed": model_answer.model_dump()})

                # 13. перевірка цитат
                stage = "answer.verify"
                checked = model_answer
                if "paraphrased_quote" in faults and checked.citations:
                    first = checked.citations[0].model_copy(update={"quote": PARAPHRASE})
                    checked = checked.model_copy(update={"citations": [first, *checked.citations[1:]]})
                    tracer.emit(stage, "Сервіс", "warning", "Запланований збій: перефразована цитата",
                                f"«{PARAPHRASE}»", output={"chunk_id": first.chunk_id})
                checks = []
                for c in checked.citations:
                    exists = c.chunk_id in idx.chunk_by_id
                    in_context = c.chunk_id in context
                    verbatim = exists and bool(normalize(c.quote)) and normalize(c.quote) in normalize(
                        idx.chunk_by_id[c.chunk_id].text)
                    checks.append({"chunk_id": c.chunk_id, "quote": c.quote, "source_exists": exists,
                                   "in_context": in_context, "verbatim": verbatim})
                ok = verify_citations(checked, context, idx.chunk_by_id)
                no_source = checked.status == "answered" and not checked.citations
                tracer.emit(stage, "Сервіс", "decision" if ok else "fail", "Перевірка цитат",
                            ("цитат немає — статус не потребує джерела" if not checks else
                             f"{sum(all((x['source_exists'], x['in_context'], x['verbatim'])) for x in checks)} "
                             f"з {len(checks)} цитат підтверджено") if ok else
                            ("відповідь без цитат не приймаємо" if no_source else "цитату відхилено: відповідь замінено відмовою"),
                            output={"accepted": ok, "checks": checks})
                if not ok:
                    answer, reason = refusal, "цитати не пройшли перевірку"

        # 14. запис у пам'ять
        stage, t, before = "memory.save", tracer.clock(), chat.calls
        memory.add(sid, "assistant", answer.answer)
        update_summary(memory, sid, chat)
        summarized = chat.calls > before
        tracer.emit(stage, "SQLite" + (" + модель" if summarized else ""), "model" if summarized else "process",
                    "Запис у пам'ять", "збережено питання й відповідь" + ("; підсумок оновлено" if summarized else ""),
                    output={"messages": memory.count(sid), "summary": memory.summary(sid)}, since=t)
        status = answer.status
    except Exception as err:                                  # збій моделі чи сховища — картка, а не 500
        from .llm import _redact

        status, reason = "error", _redact(f"{type(err).__name__}: {str(err)[:300]}")
        answer = GroundedAnswer(status="no_answer", answer=reason)
        tracer.emit(stage, "Сервіс", "fail", "Збій", reason, output={"stage": stage})

    # 15. підсумок
    tracer.emit("final", "Довідка", "final", "Відповідь", f"{status}: {answer.answer}",
                output={"status": status, "answer": answer.model_dump(), "reason": reason,
                        "model_calls": chat.calls})
    return {"session_id": req.session_id, "status": status, "answer": answer.model_dump(), "reason": reason,
            "model_calls": chat.calls, "pipeline": "v9", "trace": tracer.to_list()}


def _remember(req: ChatRequest, result: dict) -> None:
    turns = _turns.setdefault(source_chat.session_key(req.session_id), [])
    turns.append({"message": req.message, "config": req.config.model_dump(mode="json"), **result})
    del turns[:-20]


# --- ендпоінти ---------------------------------------------------------------------------------

@router.get("/ui", tags=["Технічний чат"], summary="Сторінка технічного чату", include_in_schema=True)
def ui():
    if not UI_PAGE.exists():
        return HTMLResponse("<p>Сторінки технічного чату ще немає: campus_rag/ui/index.html</p>", status_code=404)
    # no-cache: після оновлення застосунку браузер перевіряє сторінку, а не показує стару копію з кешу
    return FileResponse(UI_PAGE, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/chat/config", tags=["Технічний чат"], summary="Ролі, збої, схема конвеєра, модель (без ключів)")
def chat_config() -> dict:
    from .config import EVAL_TODAY
    from .rag import NO_ANSWER_THRESHOLD

    from . import chat_tools
    from .llm import has_key
    if source_chat.enabled():
        # v9 — джерела НаУОА, пошук запускає код; v10 — у тій самій розмові модель пропонує виклик.
        in_sources = {"mcp_missing_server", "lose_response"}
        faults = [{"id": k, "label": label, "short": brief,
                   "versions": [*versions, "v9"] if k in in_sources else versions}
                  for k, (label, versions, brief) in chat_tools.FAULTS.items()]
        return {
            "default_version": "v10", "default_tool_source": "mcp", "key_configured": has_key(), "roles": ["student", "staff"], "students": ["S-1077", "S-2040"],
            "versions": [{"id": "v9", "label": "Джерела НаУОА: пошук запускає код"},
                         {"id": "v10", "label": "Інструменти: виклик пропонує модель"}],
            "tool_sources": [{"id": "direct", "label": "застосунок (прямий виклик)"},
                             {"id": "mcp", "label": "сервер MCP (stdio)"}],
            "today": date.today().isoformat(), "eval_today": EVAL_TODAY.isoformat(),
            "source_scope": source_chat.SCOPES[source_chat.scope()],
            "prompts": source_chat.PROMPTS,
            "faults": faults,
            "pipeline": source_chat.PIPELINE,
            "pipelines": {"v9": source_chat.PIPELINE, "sources": source_chat.PIPELINE,
                          "v10": chat_tools.PIPELINE_TOOLS, "v10-mcp": chat_tools.PIPELINE_MCP,
                          "action": chat_tools.PIPELINE_ACTION, "manual": chat_tools.PIPELINE_MANUAL},
            **_model(),
        }
    s = _state()
    short = {"no_validity_filter": "Без фільтра чинності", "injection": "Інструкції у документі",
             "paraphrased_quote": "Перефразована цитата", "shared_history": "Спільна історія"}
    faults = [{"id": k, "label": v, "short": short[k], "versions": ["v9"]} for k, v in FAULTS.items()]
    faults += [{"id": k, "label": label, "short": brief, "versions": versions}
               for k, (label, versions, brief) in chat_tools.FAULTS.items()]
    return {"default_version": "v10", "default_tool_source": "mcp", "key_configured": has_key(), "roles": ["student", "staff"], "students": ["S-1077", "S-2040"],
            "versions": [{"id": "v9", "label": "v9 — пам'ять + RAG з перевіркою (тема 4)"},
                         {"id": "v10", "label": "v10 — інструменти, MCP, підтвердження дій (тема 5)"}],
            "tool_sources": [{"id": "direct", "label": "застосунок (прямий виклик)"},
                             {"id": "mcp", "label": "сервер MCP (stdio)"}],
            "today": date.today().isoformat(), "eval_today": EVAL_TODAY.isoformat(),
            "faults": faults, "pipeline": PIPELINE,
            "pipelines": {"v9": PIPELINE, "v10": chat_tools.PIPELINE_TOOLS, "v10-mcp": chat_tools.PIPELINE_MCP,
                          "action": chat_tools.PIPELINE_ACTION, "manual": chat_tools.PIPELINE_MANUAL},
            "threshold": NO_ANSWER_THRESHOLD, "reranker": s["reranker"] is not None, **_model()}


def _student(x_demo_student: str) -> str:
    import re
    if not re.fullmatch(r"S-\d{4}", x_demo_student):
        raise HTTPException(status_code=422, detail="X-Demo-Student має формат S-1234")
    return x_demo_student


def conversation_id(session_id: str, role: str, student: str) -> str:
    """Сесія моделі й журнал належать конкретній навчальній особі та ролі."""
    return f"{role}:{student}:{session_id}"


@router.post("/chat/sync", tags=["Технічний чат"], summary="Повідомлення → відповідь і повний слід одним JSON")
def chat_sync(req: ChatRequest, x_demo_role: str = Header(default="student"),
              x_demo_student: str = Header(default="S-1077")) -> dict:
    role, student = _role(x_demo_role), _student(x_demo_student)
    scoped = req.model_copy(update={"session_id": conversation_id(req.session_id, role, student)})
    with _lock:
        result = run_turn(scoped, role, Tracer(), student)
        result["session_id"] = req.session_id
        _remember(scoped, result)
    return result


@router.post("/chat", tags=["Технічний чат"], summary="Повідомлення → потік подій SSE: етапи, потім відповідь")
def chat_stream(req: ChatRequest, x_demo_role: str = Header(default="student"),
                x_demo_student: str = Header(default="S-1077")):
    role, student = _role(x_demo_role), _student(x_demo_student)
    scoped = req.model_copy(update={"session_id": conversation_id(req.session_id, role, student)})
    events: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            with _lock:
                result = run_turn(scoped, role, Tracer(on_event=lambda e: events.put(("trace", e.to_dict()))), student)
                result["session_id"] = req.session_id
                _remember(scoped, result)
            events.put(("answer", {k: v for k, v in result.items() if k != "trace"}))
        except Exception as err:                         # запасний випадок: run_turn сам ловить збої етапів
            events.put(("error", {"detail": f"{type(err).__name__}"}))
        finally:
            events.put(None)

    threading.Thread(target=work, daemon=True).start()

    def stream():
        while (item := events.get()) is not None:
            name, data = item
            yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream; charset=utf-8",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class ActionDecision(BaseModel):
    session_id: str = Field("s1", min_length=1, max_length=100)
    decision: Literal["confirm", "reject"] = "confirm"
    fingerprint: str = Field("", max_length=128, description="відбиток з екрана підтвердження")
    faults: list[FaultId] = Field(default_factory=list, description="заплановані збої для цього натискання")


@router.post("/chat/actions/{action_id}", tags=["Технічний чат"],
             summary="Тема 5: «Підтвердити» / «Скасувати» очікуваної дії — результат і слід одним JSON")
def chat_action(body: ActionDecision, action_id: str, x_demo_role: str = Header(default="student"),
                x_demo_student: str = Header(default="S-1077")) -> dict:
    from .chat_tools import run_action
    from .tools import Session
    from .tools_api import state as tools_state
    # Дію команди /звернення (v9) збережено в сесії розмови, дію v10 — у сесії студента з заголовка.
    role, student = _role(x_demo_role), _student(x_demo_student)
    scoped_id = conversation_id(body.session_id, role, student)
    source_session = source_chat.action_session(scoped_id) if source_chat.enabled() else None
    demo = (source_session is not None
            and tools_state()["pending"].get(action_id, source_session.student_id) is not None)
    session = source_session if demo else Session(student, role)
    with _lock:
        result = run_action(action_id, body.decision, body.fingerprint, session, body.faults, Tracer())
        label = "Підтвердити" if body.decision == "confirm" else "Скасувати"
        key = source_chat.session_key(scoped_id)
        turns = _turns.setdefault(key, [])
        turns.append({"message": f"«{label}» {action_id}",
                      "config": {"version": "v9" if demo else "v10", "faults": body.faults},
                      "session_id": body.session_id, **result})
        del turns[:-20]
        memory = _state()["memory"]
        memory.add(key, "user", f"«{label}» {action_id}")
        memory.add(key, "assistant", result["answer"]["answer"])
    return {"session_id": body.session_id, **result}


@router.get("/chat/documents/{doc_id}", tags=["Технічний чат"])
def chat_document(doc_id: str):
    path = source_chat.downloadable(doc_id) if source_chat.enabled() else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Документ недоступний для завантаження.")
    return FileResponse(path, media_type="text/markdown", filename=path.name)


@router.get("/chat/{session_id}", tags=["Технічний чат"], summary="Історія розмови й слід останніх кроків")
def chat_history(session_id: str, x_demo_role: str = Header(default="student"),
                 x_demo_student: str = Header(default="S-1077")) -> dict:
    from copy import deepcopy
    from .tools_api import state as tools_state

    memory = _state()["memory"]
    role, student = _role(x_demo_role), _student(x_demo_student)
    scoped_id = conversation_id(session_id, role, student)
    key = source_chat.session_key(scoped_id)
    turns = deepcopy(_turns.get(key, []))
    source_session = source_chat.action_session(scoped_id) if source_chat.enabled() else None
    for turn in turns:
        for card in (turn.get("answer") or {}).get("actions", []):
            action = tools_state()["pending"].get(card["action_id"], student)
            if action is None and source_session is not None:
                action = tools_state()["pending"].get(card["action_id"], source_session.student_id)
            card["state"] = action.state if action is not None else "unavailable"
    return {"session_id": session_id, "messages": memory.all(key), "summary": memory.summary(key),
            "turns": turns}
