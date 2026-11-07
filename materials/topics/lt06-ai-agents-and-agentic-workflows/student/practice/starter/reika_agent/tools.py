"""Інструменти помічника «Рейки»: контракти, три рівні перевірки, реєстр. ГОТОВА частина проєкту.

Пасажира бере застосунок із сесії: у схемах аргументів його немає. Кожен обробник отримує сирий
рядок JSON від моделі й повертає ToolResult — помилку теж як результат, а не виняток.
`prepare_exchange` нічого не обмінює: він формує очікувану дію, яку пасажир підтверджує в інтерфейсі.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from datetime import date as Date          # поле моделі зветься date: тип — під іншим іменем
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import SEARCH_HORIZON_DAYS
from .railway import RailwayBackend, ServiceDown, ServiceTimeout
from .results import Session, ToolResult

Station = Literal["Київ", "Львів", "Одеса"]


class SearchTariffRulesArgs(BaseModel):
    """Шукає правила тарифу «Рейки»: обмін, доплата, повернення, документи. Використовуй для питань
    «чи можна», «скільки коштує», «до якого часу». Не використовуй для пошуку поїздів."""

    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=3, max_length=200, description="Питання пасажира своїми словами")
    top_k: int = Field(ge=1, le=3, description="Скільки правил повернути, від 1 до 3")


class GetMyTicketArgs(BaseModel):
    """Повертає квиток поточного пасажира: поїзд, маршрут, дату, час, ціну, чи вже обмінювався.
    ticket_id має формат T- і чотири цифри, наприклад T-7001."""

    model_config = ConfigDict(extra="forbid")
    ticket_id: str = Field(pattern=r"^T-\d{4}$", description="Номер квитка, наприклад T-7001")


class FindTrainsArgs(BaseModel):
    """Знаходить поїзди між двома станціями на дату з кількістю вільних місць і ціною."""

    model_config = ConfigDict(extra="forbid")
    from_station: Station = Field(description="Станція відправлення")
    to_station: Station = Field(description="Станція призначення")
    date: Date = Field(description="Дата відправлення, YYYY-MM-DD")


class PrepareExchangeArgs(BaseModel):
    """Готує обмін квитка пасажира на інший поїзд того самого маршруту. Обмін НЕ виконується:
    пасажир має підтвердити його в інтерфейсі. Використовуй лише тоді, коли пасажир прямо просить обміняти."""

    model_config = ConfigDict(extra="forbid")
    ticket_id: str = Field(pattern=r"^T-\d{4}$", description="Номер квитка, наприклад T-7001")
    train: str = Field(pattern=r"^\d{1,4}$", description="Номер нового поїзда, наприклад 63")
    date: Date = Field(description="Дата нового поїзда, YYYY-MM-DD")


CONTRACTS: dict[str, type[BaseModel]] = {
    "search_tariff_rules": SearchTariffRulesArgs,
    "get_my_ticket": GetMyTicketArgs,
    "find_trains": FindTrainsArgs,
    "prepare_exchange": PrepareExchangeArgs,
}

Handler = Callable[[str, Session], ToolResult]


def _strip_titles(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {k: _strip_titles(v) for k, v in schema.items() if k != "title"}
    if isinstance(schema, list):
        return [_strip_titles(v) for v in schema]
    return schema


def tool_descriptions() -> list[dict]:
    """Описи інструментів у форматі Chat Completions (OpenAI та OpenRouter однаково), суворий режим."""
    return [{"type": "function", "function": {
        "name": name, "description": " ".join(model.__doc__.split()),
        "parameters": _strip_titles(model.model_json_schema()), "strict": True,
    }} for name, model in CONTRACTS.items()]


def parse(model: type[BaseModel], raw_args: str) -> BaseModel | ToolResult:
    """Рівень 1 — форма: JSON, типи, межі, жодних зайвих полів."""
    try:
        return model.model_validate_json(raw_args or "{}")
    except ValidationError as e:
        details = [{"field": ".".join(map(str, err["loc"])), "problem": err["type"]} for err in e.errors()]
        return ToolResult.failed("invalid_arguments", "Аргументи не відповідають схемі", details=details)


def check_day(day: date, session: Session) -> ToolResult | None:
    """Рівень 2 — значення дати: не в минулому й не далі за горизонт продажу."""
    if day < session.today:
        return ToolResult.failed("invalid_value", "Дата в минулому")
    if day > session.today + timedelta(days=SEARCH_HORIZON_DAYS):
        return ToolResult.failed("invalid_value", f"Продаж відкрито лише на {SEARCH_HORIZON_DAYS} днів наперед")
    return None


@dataclass
class PendingExchange:
    exchange_id: str
    passenger_id: str
    ticket_id: str
    train: str
    date: str
    state: str = "pending"


@dataclass
class PendingExchanges:
    items: dict[str, PendingExchange] = field(default_factory=dict)

    def create(self, passenger_id: str, ticket_id: str, train: str, day: str) -> PendingExchange:
        action = PendingExchange(f"E-{len(self.items) + 1:03d}", passenger_id, ticket_id, train, day)
        self.items[action.exchange_id] = action
        return action


class Toolbox:
    """Реєстр інструментів однієї розмови. Залежності передаються ззовні: тести підставляють свої."""

    def __init__(self, backend: RailwayBackend, pending: PendingExchanges | None = None):
        self.backend = backend
        self.pending = pending or PendingExchanges()
        self.executed: list[str] = []          # журнал виконання функцій застосунку

    def registry(self) -> dict[str, Handler]:
        return {"search_tariff_rules": self.search_tariff_rules, "get_my_ticket": self.get_my_ticket,
                "find_trains": self.find_trains, "prepare_exchange": self.prepare_exchange}

    def _service(self, call: Callable[[], Any]) -> Any | ToolResult:
        """Інтеграційна межа: збій сервісу — результат failed або unknown, а не виняток."""
        try:
            return call()
        except ServiceDown:
            return ToolResult.failed("unavailable", "Сервіс перевізника тимчасово недоступний")
        except ServiceTimeout:
            return ToolResult.unknown("timeout", "Сервіс перевізника не відповів вчасно")

    def search_tariff_rules(self, raw_args: str, session: Session) -> ToolResult:
        args = parse(SearchTariffRulesArgs, raw_args)
        if isinstance(args, ToolResult):
            return args
        self.executed.append("search_tariff_rules")
        found = self.backend.search_rules(args.query, args.top_k)
        return ToolResult.ok(found)

    def _own_ticket(self, ticket_id: str, session: Session) -> dict | ToolResult:
        ticket = self._service(lambda: self.backend.ticket(ticket_id))
        if isinstance(ticket, ToolResult):
            return ticket
        if ticket is None or ticket["passenger_id"] != session.passenger_id:      # рівень 3 — право
            return ToolResult.failed("not_found", "Квиток не знайдено")              # чужий = неіснуючий
        return ticket

    def get_my_ticket(self, raw_args: str, session: Session) -> ToolResult:
        args = parse(GetMyTicketArgs, raw_args)
        if isinstance(args, ToolResult):
            return args
        self.executed.append("get_my_ticket")
        ticket = self._own_ticket(args.ticket_id, session)
        if isinstance(ticket, ToolResult):
            return ticket
        return ToolResult.ok({k: v for k, v in ticket.items() if k != "passenger_id"})

    def find_trains(self, raw_args: str, session: Session) -> ToolResult:
        args = parse(FindTrainsArgs, raw_args)
        if isinstance(args, ToolResult):
            return args
        if args.from_station == args.to_station:                                      # рівень 2 — значення
            return ToolResult.failed("invalid_value", "Станції відправлення й призначення однакові")
        if (bad := check_day(args.date, session)) is not None:
            return bad
        self.executed.append("find_trains")
        trains = self._service(lambda: self.backend.find_trains(args.from_station, args.to_station,
                                                                args.date.isoformat()))
        if isinstance(trains, ToolResult):
            return trains
        return ToolResult.ok([{k: t[k] for k in ("train", "departs", "price_uah", "seats_free")} for t in trains])

    def prepare_exchange(self, raw_args: str, session: Session) -> ToolResult:
        """Нічого не обмінює: перевіряє пропозицію й формує очікувану дію."""
        args = parse(PrepareExchangeArgs, raw_args)
        if isinstance(args, ToolResult):
            return args
        if (bad := check_day(args.date, session)) is not None:
            return bad
        ticket = self._own_ticket(args.ticket_id, session)
        if isinstance(ticket, ToolResult):
            return ticket
        if ticket["exchanged"]:
            return ToolResult.failed("already_exchanged", "Квиток уже обмінювали; обміняти вдруге не можна")
        trains = self._service(lambda: self.backend.find_trains(ticket["from"], ticket["to"], args.date.isoformat()))
        if isinstance(trains, ToolResult):
            return trains
        target = next((t for t in trains if t["train"] == args.train), None)
        if target is None:
            return ToolResult.failed("train_not_found", "Такого поїзда на цьому маршруті в цей день немає")
        if target["seats_free"] == 0:
            return ToolResult.failed("no_seats", "Вільних місць немає")
        action = self.pending.create(session.passenger_id, args.ticket_id, args.train, args.date.isoformat())
        return ToolResult.pending({"exchange_id": action.exchange_id, "ticket_id": args.ticket_id,
                                   "train": args.train, "date": args.date.isoformat(), "departs": target["departs"],
                                   "surcharge_uah": max(0, target["price_uah"] - ticket["price_uah"])})
