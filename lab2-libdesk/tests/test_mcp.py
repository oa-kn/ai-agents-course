"""Три сервери MCP. Позначки: [stdio] — справжній дочірній процес; [mock] — у тому самому процесі
або з підготовленою відповіддю мережі. Живий Open Library у тестах не викликається."""

import json
import shutil
import socket
import threading
from datetime import date
from pathlib import Path

import anyio
import httpx
import pytest
from mcp import Client

from libdesk import config
from libdesk.editions import compare_editions
from libdesk.mcp_catalog_server import build_server as build_catalog
from libdesk.mcp_clients import (MCPHub, StdioServer, catalog_server_params, filesystem_server_params, fs_entry,
                                 rules_server_params)
from libdesk.mcp_rules_server import build_server as build_rules
from libdesk.results import ToolResult
from libdesk.search_service import build_search_service
from libdesk.tools import ExchangeContext, Session, ToolHost

from .conftest import TODAY


@pytest.fixture(scope="module")
def hub():
    h = MCPHub()
    yield h
    h.close()


@pytest.fixture
def no_models(monkeypatch):
    monkeypatch.setenv("LIBDESK_NO_MODELS", "1")      # дочірній сервер стартує без моделей HF (лише BM25)


# --- власний MCP ---------------------------------------------------------------------------------

def test_rules_stdio_list_and_call_equals_direct(hub, no_models):          # [stdio]
    server = StdioServer(hub, "rules[reader]", rules_server_params("reader"), {"search_rules"}, prefix="mcp")
    try:
        assert server.list_tools()["available"] == ["search_rules"]
        trace = []
        via_mcp = server.call("search_rules", {"query": "на скільки днів видається художня книга"}, trace)
        direct, _ = build_search_service(load_models=False)
        expected = direct.search_fragments("на скільки днів видається художня книга", "reader", date.today())
        assert via_mcp.outcome == "ok" and via_mcp.data == expected
        assert trace[0]["method"] == "tools/call" and trace[0]["server"] == "rules[reader]"
    finally:
        server.close()


def test_rules_reader_sees_no_staff_via_mcp(hub, no_models):                # [stdio]
    reader = StdioServer(hub, "rules[reader]", rules_server_params("reader"), {"search_rules"}, prefix="mcp")
    lib = StdioServer(hub, "rules[librarian]", rules_server_params("librarian"), {"search_rules"}, prefix="mcp")
    try:
        q = {"query": "кратність відшкодування особливо цінних видань"}
        assert not any(c.startswith("staff-") for c in reader.call("search_rules", q).data["retrieved"])
        assert "staff-replacement#valuation" in lib.call("search_rules", q).data["retrieved"]
    finally:
        reader.close()
        lib.close()


def test_unknown_tool_rejected_by_host_before_server(hub):
    server = StdioServer(hub, "rules", rules_server_params("reader"), {"search_rules"}, prefix="mcp")
    result = server.call("delete_everything", {})
    assert (result.outcome, result.error) == ("failed", "tool_not_allowed")
    assert server._client is None                                     # процес навіть не запускали


def test_server_not_started_is_failed_not_empty(hub):
    from mcp import StdioServerParameters
    broken = StdioServer(hub, "broken", lambda: StdioServerParameters(command="no-such-binary-xyz"),
                         {"search_rules"}, prefix="mcp")
    result = broken.call("search_rules", {"query": "строк"})
    assert (result.outcome, result.error) == ("failed", "mcp_unavailable")


def test_role_argument_rejected_before_server(search):
    calls = []

    class Spy:
        def call(self, *a, **k):
            calls.append(a)
            return ToolResult.ok({"fragments": []})

    host = ToolHost(None, None, lambda role: Spy(), None, None)
    ctx = ExchangeContext()
    r = host.execute("search_rules", json.dumps({"query": "строк видачі", "role": "librarian"}),
                     Session("R-1", "reader"), ctx)
    assert r.error == "invalid_arguments" and calls == []


def test_rules_in_process_tools_list(search):                               # [mock] у тому самому процесі
    async def run():
        async with Client(build_rules(search, "reader", today=lambda: TODAY)) as c:
            tools = await c.list_tools()
            assert [t.name for t in tools.tools] == ["search_rules"]
            assert "role" not in tools.tools[0].input_schema["properties"]
    anyio.run(run)


# --- готовий Filesystem MCP ----------------------------------------------------------------------

class FakeFS:                                                               # [mock]
    def __init__(self, files: dict[str, object], allowed=("read_text_file",)):
        self.files, self.allowed, self.calls = files, allowed, []

    def call(self, tool, args, trace=None):
        self.calls.append((tool, args))
        if tool not in self.allowed:
            return ToolResult.failed("tool_not_allowed")
        name = Path(args["path"]).name
        if name not in self.files:
            return ToolResult.failed("fs_tool_error", "ENOENT")
        return ToolResult.ok(self.files[name])


def edition(version, values, doc="loan-policy"):
    return {"document_id": doc, "version": version, "valid_from": f"{version}-09-01", "values": values}


def test_compare_changed_unchanged_added_removed():
    fs = FakeFS({"a.json": edition("2025", {"x": 1, "same": "s", "gone": True}),
                 "b.json": edition("2026", {"x": 2, "same": "s", "new": 5})})
    r = compare_editions(fs, config.EDITIONS_DIR, ("a.json", "b.json"))
    kinds = {c["field"]: c["kind"] for c in r.data["changes"]}
    assert kinds == {"x": "changed", "gone": "removed", "new": "added"}
    assert r.data["unchanged"][0]["field"] == "same"
    assert r.data["changes"][2]["sources"] == ["a.json#values.x", "b.json#values.x"]


def test_compare_wrong_pair_and_missing_file():
    fs = FakeFS({"a.json": edition("2025", {"x": 1}), "c.json": edition("2026", {"x": 1}, doc="other")})
    assert compare_editions(fs, config.EDITIONS_DIR, ("a.json", "c.json")).error == "editions_mismatch"
    assert compare_editions(fs, config.EDITIONS_DIR, ("a.json", "a.json")).error == "editions_mismatch"
    assert compare_editions(fs, config.EDITIONS_DIR, ("a.json", "nope.json")).error == "fs_read_failed"


def test_compare_path_outside_folder_and_forbidden_operation():
    fs = FakeFS({}, allowed=())
    assert compare_editions(fs, config.EDITIONS_DIR, ("../docs/limits.md", "x.json")).error == "path_outside_folder"
    assert compare_editions(fs, config.EDITIONS_DIR).error == "tool_not_allowed"


@pytest.mark.skipif(not fs_entry().exists() or not shutil.which("node"), reason="немає node_modules / node")
def test_filesystem_stdio_real_diff_and_write_forbidden(hub):               # [stdio]
    fs = StdioServer(hub, "filesystem", filesystem_server_params(config.EDITIONS_DIR), {"read_text_file"},
                     prefix="fs", call_timeout=10, start_timeout=30)
    try:
        listing = fs.list_tools()
        assert "write_file" in listing["available"] and listing["allowed"] == ["read_text_file"]
        assert fs.call("write_file", {"path": "x", "content": "y"}).error == "tool_not_allowed"
        trace = []
        r = compare_editions(fs, trace=trace)
        assert r.outcome == "ok"
        changed = {c["field"] for c in r.data["changes"] if c["kind"] == "changed"}
        assert {"high_demand_days", "fiction_science_days"} <= changed
        assert {u["field"] for u in r.data["unchanged"]} == {"textbook_term"}
        assert [t["tool"] for t in trace] == ["read_text_file", "read_text_file"]
        assert fs.call("read_text_file", {"path": "/etc/passwd"}).error == "fs_tool_error"   # поза папкою
    finally:
        fs.close()


# --- MCP зовнішнього сервісу (Open Library) -----------------------------------------------------

OPENLIB_JSON = {"docs": [{"key": "/works/OL123W", "title": "Кобзар", "author_name": ["Тарас Шевченко"],
                          "first_publish_year": 1840}]}


def catalog_call(handler, tool="search_books", args=None):                 # [mock] мережа підготовлена
    http = httpx.Client(transport=httpx.MockTransport(handler))

    async def run():
        async with Client(build_catalog(http=http, base_url="https://openlibrary.test")) as c:
            return await c.call_tool(tool, args or {"query": "Кобзар", "limit": 3})
    return anyio.run(run)


def test_catalog_success_has_source():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=OPENLIB_JSON)
    result = catalog_call(handler)
    data = json.loads(result.content[0].text)
    assert data["items"][0]["source"] == "https://openlibrary.org/works/OL123W"
    assert seen[0].url.params["q"] == "Кобзар"                     # у запиті лише пошуковий рядок


def test_catalog_upstream_timeout_and_unavailable_are_errors():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def down(request):
        raise httpx.ConnectError("refused", request=request)
    r1, r2 = catalog_call(timeout), catalog_call(down)
    assert r1.is_error and "upstream_timeout" in r1.content[0].text
    assert r2.is_error and "upstream_unavailable" in r2.content[0].text


def test_catalog_forbidden_tool_name(hub):
    server = StdioServer(hub, "catalog", catalog_server_params(), {"search_books"}, prefix="external")
    assert server.call("update_book", {}).error == "tool_not_allowed"


def _silent_server():
    """TCP-сервер, що приймає з'єднання й мовчить — для перевищення часу очікування."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    conns = []
    def accept_quietly():
        try:
            for _ in range(3):
                conns.append(sock.accept())
        except OSError:       
            pass

    threading.Thread(target=accept_quietly, daemon=True).start()
    return sock


def test_catalog_stdio_host_timeout(hub):                                   # [stdio]
    sock = _silent_server()
    port = sock.getsockname()[1]
    server = StdioServer(hub, "catalog", catalog_server_params(f"http://127.0.0.1:{port}"), {"search_books"},
                         prefix="external", call_timeout=1.5, start_timeout=30)
    try:
        r = server.call("search_books", {"query": "Кобзар", "limit": 1})
        assert (r.outcome, r.error) == ("failed", "external_timeout")
    finally:
        server.close()
        sock.close()


def test_catalog_stdio_unavailable_mapped_by_host(hub):                     # [stdio]
    server = StdioServer(hub, "catalog", catalog_server_params("http://127.0.0.1:9"), {"search_books"},
                         prefix="external", call_timeout=10, start_timeout=30)
    host = ToolHost(None, None, None, None, server)
    try:
        r = host.execute("search_catalog", '{"query": "Кобзар"}', Session("u", "librarian"), ExchangeContext())
        assert (r.outcome, r.error) == ("failed", "external_unavailable")
    finally:
        server.close()
