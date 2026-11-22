"""Доказ роботи трьох серверів MCP БЕЗ моделі: tools/list, tools/call і контрольований збій.

    python -m libdesk.mcp_demo            # результат друкується і зберігається в results/mcp_demo.json
"""

import json
from datetime import datetime

from . import config
from .editions import compare_editions
from .mcp_clients import (MCPHub, StdioServer, catalog_server_params, filesystem_server_params,
                          rules_server_params)


def main() -> None:
    hub = MCPHub()
    report: dict = {"started": datetime.now().isoformat(timespec="seconds")}
    servers = []
    try:
        # 1. власний MCP: роль задає host при запуску
        for role in ("reader", "librarian"):
            s = StdioServer(hub, f"libdesk-rules[{role}]", rules_server_params(role), {"search_rules"}, prefix="mcp")
            servers.append(s)
            trace: list = []
            report[f"rules_{role}"] = {
                "tools/list": s.list_tools(),
                "tools/call": s.call("search_rules", {"query": "кратність відшкодування цінних видань"}, trace).to_dict(),
                "trace": trace,
            }
        report["rules_failure"] = StdioServer(
            hub, "rules-bad", lambda: __import__("mcp").StdioServerParameters(command="no-such-python"),
            {"search_rules"}, prefix="mcp").call("search_rules", {"query": "строк"}).to_dict()

        # 2. готовий Filesystem MCP: лише читання з виділеної папки
        fs = StdioServer(hub, "filesystem", filesystem_server_params(config.EDITIONS_DIR), {"read_text_file"},
                         prefix="fs", call_timeout=10, start_timeout=30)
        servers.append(fs)
        trace = []
        report["filesystem"] = {
            "tools/list": fs.list_tools(),
            "compare_editions": compare_editions(fs, trace=trace).to_dict(),
            "trace": trace,
            "forbidden_write": fs.call("write_file", {"path": "x", "content": "y"}).to_dict(),
            "missing_file": compare_editions(fs, pair=("loan-policy-2025.json", "missing.json")).to_dict(),
        }

        # 3. MCP зовнішнього сервісу: живий Open Library і контрольований збій
        cat = StdioServer(hub, "libdesk-catalog", catalog_server_params(), {"search_books"},
                          prefix="external", call_timeout=config.EXTERNAL_TIMEOUT_S, start_timeout=30)
        bad = StdioServer(hub, "libdesk-catalog(down)", catalog_server_params("http://127.0.0.1:9"),
                          {"search_books"}, prefix="external", call_timeout=config.EXTERNAL_TIMEOUT_S, start_timeout=30)
        servers += [cat, bad]
        trace = []
        report["catalog"] = {
            "tools/list": cat.list_tools(),
            "tools/call": cat.call("search_books", {"query": "Тіні забутих предків", "limit": 3}, trace).to_dict(),
            "trace": trace,
            "forbidden_tool": cat.call("delete_book", {}).to_dict(),
            "upstream_down": bad.call("search_books", {"query": "Кобзар", "limit": 1}).to_dict(),
        }
    finally:
        for s in servers:
            s.close()
        hub.close()
    config.RESULTS_DIR.mkdir(exist_ok=True)
    out = config.RESULTS_DIR / "mcp_demo.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nЗбережено: {out}")


if __name__ == "__main__":
    main()
