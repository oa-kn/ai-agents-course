"""Результат 4: сервер MCP над тими самими функціями і host, що перевіряє пропозиції перед сервером.

Більшість тестів з'єднується з сервером у тому самому процесі (`Client(server)`), останній — через
stdio з підпроцесом, як це робить host. Тести використовують результати 1 і 2.
"""

import anyio
import pytest

from lapka_tools.llm import ScriptedLLM, ToolCall, ToolTurn, proposal
from lapka_tools.mcp_host import answer_via_mcp, call, connect, describe, execute_call, server_params
from lapka_tools.mcp_server import build_server
from lapka_tools.results import login
from lapka_tools.tools import tool_descriptions

SHARED = ("type", "format", "pattern", "minLength", "maxLength", "minimum", "maximum")


@pytest.fixture
def server(toolbox, olena):
    return build_server(toolbox, olena)


def data_of(result):
    sc = result.structured_content or {}
    return sc.get("result", sc)


def test_read_only_tools_with_contract_descriptions(server):
    info = anyio.run(describe, server)
    tools = {t["name"]: t for t in info["tools"]}
    assert set(tools) == {"search_services", "find_free_slots", "get_appointment"}
    contract = {t["name"]: t for t in tool_descriptions()}
    for name, tool in tools.items():
        assert tool["description"] == contract[name]["description"], f"{name}: опис має йти з контракту"


def test_schema_matches_contract(server):
    """Обмеження в сигнатурах сервера — копія контракту; тест ловить розбіжність, щойно вона з'явиться."""
    info = anyio.run(describe, server)
    contract = {t["name"]: t["parameters"]["properties"] for t in tool_descriptions()}
    for tool in info["tools"]:
        props = tool["input_schema"]["properties"]
        assert set(props) == set(contract[tool["name"]]), tool["name"]
        for field, schema in props.items():
            for key in SHARED:
                assert schema.get(key) == contract[tool["name"]][field].get(key), f"{tool['name']}.{field}.{key}"


def test_same_result_as_direct_call(server, catalog):
    r = anyio.run(call, server, "search_services", {"query": "щеплення для кота", "max_results": 3})
    assert not r.is_error
    assert [s["service_id"] for s in data_of(r)] == [s.service_id for s in catalog.search("щеплення для кота", 3)]


def test_owner_comes_from_launch_config(toolbox, olena, andrii):
    as_olena = anyio.run(call, build_server(toolbox, olena), "get_appointment", {"appointment_id": "AP-1042"})
    as_andrii = anyio.run(call, build_server(toolbox, andrii), "get_appointment", {"appointment_id": "AP-1042"})
    assert as_olena.is_error and "not_found" in as_olena.content[0].text
    assert not as_andrii.is_error and data_of(as_andrii)["pet"] == "папуга Кеша"


def test_owner_argument_never_widens_access(server):
    r = anyio.run(call, server, "get_appointment", {"appointment_id": "AP-1042", "owner_id": "O-302"})
    text = " ".join(getattr(b, "text", "") for b in r.content) + str(r.structured_content)
    assert "Кеша" not in text and "O-302" not in text        # поле або відхилено, або проігноровано


def test_value_errors_are_visible(server):
    r = anyio.run(call, server, "find_free_slots", {"service_id": "vacc-cat", "day": "2026-11-01"})
    assert r.is_error and "invalid_value" in r.content[0].text


def test_calendar_outage_is_an_error_not_empty(server, backend):
    backend.fail_next("unavailable", "GET", "/v1/slots", times=5)
    r = anyio.run(call, server, "find_free_slots", {"service_id": "vacc-cat", "day": "2026-11-04"})
    assert r.is_error and "unavailable" in r.content[0].text


def test_host_checks_before_server(server):
    async def run(c):
        async with connect(server) as client:
            return await execute_call(client, c)

    hidden = anyio.run(run, ToolCall("c1", "get_appointment", '{"appointment_id": "AP-1041"}'))
    broken = anyio.run(run, ToolCall("c2", "search_services", '{"query": "чип"'))
    good = anyio.run(run, ToolCall("c3", "search_services", '{"query": "чипування", "max_results": 1}'))
    assert hidden[1] is True and "недоступний" in hidden[0]
    assert broken == ("Аргументи не є JSON", True)
    assert good[1] is False and "microchip" in good[0]


def test_host_shows_only_allowed_tools(server):
    llm = ScriptedLLM([proposal("m1", "search_services", '{"query": "чипування", "max_results": 1}'),
                       ToolTurn(text="Чипування коштує 600 грн.")])
    ex = anyio.run(answer_via_mcp, "Скільки коштує чипування?", server, llm)
    shown = sorted(t["name"] for t in llm.requests[0]["tools"])
    assert shown == ["find_free_slots", "search_services"]
    assert ex.results[0][0] == "m1" and ex.results[0][1]["is_error"] is False
    assert llm.requests[-1]["tool_choice"] == "none" and ex.answer.startswith("Чипування")
    last = llm.requests[-1]["messages"][-1]
    assert last["type"] == "function_call_output" and last["call_id"] == "m1", "результат повертається з тим самим call_id"


def test_stdio_subprocess():
    info = anyio.run(describe, server_params("O-301"))
    assert {"search_services", "find_free_slots", "get_appointment"} <= {t["name"] for t in info["tools"]}
    r = anyio.run(call, server_params("O-302"), "get_appointment", {"appointment_id": "AP-1042"})
    assert not r.is_error and data_of(r)["pet"] == "папуга Кеша"
    assert login("O-301").owner_id == "O-301"
