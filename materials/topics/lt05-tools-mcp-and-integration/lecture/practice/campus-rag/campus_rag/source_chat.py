"""Єдиний шлях чату з підготовленим корпусом та пошуком через MCP."""

import asyncio
import json
import os
from contextlib import contextmanager
from datetime import date
from functools import cache
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from .config import ROOT
from .memory import REWRITE_PROMPT, build_history, rewrite_query
from .rag import PROMPT_JSON, ask_model, refusal, verify_citations


SCOPES = {
    "university": "Загальні правила НаУОА для випускних робіт",
    "mup-2": "МУП-2, магістратура, Комп’ютерні науки, 2026/2027",
    "kn-3-demo": "КН-3, Комп’ютерні науки, виробнича практика, демонстраційні приклади",
}

PIPELINE = [
    {"id": "memory", "label": "Пам’ять", "stages": ["memory.load", "memory.rewrite"]},
    {"id": "mcp", "label": "MCP", "stages": ["mcp.list", "mcp.call"]},
    {"id": "rag", "label": "Пошук RAG", "stages": ["retrieval.hybrid"]},
    {"id": "web", "label": "Сайти НаУОА", "stages": ["web.search"]},
    {"id": "answer", "label": "Модель", "stages": ["answer.model"]},
    {"id": "verify", "label": "Перевірка цитат", "stages": ["answer.verify"]},
    {"id": "action", "label": "Очікувана дія", "stages": ["action.propose"]},
    {"id": "final", "label": "Відповідь", "stages": ["final"]},
]


def scope() -> str:
    selected = os.getenv("CAMPUS_SOURCE_SCOPE", "university")
    if selected not in SCOPES:
        raise ValueError("Невідомий набір джерел «Кампусу».")
    return selected


def enabled() -> bool:
    return bool(os.getenv("CAMPUS_SOURCE_INDEX_ROOT"))


def session_key(session_id: str) -> str:
    return f"sources:{scope()}:{session_id}" if enabled() else session_id


def action_session(session_id: str):
    from .tools import Session

    digest = sha256(session_key(session_id).encode()).hexdigest()
    return Session(f"source-demo-{digest}")


def downloadable(doc_id: str) -> Path | None:
    if doc_id == "thesis-upload" and scope() == "university":
        return source_documents("university") / "thesis-upload.md"
    return None


def source_documents(source: str) -> Path:
    if source == "university":
        return ROOT / "data" / "source-docs" / source
    return ROOT.parents[2] / "teacher" / "campus-sources" / "index-input" / source


def _propose(req, memory, tracer, text: str) -> dict:
    from .actions import propose_create_request
    from .chat_tools import action_card
    from .tools_api import state

    pending = state()["pending"]
    session = action_session(req.session_id)
    result = propose_create_request(
        json.dumps({"topic": "certificate", "text": text}, ensure_ascii=False),
        session, pending,
    )
    actions = []
    if result.outcome == "pending":
        action = pending.get(result.data["action_id"], session.student_id)
        actions.append(action_card(action))
    message = ("Демонстраційне звернення підготовлено. Перевірте текст і підтвердьте або скасуйте."
               if actions else "Введіть текст демонстраційного звернення від 10 до 1000 символів.")
    status = "pending" if actions else "no_answer"
    tracer.emit("action.propose", "Сервіс", "decision", "Підготовка звернення", message)
    tracer.emit("final", "Довідка", "final", "Відповідь", message)
    sid = session_key(req.session_id)
    memory.add(sid, "user", "Підготувати демонстраційне звернення")
    memory.add(sid, "assistant", message)
    return {"session_id": req.session_id, "status": status,
            "answer": {"answer": message, "status": status, "citations": [], "actions": actions},
            "model_calls": 0, "pipeline": "sources", "trace": tracer.to_list()}


@cache
def _embedder():
    from .embeddings import get_embedder

    return get_embedder("e5")


@contextmanager
def open_searcher(source: str):
    from .corpus import load_chunks
    from .index import META_FILE, CampusIndex
    from .rules import RulesSearch

    data = source_documents(source)
    path = Path(os.environ["CAMPUS_SOURCE_INDEX_ROOT"]) / source
    if not (path / META_FILE).is_file() or os.getenv("QDRANT_URL"):
        raise RuntimeError("Потрібен перевірений локальний індекс цього набору.")
    chunks = load_chunks("headings", docs_dir=data)
    if not chunks:
        raise RuntimeError("Матеріали цього набору відсутні.")
    index = CampusIndex(chunks, _embedder(), path=path, rebuild=False)
    try:
        yield RulesSearch(index, today=date.today())
    finally:
        index.close()


MISSING_SERVER_COMMAND = "campus-server-does-not-exist"


async def _start_missing_server(tracer) -> None:
    """Запланований збій: host справді запускає неіснуючу команду сервера через stdio."""
    from .mcp_client import connect, server_params

    started = tracer.clock()
    try:
        async with connect(server_params(command=MISSING_SERVER_COMMAND)) as client:
            await client.list_tools()
    except Exception as err:                          # OSError або група винятків anyio
        tracer.emit("mcp.list", "Host", "fail", "Запуск сервера MCP",
                    "Дочірній процес не стартував: host не отримав переліку інструментів.",
                    output={"transport": "stdio", "command": MISSING_SERVER_COMMAND,
                            "error": type(err).__name__}, since=started)
        raise RuntimeError("Сервер MCP недоступний.") from err
    raise RuntimeError("Неочікувано: неіснуюча команда сервера запустилася.")


async def search(source: str, query: str, tracer, missing_server: bool = False):
    from .mcp_client import connect
    from .mcp_server import build_server

    if missing_server:
        await _start_missing_server(tracer)
    role = "student" if source == "university" else "staff"
    arguments = {"query": query[:300], "top_k": 3}
    started = tracer.clock()
    with open_searcher(source) as searcher:
        # Індекс уже відкрито в процесі застосунку, тому клієнт з'єднується з об'єктом сервера без
        # підпроцесу. Запуск дочірнього процесу через stdio показує режим v10 · сервер MCP.
        async with connect(build_server(searcher, role)) as client:
            listed = await client.list_tools()
            names = [item.name for item in listed.tools]
            tracer.emit("mcp.list", "Host", "decision", "Перелік інструментів", source,
                        output={"tools": names, "transport": "у процесі застосунку (Client(server))"})
            if "search_rules" not in names:
                raise RuntimeError("Сервер MCP не надає пошук.")
            result = await client.call_tool("search_rules", arguments)
    if result.is_error or result.structured_content is None:
        raise RuntimeError("Пошук через MCP не виконався.")
    fragments = result.structured_content["result"]
    call = tracer.emit("mcp.call", "MCP", "process", "Виклик пошуку", source,
                       input={"tool": "search_rules", "top_k": arguments["top_k"]},
                       output={"count": len(fragments)}, since=started)
    tracer.emit("retrieval.hybrid", "BM25 + Qdrant", "process", "Результати RAG", source,
                output={"fragments": fragments}, parent=call.seq)
    return fragments


def run_turn(req, memory, chat, tracer) -> dict:
    selected = scope()
    command, _, draft = req.message.partition(" ")
    if command.casefold() == "/звернення":
        return _propose(req, memory, tracer, draft.strip())
    sid = session_key(req.session_id)
    history = build_history(memory, sid)
    tracer.emit("memory.load", "SQLite", "process", "Пам’ять розмови", selected,
                output={"messages": len(history)})
    answer = refusal()
    web_sources = {}
    status = "no_answer"
    stage = "memory.rewrite"

    def model(messages):
        if stage == "memory.rewrite":
            prepared = REWRITE_PROMPT.format(history="[історія прихована]", question="[запит приховано]")
        else:
            prepared = messages[-1]["content"].replace(context, "[запит і навчальний контекст приховано]")
        tracer.emit(stage, "Модель", "model", "Підготовлений запит до моделі", SCOPES[selected],
                    output={"messages": len(messages), "prompt": prepared})
        return chat(messages)

    question = req.message
    context = f"Навчальний контекст: {SCOPES[selected]}. Запит: {question}"
    try:
        memory.add(sid, "user", question)
        query = rewrite_query(memory, sid, question, model)
        tracer.emit(stage, "Сервіс", "process", "Пошуковий запит", query)
        stage = "mcp.call"
        fragments = asyncio.run(search(selected, query, tracer,
                                       missing_server="mcp_missing_server" in req.config.faults))
        if req.web_search:
            from .university_web import search_via_mcp

            started = tracer.clock()
            try:
                web = asyncio.run(search_via_mcp(query))
            except Exception:
                tracer.emit("web.search", "MCP", "fail", "Пошук на сайтах НаУОА",
                            "Вебпошук недоступний. Використовуємо локальні матеріали.", since=started)
            else:
                web_sources = {f["chunk_id"]: {"title": f["title"], "url": f["url"]}
                               for f in web.fragments}
                fragments.extend(web.fragments)
                tracer.emit("web.search", "MCP", "process", "Пошук на сайтах НаУОА",
                            f"Знайдено фрагментів: {len(web_sources)}",
                            output={"sources": list(web_sources.values()), "unavailable": web.unavailable},
                            since=started)
        if fragments:
            evidence = {f["chunk_id"]: SimpleNamespace(text=f["text"]) for f in fragments}
            stage = "answer.model"
            answer = ask_model(
                context + "\nЯкщо правила для названої групи немає в джерелах, прямо скажи про це. "
                "Якщо бракує курсу, рівня або групи, постав одне уточнення. "
                "Правила з демонстраційних джерел завжди позначай як приклади.",
                list(evidence), history, chunk_by_id=evidence, chat=model,
            )
            ok = verify_citations(answer, list(evidence), evidence)
            tracer.emit("answer.verify", "Сервіс", "decision" if ok else "fail",
                        "Перевірка цитат", "Прийнято" if ok else "Відхилено",
                        output={"accepted": ok})
            if not ok:
                answer = refusal()
            status = answer.status
        memory.add(sid, "assistant", answer.answer)
    except Exception:
        status = "error"
        answer = refusal().model_copy(update={"answer": "Не вдалося завершити запит. Повторіть його після відновлення сервісу."})
        tracer.emit(stage, "Сервіс", "fail", "Збій", "Етап не завершено.")
    tracer.emit("final", "Довідка", "final", "Відповідь", answer.answer,
                output={"status": status})
    cited_web = [web_sources[c.chunk_id] for c in answer.citations if c.chunk_id in web_sources]
    cited_docs = {c.chunk_id.split("#", 1)[0] for c in answer.citations}
    files = [{"title": "Пам’ятка з подання роботи (текст)", "url": f"/chat/documents/{doc_id}"}
             for doc_id in sorted(cited_docs) if downloadable(doc_id)]
    return {"session_id": req.session_id, "status": status, "answer": answer.model_dump(),
            "web_sources": list({item["url"]: item for item in cited_web}.values()),
            "documents": files,
            "model_calls": chat.calls, "pipeline": "sources", "trace": tracer.to_list()}


PROMPTS = [
    {"title": "Переформулювання питання", "text": REWRITE_PROMPT},
    {"title": "Відповідь за джерелами", "text": PROMPT_JSON},
]
