"""HTTP-вхід для спостереження за справжнім MCP через stdio, без LLM."""

import asyncio
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from mcp import Client, StdioServerParameters
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent
ALLOWED = {"search_items", "get_item"}
app = FastAPI(title="Мій MCP: два інструменти читання")


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


async def exchange(name: str | None = None, arguments: dict | None = None):
    params = StdioServerParameters(
        command=sys.executable, args=[str(ROOT / "server.py")], cwd=str(ROOT),
        env={"PYTHONIOENCODING": "utf-8"},
    )
    try:
        async with asyncio.timeout(15):
            async with Client(params) as client:
                if name is None:
                    listed = await client.list_tools()
                    return {"tools": [tool.model_dump(mode="json") for tool in listed.tools]}
                result = await client.call_tool(name, arguments or {})
                return {
                    "is_error": bool(result.is_error),
                    "data": result.structured_content,
                    "content": [block.model_dump(mode="json") for block in result.content],
                }
    except TimeoutError as exc:
        raise HTTPException(504, "MCP не відповів за 15 секунд") from exc
    except Exception as exc:
        raise HTTPException(503, "Не вдалося виконати обмін MCP; перевірте журнал сервера") from exc


@app.get("/tools")
async def tools():
    return await exchange()


@app.post("/call")
async def call(request: Call):
    if request.name not in ALLOWED:
        raise HTTPException(403, "Host не дозволяє цей інструмент")
    return await exchange(request.name, request.arguments)
