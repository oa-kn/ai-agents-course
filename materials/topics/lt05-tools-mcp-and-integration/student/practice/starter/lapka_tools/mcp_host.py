"""Готова інтеграція (не завдання): host із клієнтом MCP — запуск сервера, перелік інструментів, виклик через сервер.

`Client(stdio_client(params))` запускає сервер дочірнім процесом і узгоджує версію протоколу; вихід
із `async with` від'єднується й завершує процес. У тестах замість параметрів передають об'єкт
сервера: `Client(server)` з'єднується в тому самому процесі, без підпроцесу.
"""

from __future__ import annotations

import json
import sys

from mcp import Client, StdioServerParameters, stdio_client

from .calling import SYSTEM, Exchange
from .config import ROOT
from .llm import LLM, ToolCall, tool_result_item

ALLOWED_TOOLS = {"search_services", "find_free_slots"}     # рішення host: що з переліку сервера показати моделі


def server_params(owner_id: str = "O-301", command: str | None = None) -> StdioServerParameters:
    """Налаштування запуску сервера. Власника задає host; ключі моделей серверу не потрібні й не передаються."""
    return StdioServerParameters(command=command or sys.executable, args=["-m", "lapka_tools.mcp_server"],
                                 env={"LAPKA_OWNER_ID": owner_id, "PYTHONIOENCODING": "utf-8"}, cwd=str(ROOT))


def server_log():
    """Куди йде stderr сервера: термінал host. Потрібен справжній файловий дескриптор, тому, якщо
    sys.stderr підмінено (наприклад, перехопленням виводу в тестах), беремо початковий sys.__stderr__."""
    try:
        sys.stderr.fileno()
        return sys.stderr
    except (AttributeError, OSError, ValueError):
        return sys.__stderr__


def connect(server) -> Client:
    """Client для параметрів запуску (stdio) або для об'єкта сервера (у тому самому процесі)."""
    if isinstance(server, StdioServerParameters):
        return Client(stdio_client(server, errlog=server_log()))
    return Client(server)


def to_provider_tool(name: str, description: str | None, input_schema: dict) -> dict:
    """Опис інструмента MCP → function tool Responses API: назва, опис і JSON Schema переносяться як є.
    strict не вмикаємо: схему написав автор сервера, і вона може не відповідати вимогам суворого режиму
    (наприклад, max_results зі значенням за замовчуванням не входить до required)."""
    return {"type": "function", "name": name, "description": description or "", "parameters": input_schema,
            "strict": False}


def result_text(result) -> str:
    """Текст результату виклику для моделі: структурований вміст, якщо є, інакше текстові блоки."""
    if result.structured_content is not None and not result.is_error:
        return json.dumps(result.structured_content, ensure_ascii=False)
    return "\n".join(getattr(block, "text", "") for block in result.content)


async def describe(server) -> dict:
    """Що надає сервер: tools, шаблони resources і prompts."""
    async with connect(server) as client:
        tools = await client.list_tools()
        templates = await client.list_resource_templates()
        prompts = await client.list_prompts()
        return {
            "server": client.server_info.name if client.server_info else "?",
            "protocol": client.protocol_version,
            "tools": [{"name": t.name, "description": t.description, "input_schema": t.input_schema,
                       "output_schema": t.output_schema} for t in tools.tools],
            "resources": [t.uri_template for t in templates.resource_templates],
            "prompts": [p.name for p in prompts.prompts],
        }


async def call(server, name: str, arguments: dict):
    async with connect(server) as client:
        return await client.call_tool(name, arguments)


async def execute_call(client: Client, call: ToolCall) -> tuple[str, bool]:
    """Виконати одну пропозицію моделі через сервер. Повертає (текст для моделі, is_error).

    Перевірки host перед сервером: назва — лише з ALLOWED_TOOLS (сховати інструмент від моделі ще не
    означає заборонити виклик), аргументи від провайдера — рядок JSON, а call_tool чекає словник.
    """
    if call.name not in ALLOWED_TOOLS:
        return f"Інструмент {call.name} недоступний", True
    try:
        args = json.loads(call.arguments or "{}")
    except json.JSONDecodeError:
        return "Аргументи не є JSON", True
    if not isinstance(args, dict):
        return "Аргументи мають бути об'єктом JSON", True
    result = await client.call_tool(call.name, args)                        # виконує сервер
    return result_text(result), bool(result.is_error)


async def answer_via_mcp(question: str, server, llm: LLM) -> Exchange:
    """Той самий обмін, що calling.answer: змінилися джерело переліку інструментів і виконавець."""
    ex = Exchange(question)
    async with connect(server) as client:
        listed = await client.list_tools()
        tools = [to_provider_tool(t.name, t.description, t.input_schema)
                 for t in listed.tools if t.name in ALLOWED_TOOLS]               # host вирішує, що показати
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
        turn = llm(messages, tools, "auto")
        ex.proposals = list(turn.tool_calls)
        if not turn.tool_calls:
            ex.answer = turn.text
            return ex
        messages.extend(turn.items())                                         # елементи function_call
        for c in turn.tool_calls:
            text, is_error = await execute_call(client, c)
            if not is_error:
                ex.executed.append(c.name)
            ex.results.append((c.id, {"is_error": is_error, "text": text}))
            messages.append(tool_result_item(c.id, json.dumps({"is_error": is_error, "content": text},
                                                              ensure_ascii=False)))       # function_call_output
        ex.answer = llm(messages, tools, "none").text
    return ex
