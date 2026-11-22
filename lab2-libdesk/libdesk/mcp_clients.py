"""Клієнти MCP усередині host.

Host тримає перелік дозволених інструментів кожного сервера, перевіряє назву перед КОЖНИМ tools/call,
обмежує час і перетворює відповідь сервера на ToolResult. Сервер не бачить моделі, ключа LLM,
історії розмови й ролі з аргументів.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import anyio
from anyio.from_thread import start_blocking_portal
from mcp import Client, StdioServerParameters

from . import config
from .results import ToolResult


class MCPHub:
    """Один фоновий цикл подій для всіх клієнтів MCP; синхронний код host викликає його через portal."""

    def __init__(self):
        self._portal_cm = start_blocking_portal()
        self.portal = self._portal_cm.__enter__()

    def close(self):
        try:
            self._portal_cm.__exit__(None, None, None)
        except Exception:
            pass


class StdioServer:
    def __init__(self, hub: MCPHub, name: str, params: Callable[[], StdioServerParameters],
                 allowed: set[str], *, prefix: str, call_timeout: float = config.MCP_CALL_TIMEOUT_S,
                 start_timeout: float = config.MCP_START_TIMEOUT_S):
        self.hub = hub
        self.name = name
        self.params = params
        self.allowed = set(allowed)       # рішення host для цього сценарію
        self.prefix = prefix              # mcp | fs | external — префікс кодів помилок
        self.call_timeout = call_timeout
        self.start_timeout = start_timeout
        self._lock = threading.Lock()
        self._cm = None
        self._client: Client | None = None
        self.available: set[str] = set()  # що сервер уміє (tools/list)

    # --- життєвий цикл ---
    def _connect(self) -> None:
        cm = self.hub.portal.wrap_async_context_manager(
            Client(self.params(), read_timeout_seconds=self.start_timeout))
        self._client = cm.__enter__()      # запуск дочірнього процесу й узгодження протоколу
        self._cm = cm
        listed = self.hub.portal.call(self._client.list_tools)
        self.available = {t.name for t in listed.tools}

    def close(self) -> None:
        cm, self._cm, self._client = self._cm, None, None
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass

    def list_tools(self) -> dict:
        with self._lock:
            if self._client is None:
                self._connect()
            return {"server": self.name, "available": sorted(self.available),
                    "allowed": sorted(self.allowed & self.available)}

    # --- виклик ---
    async def _acall(self, tool: str, args: dict):
        with anyio.fail_after(self.call_timeout):
            return await self._client.call_tool(tool, args)

    def call(self, tool: str, args: dict, trace: list | None = None) -> ToolResult:
        started = time.perf_counter()
        result = self._call(tool, args)
        if trace is not None:
            trace.append({"layer": "mcp", "server": self.name, "method": "tools/call", "tool": tool,
                          "arguments": args, "outcome": result.outcome, "error": result.error,
                          "ms": round((time.perf_counter() - started) * 1000)})
        return result

    def _call(self, tool: str, args: dict) -> ToolResult:
        if tool not in self.allowed:                       # перевірка безпосередньо перед викликом
            return ToolResult.failed("tool_not_allowed", f"{self.name}: {tool} не дозволено host")
        with self._lock:
            if self._client is None:
                try:
                    self._connect()
                except Exception as e:
                    self.close()
                    return ToolResult.failed(f"{self.prefix}_unavailable",
                                             f"Сервер {self.name} не запустився: {type(e).__name__}")
            if tool not in self.available:
                return ToolResult.failed("tool_not_available", f"{self.name} не надає {tool}")
            try:
                called = self.hub.portal.call(self._acall, tool, args)
            except TimeoutError:
                self.close()
                return ToolResult.failed(f"{self.prefix}_timeout", f"{self.name}: перевищено час очікування")
            except Exception as e:
                self.close()
                return ToolResult.failed(f"{self.prefix}_unavailable", f"{self.name}: {type(e).__name__}")
        text = "\n".join(getattr(c, "text", "") for c in called.content)
        if called.is_error:
            return ToolResult.failed(f"{self.prefix}_tool_error", text[:500])
        try:
            return ToolResult.ok(json.loads(text))
        except json.JSONDecodeError:
            return ToolResult.ok(text)


# --- фабрики параметрів запуску ----------------------------------------------------------------

def rules_server_params(role: str) -> Callable[[], StdioServerParameters]:
    """Власний сервер довідки. Роль задає host змінною середовища дочірнього процесу."""
    def make():
        env = {**os.environ, "LIBDESK_ROLE": role, "PYTHONUNBUFFERED": "1"}
        return StdioServerParameters(command=sys.executable, args=["-m", "libdesk.mcp_rules_server"],
                                     env=env, cwd=str(config.ROOT))
    return make


def fs_entry() -> Path:
    return config.ROOT / "node_modules" / "@modelcontextprotocol" / "server-filesystem" / "dist" / "index.js"


def filesystem_server_params(folder: Path) -> Callable[[], StdioServerParameters]:
    """Готовий Filesystem MCP 2.1.0 з однією виділеною папкою (не корінь репозиторію)."""
    def make():
        node = shutil.which("node") or "node"
        return StdioServerParameters(command=node, args=[str(fs_entry()), str(folder.resolve())])
    return make


def catalog_server_params(base_url: str | None = None) -> Callable[[], StdioServerParameters]:
    """Власний невеликий адаптер над Open Library (окремий сервер, не той, що дає довідку)."""
    def make():
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        if base_url:
            env["LIBDESK_CATALOG_URL"] = base_url
        return StdioServerParameters(command=sys.executable, args=["-m", "libdesk.mcp_catalog_server"],
                                     env=env, cwd=str(config.ROOT))
    return make
