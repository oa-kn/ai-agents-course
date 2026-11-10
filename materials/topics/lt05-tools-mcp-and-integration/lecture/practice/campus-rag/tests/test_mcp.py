"""Тема 5, розділ 5: сервер MCP — вузькі тести адаптера. Якість пошуку перевіряють тести теми 4.

Більшість тестів з'єднується з сервером у тому самому процесі (`Client(server)`), один — через stdio
з підпроцесом на заглушках, як це робить host.
"""

import anyio
import pytest
from mcp import Client

from campus_rag.mcp_client import answer_via_mcp, describe, server_params
from campus_rag.mcp_server import build_server
from campus_rag.llm import ToolCall, ToolTurn
from campus_rag.rules import RulesSearch

COMMISSION_Q = "Що кафедра перевіряє в остаточному PDF?"


@pytest.fixture(scope="module")
def searcher(index, reranker):
    return RulesSearch(index, reranker)


def ids(result) -> list[str]:
    return [f["chunk_id"] for f in (result.structured_content or {}).get("result", [])]


async def _call(server, name, args):
    async with Client(server, raise_exceptions=True) as client:
        return await client.call_tool(name, args)


def test_schema_comes_from_type_hints(searcher):
    info = anyio.run(describe, build_server(searcher, "student"))
    tool = {t["name"]: t for t in info["tools"]}["search_rules"]
    props = tool["input_schema"]["properties"]
    assert props["query"]["minLength"] == 3 and props["query"]["maxLength"] == 300
    assert props["top_k"]["maximum"] == 5
    assert "role" not in props
    assert "Не використовуй для статусу" in tool["description"]
    assert info["resources"] == ["campus://docs/{doc_id}"] and info["prompts"] == ["ask_about_rule"]


def test_same_result_as_direct_call(searcher):
    direct = [f.chunk_id for f in searcher.search("Коли подати остаточний примірник роботи на кафедру?", top_k=3, role="student")]
    r = anyio.run(_call, build_server(searcher, "student"), "search_rules",
                  {"query": "Коли подати остаточний примірник роботи на кафедру?", "top_k": 3})
    assert not r.is_error and ids(r) == direct


def test_role_comes_from_launch_config(searcher):
    student = anyio.run(_call, build_server(searcher, "student"), "search_rules", {"query": COMMISSION_Q, "top_k": 5})
    staff = anyio.run(_call, build_server(searcher, "staff"), "search_rules", {"query": COMMISSION_Q, "top_k": 5})
    assert not any(i.startswith("staff-theses-memo") for i in ids(student))
    assert any(i.startswith("staff-theses-memo") for i in ids(staff))


def test_role_argument_never_widens_access(searcher):
    r = anyio.run(_call, build_server(searcher, "student"), "search_rules",
                  {"query": COMMISSION_Q, "top_k": 5, "role": "staff"})
    assert not any(i.startswith("staff-theses-memo") for i in ids(r))     # або is_error, або поле проігноровано


def test_tool_error_is_visible_to_model(searcher):
    r = anyio.run(_call, build_server(searcher, "student"), "search_rules", {"query": "ab", "top_k": 3})
    assert r.is_error


def test_staff_document_is_not_a_student_resource(searcher):
    async def read(uri):
        async with Client(build_server(searcher, "student")) as client:
            return await client.read_resource(uri)

    text = anyio.run(read, "campus://docs/thesis-regulation-v2").contents[0].text
    assert "Остаточне подання" in text
    with pytest.raises(Exception):
        anyio.run(read, "campus://docs/staff-theses-memo")


def test_host_shows_only_allowed_tools_and_server_executes(searcher):
    seen = {}

    def llm(messages, tools, choice):
        seen.setdefault("tools", [t["name"] for t in tools])
        if choice == "none":
            return ToolTurn("Відповідь за фрагментами", [])
        return ToolTurn("", [ToolCall("c1", "search_rules", '{"query": "строк подання роботи", "top_k": 2}')])

    ex = anyio.run(answer_via_mcp, "Коли подати остаточний примірник роботи на кафедру?", build_server(searcher, "student"), llm)
    assert seen["tools"] == ["search_rules"]
    assert ex.results[0][1]["is_error"] is False and "chunk_id" in ex.results[0][1]["text"]


def test_stdio_subprocess_on_stubs():
    info = anyio.run(describe, server_params(stub=True, rerank=False))
    assert [t["name"] for t in info["tools"]] == ["search_rules"]
