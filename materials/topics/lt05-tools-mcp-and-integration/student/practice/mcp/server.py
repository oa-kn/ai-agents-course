"""Малий довідник настільних ігор. stdout використовує лише протокол MCP."""

from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

server = MCPServer("board-games", instructions="Довідник вигаданого клубу настільних ігор.")
ITEMS = [
    {"id": "G-01", "title": "Космічна пошта", "players": 4},
    {"id": "G-02", "title": "Місто садів", "players": 2},
    {"id": "G-03", "title": "Пошта драконів", "players": 6},
]


@server.tool()
def search_items(
    query: Annotated[str, Field(min_length=2, max_length=80)],
) -> list[dict]:
    """Знайти ігри за частиною назви; порожній результат означає, що збігів немає."""
    query = query.strip().casefold()
    if len(query) < 2:
        raise ToolError("invalid_query: потрібно щонайменше два змістовні символи")
    return [dict(item) for item in ITEMS if query in item["title"].casefold()]


@server.tool()
def get_item(
    item_id: Annotated[str, Field(pattern=r"^G-\d{2}$")],
) -> dict:
    """Отримати картку гри за id з результату пошуку; невідомий id дає not_found."""
    for item in ITEMS:
        if item["id"] == item_id:
            return dict(item)
    raise ToolError("not_found: гри немає в довіднику")


if __name__ == "__main__":
    server.run(transport="stdio")
