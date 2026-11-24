"""З'єднання MCP між репліками: один активний процес із фіксованою роллю.

Клієнт і його async context manager живуть в одному завданні окремого потоку.
Черга передає йому обміни; сам протокол, функції й перевірки залишаються незмінними.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import Future
from queue import Empty, Queue
from threading import Lock, Thread
import sys

import anyio

from .mcp_client import connect


class MCPConversationConnection:
    def __init__(self, params):
        self.params = params
        self.jobs = Queue()
        self.ready = Future()
        self.active = None
        self.loop = None
        self.task = None
        self.closed = False
        self.thread = Thread(target=self._run, name="campus-mcp", daemon=True)
        self.thread.start()

    def _run(self):
        factory = getattr(asyncio, "ProactorEventLoop", None) if sys.platform == "win32" else None
        try:
            asyncio.run(self._serve(), loop_factory=factory)
        except BaseException as exc:
            if not self.ready.done():
                self.ready.set_exception(exc)
            if self.active is not None and not self.active.done():
                self.active.set_exception(RuntimeError("З'єднання MCP завершилося"))
            while True:
                try:
                    job = self.jobs.get_nowait()
                except Empty:
                    break
                if job is not None and not job[2].done():
                    job[2].set_exception(RuntimeError("З'єднання MCP завершилося"))

    async def _serve(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        async with connect(self.params) as client:
            self.ready.set_result(True)
            while (job := await anyio.to_thread.run_sync(self.jobs.get, abandon_on_cancel=True)) is not None:
                function, arguments, result = job
                self.active = result
                try:
                    value = await function(client, *arguments)
                except Exception as exc:
                    result.set_exception(exc)
                except BaseException:
                    result.set_exception(RuntimeError("З'єднання MCP завершилося"))
                    raise
                else:
                    result.set_result(value)
                finally:
                    self.active = None

    def call(self, function, *arguments):
        self.ready.result(timeout=90)
        if self.closed or not self.thread.is_alive():
            raise RuntimeError("З'єднання MCP закрите")
        result = Future()
        self.jobs.put((function, arguments, result))
        return result.result(timeout=120)

    def close(self):
        self.closed = True
        self.jobs.put(None)
        self.thread.join(timeout=5)
        if self.thread.is_alive() and self.loop is not None and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.task.cancel)
            self.thread.join(timeout=5)


_connections: dict[tuple, MCPConversationConnection] = {}
_lock = Lock()


def connection(key: tuple, params) -> tuple[MCPConversationConnection, bool]:
    with _lock:
        existing = _connections.get(key)
        if existing is not None and not existing.closed and existing.thread.is_alive():
            return existing, True
        # Виклики координує tools_api._mcp_lock. Після зміни ролі закриваємо
        # попередній процес до запуску нового, щоб не дублювати важкі моделі.
        for previous in _connections.values():
            previous.close()
        _connections.clear()
        current = MCPConversationConnection(params)
        _connections[key] = current
        return current, False


def close_connections():
    with _lock:
        current = list(_connections.values())
        _connections.clear()
    for client in current:
        client.close()
