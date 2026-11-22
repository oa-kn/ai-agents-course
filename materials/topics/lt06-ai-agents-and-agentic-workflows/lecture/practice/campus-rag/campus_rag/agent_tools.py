"""Тема 6: набір інструментів агента «Кампусу» — три інструменти попередньої теми плюс перелік власних звернень.

Контракти попередньої теми (tools.py) не змінюються: новий інструмент додається тут, тож перелік
інструментів одного обміну, тести й сервер MCP попередньої теми лишаються такими самими.
`list_my_requests` — лише читання; студента бере застосунок із сесії, у схемі аргументів його немає.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .requests_store import ResponseLost, StoreUnavailable
from .tools import CONTRACTS, Handler, SearchRulesArgs, Session, ToolResult, Toolbox, _strip_titles, parse


class ListMyRequestsArgs(BaseModel):
    """Повертає всі звернення поточного студента: номер, тип (topic_change, recheck, certificate) і стан.
    Використовуй перед поданням нового звернення, щоб не створити дубль, і коли студент не пам'ятає номер.
    Аргументів немає: студента визначає застосунок."""

    model_config = ConfigDict(extra="forbid")


AGENT_CONTRACTS: dict[str, type[BaseModel]] = {**CONTRACTS, "list_my_requests": ListMyRequestsArgs}

# Порядок у переліку для моделі: спершу читання, потім підготовка дії.
AGENT_TOOL_NAMES = ["list_my_requests", "search_rules", "get_request_status", "create_request"]


def agent_tool_descriptions(names: list[str] | None = None, strict: bool = True) -> list[dict]:
    """Описи інструментів агента у форматі Responses API."""
    tools = []
    for name in names or AGENT_TOOL_NAMES:
        model = AGENT_CONTRACTS[name]
        tools.append({"type": "function",
            "name": name,
            "description": " ".join(model.__doc__.split()),
            "parameters": _strip_titles(model.model_json_schema()),
            "strict": strict,
        })
    return tools


class AgentToolbox(Toolbox):
    """Реєстр інструментів агента: успадковує перевірки попередньої теми, додає перелік звернень."""

    def registry(self) -> dict:
        tools = super().registry()
        tools["list_my_requests"] = self.list_my_requests
        return tools

    def list_my_requests(self, raw_args: str, session: Session) -> ToolResult:
        args = parse(ListMyRequestsArgs, raw_args or "{}")                      # 1. форма: зайві поля — помилка
        if isinstance(args, ToolResult):
            return args
        adapter = self.adapter                                                  # інтеграційна межа: та сама мережа
        try:
            rows = adapter.network.send(f"list {session.student_id}",
                                        lambda: adapter.store.rows(session.student_id))   # 3. право: лише свої
        except StoreUnavailable:
            result = ToolResult.failed("unavailable", "Сховище звернень тимчасово недоступне", retry_after_s=30)
        except ResponseLost:
            result = ToolResult.unknown("timeout", "Сховище не відповіло вчасно")
        else:
            result = ToolResult.ok([{"request_id": r["request_id"], "topic": r["topic"], "status": r["status"]}
                                    for r in rows])
        self.log.append({"tool": "list_my_requests", "args": {}, "outcome": result.outcome})
        return result


def mcp_search_handler(server) -> Handler:
    """search_rules, який виконує сервер MCP попередньої теми: та сама предметна функція, інший адаптер.
    Host перевіряє форму аргументів до відправлення; роль сервер бере з налаштувань свого запуску."""
    import anyio

    from .mcp_client import call, result_text

    def handler(raw_args: str, session: Session) -> ToolResult:
        args = parse(SearchRulesArgs, raw_args)
        if isinstance(args, ToolResult):
            return args
        result = anyio.run(call, server, "search_rules", args.model_dump())
        if result.is_error:
            return ToolResult.failed("tool_error", result_text(result))
        return ToolResult.ok((result.structured_content or {}).get("result", []))

    return handler
