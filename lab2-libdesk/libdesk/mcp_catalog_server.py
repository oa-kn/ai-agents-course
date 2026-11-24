"""MCP зовнішнього сервісу: невеликий адаптер над публічним Open Library Search API (stdio).

Лише читання. Без ключа. У запиті до Open Library — тільки пошуковий рядок (без персональних даних).
Кожен елемент має фактичне джерело — адресу сторінки в Open Library.

    python -m libdesk.mcp_catalog_server
    LIBDESK_CATALOG_URL=http://127.0.0.1:9 python -m libdesk.mcp_catalog_server   # контрольований збій
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Annotated

import httpx
from pydantic import Field
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import config

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[libdesk-catalog] %(message)s")
log = logging.getLogger("libdesk-catalog")

USER_AGENT = "libdesk-lab2/1.0 (educational project; contact: student)"
MAX_TEXT = 200


def build_server(http: httpx.Client | None = None, base_url: str | None = None) -> MCPServer:
    base = (base_url or os.environ.get("LIBDESK_CATALOG_URL") or config.OPENLIBRARY_URL).rstrip("/")
    # внутрішні тайм-аути менші за 10 с, після яких host сам обриває обмін
    client = http or httpx.Client(timeout=httpx.Timeout(8.5, connect=6.0), headers={"User-Agent": USER_AGENT})
    mcp = MCPServer("libdesk-catalog")

    @mcp.tool()
    def search_books(query: Annotated[str, Field(min_length=2, max_length=100)],
                     limit: Annotated[int, Field(ge=1, le=5)] = 5) -> dict:
        """Шукає книги в публічному каталозі Open Library за назвою або автором. Лише читання."""
        log.info("search_books query_len=%d limit=%d", len(query), limit)
        try:
            r = client.get(f"{base}/search.json", params={
                "q": query, "limit": limit, "fields": "key,title,author_name,first_publish_year,language"})
            r.raise_for_status()
        except httpx.TimeoutException:
            raise ToolError("upstream_timeout: Open Library не відповів вчасно") from None
        except httpx.HTTPStatusError as e:
            raise ToolError(f"upstream_http_{e.response.status_code}") from None
        except httpx.HTTPError:
            raise ToolError("upstream_unavailable: Open Library недоступний") from None
        items = []
        for doc in r.json().get("docs", [])[:limit]:
            items.append({
                "title": str(doc.get("title", ""))[:MAX_TEXT],
                "authors": [str(a)[:MAX_TEXT] for a in doc.get("author_name", [])[:3]],
                "year": doc.get("first_publish_year"),
                "source": f"https://openlibrary.org{doc.get('key', '')}",   # фактичне джерело
            })
        return {"service": "openlibrary.org", "query": query, "items": items}

    return mcp


if __name__ == "__main__":
    build_server().run(transport="stdio")