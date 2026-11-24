"""Надсилає всі запити mcp.http до HTTP-входу; кожен виконує справжній stdio-обмін."""

import asyncio
import argparse
import json
from pathlib import Path

import httpx

from api import app


async def main(url: str | None = None):
    source = (Path(__file__).parent / "requests/mcp.http").read_text(encoding="utf-8")
    count = 0
    transport = None if url else httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=url or "http://test", timeout=20) as client:
        for section in source.split("###")[1:]:
            lines = section.strip().splitlines()
            title = lines[0]
            method, url = lines[1].split()
            payload = next((json.loads(line) for line in lines[2:] if line.startswith("{")), None)
            response = await client.request(method, url.replace("{{base}}", ""), json=payload)
            expected_status = 403 if "HTTP 403" in title else 200
            assert response.status_code == expected_status, (title, response.status_code, response.text)
            body = response.json()
            if method == "GET":
                tools = {tool["name"]: tool for tool in body["tools"]}
                assert set(tools) == {"search_items", "get_item"}, tools
                for tool in tools.values():
                    assert tool["description"] and tool["input_schema"]["properties"], tool
            elif expected_status == 200:
                assert body["is_error"] == ("is_error true" in title), (title, body)
                text = json.dumps(body, ensure_ascii=False)
                if payload["arguments"] == {"query": "пошта"}:
                    assert "G-01" in text and "G-03" in text and "G-02" not in text, body
                if payload["arguments"] == {"item_id": "G-01"}:
                    assert "Космічна пошта" in text, body
                if payload["arguments"] == {"query": "океан"}:
                    assert not any(game in text for game in ("G-01", "G-02", "G-03")), body
                if payload["arguments"] == {"item_id": "G-99"}:
                    assert "not_found" in text, body
            count += 1
            print(f"OK: {title}")
    print(f"Виконано {count} з {count} HTTP-запитів через справжній MCP stdio")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Адреса вже запущеного HTTP-сервісу; без параметра — вхід у процесі")
    asyncio.run(main(parser.parse_args().url))
