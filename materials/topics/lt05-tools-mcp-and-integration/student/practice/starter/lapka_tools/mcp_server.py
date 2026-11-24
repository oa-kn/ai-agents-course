"""Готова інтеграція (не завдання): сервер MCP «Лапки» — ще один адаптер навколо тих самих функцій інструментів.

Запуск як підпроцес (так робить host через stdio):
    python -m lapka_tools.mcp_server
Налаштування запуску (змінні середовища, які задає host, а не модель):
    LAPKA_OWNER_ID=O-301      власник, від імені якого працює сервер

Сервер надає лише читання: прайс, вільні вікна, власні записи. Запис на прийом лишається в host,
бо потребує підтвердження власника в інтерфейсі host (booking.py).
stdout належить протоколу: журнал пишемо лише в stderr через logging, жодного print.
"""

import contextlib
import logging
import os
import sys
from datetime import date
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, ValidationError

from .catalog import Catalog
from .clinic_api import ClinicBackend
from .clinic_client import ClinicClient, make_http
from .results import Session, ToolResult, login
from .tools import (SERVICE_ID, FindFreeSlotsArgs, GetAppointmentArgs, SearchServicesArgs, Toolbox)

log = logging.getLogger("lapka.mcp")


class ServiceOut(BaseModel):
    service_id: str
    title: str
    species: list[str]
    price_uah: int
    duration_min: int
    bookable_online: bool
    description: str


class SlotOut(BaseModel):
    slot_id: str
    starts_at: str
    vet: str


class AppointmentOut(BaseModel):
    appointment_id: str
    pet: str
    service_id: str
    starts_at: str
    status: str
    note: str


def describe_tool(contract: type[BaseModel]) -> str:
    """Опис для моделі — той самий текст, що в контракті tools.py, а не його копія."""
    return " ".join((contract.__doc__ or "").split())


def contract(model: type[BaseModel], **values) -> BaseModel:
    """Аргументи протоколу → той самий клас контракту, що й у прямому виклику."""
    try:
        return model(**values)
    except ValidationError as e:
        raise ToolError(f"invalid_arguments: {e.errors()[0]['msg']}") from e


def unwrap(result: ToolResult) -> Any:
    """ok → дані; failed / unknown → помилка інструмента, яку модель бачить як is_error."""
    if result.outcome == "ok":
        return result.data
    raise ToolError(f"{result.error}: {result.message or ''}".strip())


def build_server(toolbox: Toolbox, session: Session) -> MCPServer:
    mcp = MCPServer("lapka", instructions="Прайс і календар ветклініки «Лапка» (навчальні дані).")

    @mcp.tool(description=describe_tool(SearchServicesArgs))
    def search_services(
        query: Annotated[str, Field(min_length=3, max_length=200, description="Що шукає власник, своїми словами")],
        max_results: Annotated[int, Field(ge=1, le=5, description="Скільки послуг повернути, від 1 до 5")] = 3,
    ) -> list[ServiceOut]:
        log.info("search_services query_len=%d owner=%s", len(query), session.owner_id)
        args = contract(SearchServicesArgs, query=query, max_results=max_results)
        return [ServiceOut(**d) for d in unwrap(toolbox.run("search_services", args, session))]

    @mcp.tool(description=describe_tool(FindFreeSlotsArgs))
    def find_free_slots(
        service_id: Annotated[str, Field(pattern=SERVICE_ID, max_length=40, description="Ідентифікатор послуги, наприклад vacc-cat")],
        day: Annotated[date, Field(description="День у форматі YYYY-MM-DD")],
    ) -> list[SlotOut]:
        log.info("find_free_slots service=%s day=%s owner=%s", service_id, day, session.owner_id)
        args = contract(FindFreeSlotsArgs, service_id=service_id, day=day)
        return [SlotOut(**d) for d in unwrap(toolbox.run("find_free_slots", args, session))]

    @mcp.tool(description=describe_tool(GetAppointmentArgs))
    def get_appointment(
        appointment_id: Annotated[str, Field(pattern=r"^AP-\d{4}$", description="Номер запису, наприклад AP-1041")],
    ) -> AppointmentOut:
        log.info("get_appointment owner=%s", session.owner_id)       # номер запису в журнал не пишемо
        args = contract(GetAppointmentArgs, appointment_id=appointment_id)
        return AppointmentOut(**unwrap(toolbox.run("get_appointment", args, session)))

    return mcp


def build_default() -> MCPServer:
    """Сервер для запуску підпроцесом: власник — з налаштувань запуску, календар — навчальна імітація."""
    owner_id = os.environ.get("LAPKA_OWNER_ID", "O-301")
    session = login(owner_id)
    backend = ClinicBackend()
    toolbox = Toolbox(Catalog(), ClinicClient(make_http(backend.transport())))
    log.info("запуск: власник=%s", owner_id)
    return build_server(toolbox, session)


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[сервер MCP] %(message)s")
    with contextlib.redirect_stdout(sys.stderr):      # випадковий print під час підготовки не зіпсує протокол
        server = build_default()
    log.info("готовий, транспорт stdio")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
