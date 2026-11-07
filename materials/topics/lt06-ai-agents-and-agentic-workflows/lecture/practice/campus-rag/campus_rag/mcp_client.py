"""Тема 5, розділи 5.4–5.5: host із клієнтом MCP — запуск сервера, перелік інструментів, виклик.

`Client(stdio_client(params))` — та сама форма, що в лекції: запускає сервер дочірнім процесом і
узгоджує версію протоколу; вихід із `async with` від'єднується й завершує процес. `stdio_client`
викликаємо явно, щоб передати потік для журналу сервера (errlog). У тестах замість параметрів
передають об'єкт сервера — `Client(server)` з'єднується в тому самому процесі, без підпроцесу.
"""

from __future__ import annotations

import json
import os
import sys

from mcp import Client, StdioServerParameters, stdio_client

from .config import ROOT
from .llm import ToolTurn, tool_result_item
from .tool_calling import LLM, SYSTEM, Exchange

ALLOWED_TOOLS = {"search_rules"}          # рішення host: що з переліку сервера показати моделі


def server_params(role: str = "student", stub: bool = False, rerank: bool = True,
                  command: str | None = None) -> StdioServerParameters:
    """Налаштування запуску сервера. Сервер отримує лише безпечні змінні середовища (PATH, HOME…)
    плюс перелічені тут; ключі моделей йому не потрібні й не передаються."""
    env = {"CAMPUS_ROLE": role, "PYTHONIOENCODING": "utf-8"}
    if stub:
        env["CAMPUS_EMBEDDER"] = "hash"
    if not rerank:
        env["CAMPUS_NO_RERANK"] = "1"
    for name in ("HF_HOME", "HF_TOKEN", "HF_HUB_OFFLINE"):     # кеш і доступ до моделей, якщо задано
        if os.getenv(name):
            env[name] = os.environ[name]
    return StdioServerParameters(command=command or sys.executable, args=["-m", "campus_rag.mcp_server"],
                                 env=env, cwd=str(ROOT))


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
    strict не вмикаємо: схему написав автор сервера, і вона може не відповідати вимогам суворого режиму."""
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


async def read(server, uri: str) -> str:
    async with connect(server) as client:
        result = await client.read_resource(uri)
        return "\n".join(getattr(c, "text", "") for c in result.contents)


async def read_or_error(server, uri: str) -> dict:
    """Як read, але відмову сервера (наприклад, «документ не знайдено») повертає як дані.
    Помилка запуску сервера чи з'єднання виникає поза блоком try і лишається винятком."""
    async with connect(server) as client:
        try:
            result = await client.read_resource(uri)
        except Exception as e:                          # відповідь сервера з помилкою
            return {"error": f"{type(e).__name__}: {e}"}
        return {"text": "\n".join(getattr(c, "text", "") for c in result.contents)}


async def prompt(server, name: str, arguments: dict) -> list[dict]:
    """Шаблон prompt із сервера: повідомлення, які host покаже користувачу для вибору."""
    async with connect(server) as client:
        result = await client.get_prompt(name, arguments)
        return [{"role": m.role, "text": getattr(m.content, "text", "")} for m in result.messages]


async def answer_via_mcp(question: str, server, llm: LLM) -> Exchange:
    """Цикл розділу 2, у якому змінилися два рядки: звідки перелік інструментів і хто виконує виклик."""
    ex = Exchange(question)
    async with connect(server) as client:                                        # запуск і узгодження версії
        listed = await client.list_tools()
        tools = [to_provider_tool(t.name, t.description, t.input_schema)
                 for t in listed.tools if t.name in ALLOWED_TOOLS]               # host вирішує, що показати

        history = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
        turn: ToolTurn = llm(history, tools, "auto")
        ex.proposals = list(turn.tool_calls)
        if not turn.tool_calls:
            ex.answer = turn.text
            return ex
        history.extend(turn.items())
        for c in turn.tool_calls:
            if c.name not in ALLOWED_TOOLS:                                          # не показували — не виконуємо
                text, is_error = f"Інструмент {c.name} недоступний", True
            else:
                try:
                    args = json.loads(c.arguments or "{}")
                except json.JSONDecodeError:
                    text, is_error = "Аргументи не є JSON", True
                else:
                    result = await client.call_tool(c.name, args)                    # виконує сервер
                    text, is_error = result_text(result), result.is_error
            ex.results.append((c.id, {"is_error": is_error, "text": text}))
            history.append(tool_result_item(c.id, json.dumps({"is_error": is_error, "content": text},
                                                             ensure_ascii=False)))
        ex.answer = llm(history, tools, "none").text
    return ex
