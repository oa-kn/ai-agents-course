"""Результат 1: контракти інструментів «Лапки», три рівні перевірки й реєстр.

Один клас Pydantic на інструмент дає і JSON Schema для моделі, і перевірку пропозиції в коді.
Власника й список його тварин бере застосунок із сесії: таких аргументів у схемах немає.
Кожен обробник отримує сирий рядок JSON від моделі й повертає `ToolResult` — помилку теж як результат.

Обробник = `parse` (рівень 1, форма) + `run_*` (рівні 2–3, значення і право, потім виконання).
Сервер MCP (mcp_server.py) викликає ті самі `run_*`, тож правила не дублюються.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .booking import PendingActions
from .catalog import Catalog
from .clinic_api import slot_day
from .clinic_client import ClinicClient
from .config import BOOKING_HORIZON_DAYS
from .results import Session, ToolResult

SERVICE_ID = r"^[a-z]+(-[a-z]+)*$"


# --- контракти -----------------------------------------------------------------------------

class SearchServicesArgs(BaseModel):
    """Шукає послуги ветклініки «Лапка» в прайсі: ціну, тривалість, для яких тварин, чи можна записатися
    онлайн. Використовуй для питань «скільки коштує», «що входить», «чи робите». Не використовуй для
    вільного часу чи запису: для цього є find_free_slots і book_appointment."""

    model_config = ConfigDict(extra="forbid")            # зайві поля, зокрема owner_id, — помилка форми
    query: str = Field(min_length=3, max_length=200, description="Що шукає власник, своїми словами")
    max_results: int = Field(ge=1, le=5, description="Скільки послуг повернути, від 1 до 5")


class GetAppointmentArgs(BaseModel):
    """Повертає один запис поточного власника на прийом: тварину, послугу, час і стан (booked, cancelled).
    Використовуй, коли власник питає про конкретний запис. appointment_id має формат AP- і чотири цифри,
    наприклад AP-1041. Не використовуй для пошуку вільного часу."""

    model_config = ConfigDict(extra="forbid")
    # TODO (результат 1): поле appointment_id — рядок формату AP- і чотири цифри (pattern), з описом для моделі.


class FindFreeSlotsArgs(BaseModel):
    """Показує вільні вікна для послуги на один день у календарі клініки. Використовуй перед записом,
    коли власник називає послугу й день. service_id береться з результату search_services
    (наприклад vacc-cat). Нічого не бронює."""

    model_config = ConfigDict(extra="forbid")
    # TODO (результат 1): поля service_id (pattern SERVICE_ID, не довше 40 символів) і day (тип date),
    # обидва з описом для моделі.


class BookAppointmentArgs(BaseModel):
    """Готує запис тварини поточного власника на прийом у конкретне вільне вікно. Запис НЕ створюється
    одразу: власник має підтвердити час, послугу й тварину в інтерфейсі. Використовуй лише тоді, коли
    власник прямо просить записати, а slot_id взято з find_free_slots."""

    model_config = ConfigDict(extra="forbid")
    # TODO (результат 1): поля slot_id (SL-, 8 цифр дати, дефіс, 4 цифри часу), service_id (як у FindFreeSlotsArgs),
    # pet_id (P- і 2–4 цифри) і note (рядок до 300 символів; порожній, якщо примітки немає). Власника тут немає.


CONTRACTS: dict[str, type[BaseModel]] = {
    "search_services": SearchServicesArgs,
    "get_appointment": GetAppointmentArgs,
    "find_free_slots": FindFreeSlotsArgs,
    "book_appointment": BookAppointmentArgs,
}


def _strip_titles(schema: Any, field_names: bool = False) -> Any:
    """Прибирає службові «title» Pydantic, але не властивість, яка сама називається title."""
    if isinstance(schema, dict):
        return {k: _strip_titles(v, field_names=(k == "properties" and not field_names))
                for k, v in schema.items() if field_names or not (k == "title" and isinstance(v, str))}
    if isinstance(schema, list):
        return [_strip_titles(v) for v in schema]
    return schema


def tool_descriptions(names: list[str] | None = None) -> list[dict]:
    """Описи інструментів у форматі function tool Responses API (OpenAI та OpenRouter однаково): плаский
    об'єкт type, name, description, parameters, strict — без вкладеного "function"."""
    tools = []
    for name, model in CONTRACTS.items():
        if names is not None and name not in names:
            continue
        tools.append({
            "type": "function",
            "name": name,
            "description": " ".join((model.__doc__ or "").split()),
            "parameters": _strip_titles(model.model_json_schema()),
            "strict": True,          # суворий режим: усі поля обов'язкові, additionalProperties: false
        })
    return tools


# --- три рівні перевірки -------------------------------------------------------------------

Handler = Callable[[str, Session], ToolResult]


def parse(model: type[BaseModel], raw_args: str) -> BaseModel | ToolResult:
    """Рівень 1 — форма. Розберіть сирий рядок JSON моделі класом контракту (model_validate_json).
    Будь-яка помилка — не виняток, а ToolResult.failed("invalid_arguments", …) з details: список
    {"field": …, "problem": …} для кожної помилки, щоб модель бачила, що виправити.
    """
    raise NotImplementedError("Реалізуйте parse (результат 1)")


def check_day(day: date, session: Session) -> ToolResult | None:
    """Рівень 2 — значення дня: онлайн-запис можливий з наступного дня після session.today і не далі,
    ніж на BOOKING_HORIZON_DAYS днів. Інакше — ToolResult.failed("invalid_value", пояснення); якщо все гаразд — None.
    """
    raise NotImplementedError("Реалізуйте check_day (результат 1)")


class Toolbox:
    """Інструменти однієї розмови. Залежності передаються ззовні, тож тести підставляють свої."""

    def __init__(self, catalog: Catalog, clinic: ClinicClient, pending: PendingActions | None = None):
        self.catalog = catalog
        self.clinic = clinic
        self.pending = pending or PendingActions()
        self.executed: list[str] = []          # журнал: що справді дійшло до прайсу чи календаря

    def registry(self) -> dict[str, Handler]:
        """Реєстр інструментів: лише перелічені назви, без пошуку функцій за довільним рядком."""
        return {name: (lambda raw, session, name=name: self.handle(name, raw, session)) for name in CONTRACTS}

    def handle(self, name: str, raw_args: str, session: Session) -> ToolResult:
        args = parse(CONTRACTS[name], raw_args)                                  # 1. форма
        if isinstance(args, ToolResult):
            return args
        return self.run(name, args, session)

    def run(self, name: str, args: BaseModel, session: Session) -> ToolResult:
        """Рівні 2–3 і виконання для вже розібраних аргументів. Сюди ж приходить сервер MCP."""
        runners = {"search_services": self.run_search_services, "get_appointment": self.run_get_appointment,
                   "find_free_slots": self.run_find_free_slots, "book_appointment": self.run_book_appointment}
        return runners[name](args, session)

    def run_search_services(self, args: SearchServicesArgs, session: Session) -> ToolResult:
        """Запит після прибирання пробілів коротший за 3 символи — failed("invalid_value"). Інакше:
        допишіть "search_services" у self.executed, знайдіть послуги self.catalog.search(...) і поверніть
        ok зі списком s.public() (без службових ключових слів).
        """
        raise NotImplementedError("Реалізуйте run_search_services (результат 1)")

    def run_get_appointment(self, args: GetAppointmentArgs, session: Session) -> ToolResult:
        """Запис бере self.clinic.appointment(id) (адаптер, результат 2); допишіть "get_appointment" у executed.
        Рівень 3 — право: запис іншого власника має виглядати так само, як неіснуючий (failed "not_found"),
        щоб відповідь не розкривала, що такий запис є. Поверніть ok з полями appointment_id, pet, service_id,
        starts_at, status, note — без owner_id. Інші невдачі адаптера (unavailable тощо) поверніть як є.
        """
        raise NotImplementedError("Реалізуйте run_get_appointment (результат 1)")

    def run_find_free_slots(self, args: FindFreeSlotsArgs, session: Session) -> ToolResult:
        """Рівень 2 — значення ДО звернення до календаря: послуга є в прайсі (інакше "unknown_service"),
        на неї можна записатися онлайн (інакше "not_bookable_online"), день проходить check_day.
        Потім допишіть "find_free_slots" у executed і поверніть результат self.clinic.free_slots(...).
        """
        raise NotImplementedError("Реалізуйте run_find_free_slots (результат 1)")

    def run_book_appointment(self, args: BookAppointmentArgs, session: Session) -> ToolResult:
        """Результат 3: перевірте послугу (як у run_find_free_slots), день вікна (slot_day + check_day) і право:
        pet_id має бути серед session.pets (інакше failed "pet_not_found"). Запис НЕ створюйте: сформуйте
        очікувану дію self.pending.create(args.model_dump(), session) і поверніть ToolResult.pending з
        action_id, slot_id, назвою послуги, ім'ям тварини й приміткою. "book_appointment" у executed не пишіть.
        """
        raise NotImplementedError("Реалізуйте run_book_appointment (результат 3)")
