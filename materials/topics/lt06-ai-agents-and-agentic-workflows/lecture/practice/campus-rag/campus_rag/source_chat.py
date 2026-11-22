"""Підготовлені джерела «Кампусу» та пошук через MCP."""

import os
from contextlib import contextmanager
from datetime import date
from functools import cache
from pathlib import Path

from .config import ROOT


SCOPES = {
    "university": "Загальні правила НаУОА для випускних робіт",
    "mup-2": "МУП-2, магістратура, Комп’ютерні науки, 2026/2027",
    "kn-3-demo": "КН-3, Комп’ютерні науки, виробнича практика, демонстраційні приклади",
}


DEFAULT_INDEX_ROOT = ROOT / "data" / "source-index"      # у .gitignore; будує python -m campus_rag.index --source <набір>


def index_root() -> Path:
    """Корінь індексів наборів: CAMPUS_SOURCE_INDEX_ROOT, якщо задано, інакше data/source-index застосунку."""
    value = os.getenv("CAMPUS_SOURCE_INDEX_ROOT")
    return Path(value) if value else DEFAULT_INDEX_ROOT


def enabled(source: str = "kn-3-demo") -> bool:
    """Чи під'єднано індекс набору: корінь задано явно або індекс уже побудовано в data/source-index."""
    from .index import META_FILE

    return bool(os.getenv("CAMPUS_SOURCE_INDEX_ROOT")) or (DEFAULT_INDEX_ROOT / source / META_FILE).is_file()


def source_documents(source: str) -> Path:
    """Тексти набору лежать у даних застосунку: data/source-docs/<набір>."""
    return ROOT / "data" / "source-docs" / source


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
    path = index_root() / source
    if not (path / META_FILE).is_file() or os.getenv("QDRANT_URL"):
        raise RuntimeError(f"Немає локального індексу набору «{source}»: python -m campus_rag.index --source {source}.")
    chunks = load_chunks("headings", docs_dir=data)
    if not chunks:
        raise RuntimeError("Матеріали цього набору відсутні.")
    index = CampusIndex(chunks, _embedder(), path=path, rebuild=False)
    try:
        yield RulesSearch(index, today=date.today())
    finally:
        index.close()


async def search(source: str, query: str, tracer, *, role: str, top_k: int, searcher):
    from .mcp_client import connect
    from .mcp_server import build_server

    arguments = {"query": query, "top_k": top_k}
    started = tracer.clock()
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
                       input={"tool": "search_rules", **arguments},
                       output={"count": len(fragments)}, since=started)
    tracer.emit("retrieval.hybrid", "BM25 + Qdrant", "process", "Результати RAG", source,
                output={"fragments": fragments}, parent=call.seq)
    return fragments
