"""Filesystem MCP: окремий процес, вузька папка, лише читання через host."""
from __future__ import annotations
import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import sys
from fastapi import APIRouter
from fastapi.responses import JSONResponse

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = ROOT / "data" / "mcp-documents"
ALLOWED_TOOLS = frozenset({"list_directory", "read_text_file"})
FILES = ("previous.json", "current.json")


class FilesystemFailure(Exception):
    """Безпечний код помилки без вмісту стороннього процесу."""


def checked_path(folder: Path, filename: str) -> Path:
    if filename not in FILES:
        raise FilesystemFailure("file_not_allowed")
    root = folder.resolve()
    path = (root / filename).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise FilesystemFailure("file_not_allowed")
    if path.stat().st_size > 32768:
        raise FilesystemFailure("file_too_large")
    return path


async def safe_call(client, name: str, arguments: dict):
    # Повторний контроль перед tools/call незалежно від tools/list.
    if name not in ALLOWED_TOOLS:
        raise FilesystemFailure("tool_not_allowed")
    result = await client.call_tool(name, arguments)
    if result.is_error:
        raise FilesystemFailure("tool_error")
    return result


def parse_document(result) -> dict:
    structured = result.structured_content
    raw = structured.get("content") if isinstance(structured, dict) else None
    if raw is None:
        raw = "".join(block.text for block in result.content if getattr(block, "type", None) == "text")
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > 32768:
        raise FilesystemFailure("invalid_document")
    try:
        document = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise FilesystemFailure("invalid_document") from exc
    if (not isinstance(document, dict) or set(document) != {"document_id", "version", "values"}
            or not isinstance(document["document_id"], str) or not isinstance(document["version"], str)
            or not isinstance(document["values"], dict) or not document["values"]
            or any(not isinstance(k, str) or type(v) not in (str, int, float, bool)
                   or isinstance(v, float) and not math.isfinite(v)
                   for k, v in document["values"].items())):
        raise FilesystemFailure("invalid_document")
    return document


def compare_documents(previous: dict, current: dict) -> dict:
    if previous["document_id"] != current["document_id"] or previous["version"] == current["version"]:
        raise FilesystemFailure("incompatible_versions")
    changes = []
    old, new = previous["values"], current["values"]
    for key in sorted(old.keys() | new.keys()):
        if key not in old or key not in new or type(old[key]) is not type(new[key]) or old[key] != new[key]:
            pointer = "/values/" + key.replace("~", "~0").replace("/", "~1")
            changes.append({"field": key, "before": old.get(key), "after": new.get(key),
                            "kind": "added" if key not in old else "removed" if key not in new else "changed",
                            "sources": [{"file": FILES[0], "pointer": pointer},
                                        {"file": FILES[1], "pointer": pointer}]})
    return {"status": "ok", "document_id": current["document_id"],
            "previous_version": previous["version"], "current_version": current["version"],
            "changes": changes, "current_values": new,
            "interpretation": "Порівняно поля навчальних JSON-документів; це не семантичний аналіз довільного тексту."}


def server_parameters():
    from mcp import StdioServerParameters
    entry = ROOT / "node_modules/@modelcontextprotocol/server-filesystem/dist/index.js"
    node = shutil.which("node")
    if not node or not entry.is_file():
        raise FilesystemFailure("server_not_installed")
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP") if key in os.environ}
    return StdioServerParameters(command=node, args=[str(entry), str(DOCUMENTS.resolve())],
                                 cwd=str(ROOT), env=env)


async def inspect_files(*, tools_only: bool = False, trace=None) -> dict:
    from mcp import Client, stdio_client
    params = server_parameters()
    paths = [checked_path(DOCUMENTS, name) for name in FILES]
    async with Client(stdio_client(params, errlog=sys.__stderr__)) as client:
        available = {tool.name for tool in (await client.list_tools()).tools}
        if not ALLOWED_TOOLS <= available:
            raise FilesystemFailure("missing_read_tools")
        listed = {"status": "ok", "allowed": sorted(ALLOWED_TOOLS), "blocked": sorted(available - ALLOWED_TOOLS)}
        if trace:
            trace("mcp.list", "tools/list", listed)
        if tools_only:
            return listed
        await safe_call(client, "list_directory", {"path": str(DOCUMENTS.resolve())})
        documents = []
        for path in paths:
            document = parse_document(await safe_call(client, "read_text_file", {"path": str(path)}))
            documents.append(document)
            if trace:
                trace("mcp.call", f"tools/call: read_text_file ({path.name})", document)
        return compare_documents(*documents)


def make_router() -> APIRouter:
    router = APIRouter(prefix="/files", tags=["Готовий Filesystem MCP"])

    @router.get("/config")
    def config():
        return {"server": "@modelcontextprotocol/server-filesystem@2.1.0", "transport": "stdio",
                "folder": "data/mcp-documents", "files": list(FILES),
                "allowed_tools": sorted(ALLOWED_TOOLS), "requires_api_key": False,
                "note": "Сам сервер підтримує запис; host дозволяє лише два інструменти читання."}

    async def execute(tools_only=False):
        try:
            return await asyncio.wait_for(inspect_files(tools_only=tools_only), timeout=30)
        except NotImplementedError:
            raise
        except FilesystemFailure as exc:
            return JSONResponse(status_code=503, content={"status": "unavailable", "error": str(exc)})
        except Exception:
            return JSONResponse(status_code=503, content={"status": "unavailable", "error": "server_failure"})

    @router.get("/tools")
    async def tools():
        return await execute(True)

    @router.post("/compare")
    async def compare():
        return await execute()

    return router
