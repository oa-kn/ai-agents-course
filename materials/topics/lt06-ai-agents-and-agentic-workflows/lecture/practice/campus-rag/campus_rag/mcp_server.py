"""Тема 5, розділ 5.3: сервер MCP «Кампусу» — ще один адаптер навколо тієї самої функції пошуку.

Запуск як підпроцес (так робить host через stdio):
    python -m campus_rag.mcp_server
Налаштування запуску (змінні середовища, які задає host у параметрах запуску, а не модель):
    CAMPUS_ROLE=student|staff   роль, від імені якої працює сервер
    CAMPUS_EMBEDDER=hash        заглушки замість моделей (перевірка запуску без завантажень)
    CAMPUS_NO_RERANK=1          без моделі повторного ранжування

stdout належить протоколу: журнал пишемо лише в stderr через logging, жодного print.
"""

import contextlib
import logging
import sys
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from pydantic import Field

from . import rules

log = logging.getLogger("campus.mcp")


def build_server(searcher: rules.RulesSearch, role: str) -> MCPServer:
    """Сервер із трьома можливостями: tool (пошук), resource (документ), prompt (шаблон питання)."""
    mcp = MCPServer("campus", instructions="Документи НаУОА в корпусі «Кампусу» (навчальний статус).")

    @mcp.tool()
    def search_rules(
        query: Annotated[str, Field(min_length=3, max_length=300, description="Питання своїми словами")],
        top_k: Annotated[int, Field(ge=1, le=5, description="Скільки фрагментів повернути")] = 3,
    ) -> list[rules.Fragment]:
        """Шукає фрагменти чинних правил у документах НаУОА корпусу «Кампусу».
        Використовуй для питань про кваліфікаційні роботи: строки, перевірку на текстові збіги,
        подання, допуск і захист. Не використовуй для статусу конкретного звернення."""
        log.info("search_rules query_len=%d top_k=%d role=%s", len(query), top_k, role)
        try:
            return searcher.search(query, top_k=top_k, role=role)      # роль — з налаштувань запуску
        except ValueError as e:
            raise ToolError(str(e)) from e                             # модель бачить причину й може виправити

    @mcp.resource("campus://docs/{doc_id}")
    def document(doc_id: str) -> str:
        """Повний текст чинного документа НаУОА, доступного ролі сервера."""
        log.info("resource doc_id=%s role=%s", doc_id, role)
        try:
            return searcher.document(doc_id, role=role)
        except LookupError as e:
            raise ResourceError(str(e)) from e

    @mcp.prompt()
    def ask_about_rule(topic: str) -> str:
        """Шаблон питання про правило: користувач обирає його сам у інтерфейсі host."""
        return (f"Знайди в документах НаУОА чинне правило про «{topic}». Відповідай лише за знайденими "
                "фрагментами, назви doc_id і дату чинності; якщо правила немає — так і скажи.")

    return mcp


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[сервер MCP] %(message)s")
    role = rules.role_from_server_config()
    log.info("запуск: роль=%s; завантажуємо індекс…", role)
    with contextlib.redirect_stdout(sys.stderr):      # випадковий print бібліотеки не зіпсує протокол
        searcher = rules.searcher_from_config()
    server = build_server(searcher, role)
    log.info("готовий, транспорт stdio")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
