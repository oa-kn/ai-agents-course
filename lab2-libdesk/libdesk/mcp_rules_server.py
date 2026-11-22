"""Власний сервер MCP «libdesk-rules» (stdio): один інструмент читання — пошук у довідці.

Викликає ТУ САМУ предметну функцію, що й /ask (SearchService.search_fragments), з тими самими
фільтрами доступу й чинності. Роль задає host під час запуску (LIBDESK_ROLE), а не модель.
stdout належить протоколу — журнал лише в stderr.

Ручний запуск (сервер чекає повідомлень JSON-RPC на stdin):
    LIBDESK_ROLE=reader python -m libdesk.mcp_rules_server
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import date
from typing import Annotated

from pydantic import Field
from mcp.server import MCPServer

from .search_service import SearchService, build_search_service

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[libdesk-rules] %(message)s")
log = logging.getLogger("libdesk-rules")


def build_server(service: SearchService, role: str, today=date.today) -> MCPServer:
    mcp = MCPServer("libdesk-rules")

    @mcp.tool()
    def search_rules(query: Annotated[str, Field(min_length=3, max_length=300)]) -> dict:
        """Шукає фрагменти чинних правил бібліотеки «Абонемент» (строки видачі, ліміти, втрата книг,
        читальний зал, заборгованість). Повертає фрагменти з chunk_id. Не використовуй для видач."""
        log.info("search_rules role=%s query_len=%d", role or "-", len(query))   # текст запиту не пишемо
        return service.search_fragments(query, role=role, today=today())

    return mcp


def main() -> None:
    role = os.environ.get("LIBDESK_ROLE", "")
    service, notes = build_search_service()
    for note in notes:
        log.info(note)
    build_server(service, role).run(transport="stdio")


if __name__ == "__main__":
    main()
