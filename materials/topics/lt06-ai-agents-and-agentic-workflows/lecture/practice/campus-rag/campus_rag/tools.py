"""Тема 5, розділи 1–3: контракти інструментів «Кампусу», три рівні перевірки й реєстр.

Один клас Pydantic на інструмент дає і JSON Schema для моделі, і перевірку пропозиції в коді.
Роль і студента бере застосунок із сесії: таких аргументів у схемах немає.
Кожен обробник отримує сирий рядок JSON від моделі й повертає `ToolResult` — помилку теж як результат.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# --- результат інструмента (розділ 3.7): одна форма для всіх ------------------------------

Outcome = Literal["ok", "failed", "unknown", "pending"]


class ToolResult(BaseModel):
    """ok — дані є; failed — дію точно не виконано; unknown — могли виконати або ні;
    pending — дію сформовано, але вона чекає підтвердження користувача (розділ 6)."""

    outcome: Outcome
    data: Any = None
    error: str | None = None
    message: str | None = None
    retry_after_s: int | None = None
    details: list[dict] | None = None

    @classmethod
    def ok(cls, data: Any) -> ToolResult:
        return cls(outcome="ok", data=data)

    @classmethod
    def failed(cls, error: str, message: str = "", **extra) -> ToolResult:
        return cls(outcome="failed", error=error, message=message or None, **extra)

    @classmethod
    def unknown(cls, error: str, message: str) -> ToolResult:
        return cls(outcome="unknown", error=error, message=message)

    @classmethod
    def pending(cls, data: dict) -> ToolResult:
        return cls(outcome="pending", data=data,
                   message="Дію не виконано: вона чекає підтвердження користувача в інтерфейсі")

    def for_model(self) -> str:
        """Рядок, який отримує модель: без порожніх полів і без внутрішніх подробиць."""
        return json.dumps(self.model_dump(exclude_none=True), ensure_ascii=False)


# --- сесія: те, що застосунок знає сам ---------------------------------------------------

@dataclass(frozen=True)
class Session:
    student_id: str
    role: str = "student"


# --- контракти (розділ 1.4–1.5) ---------------------------------------------------------

class SearchRulesArgs(BaseModel):
    """Шукає фрагменти чинних правил у документах НаУОА корпусу «Кампусу». Використовуй для питань про кваліфікаційні
    роботи: строки, перевірку на текстові збіги, подання, допуск і захист. Не використовуй для статусу
    конкретного звернення."""

    model_config = ConfigDict(extra="forbid")            # зайві поля, зокрема role, — помилка форми
    query: str = Field(min_length=3, max_length=300, description="Питання користувача своїми словами")
    top_k: int = Field(ge=1, le=5, description="Скільки фрагментів повернути, від 1 до 5")


class GetStatusArgs(BaseModel):
    """Повертає стан звернення поточного студента до деканату: received, in_review, resolved, rejected.
    Використовуй, коли студент питає про своє звернення. request_id має формат R- і шість цифр,
    наприклад R-004211. Не використовуй для питань про правила."""

    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^R-\d{6}$", description="Номер звернення, наприклад R-004211")


class CreateRequestArgs(BaseModel):
    """Готує нове звернення студента до деканату: topic_change — зміна теми кваліфікаційної роботи,
    recheck — повторне завантаження роботи на перевірку текстових збігів, certificate — довідка.
    Звернення НЕ створюється одразу: користувач має підтвердити тему й текст в інтерфейсі.
    Використовуй лише тоді, коли студент прямо просить подати звернення."""

    model_config = ConfigDict(extra="forbid")
    topic: Literal["topic_change", "recheck", "certificate"] = Field(description="Тип звернення")
    text: str = Field(min_length=10, max_length=1000, description="Текст звернення словами студента")


CONTRACTS: dict[str, type[BaseModel]] = {
    "search_rules": SearchRulesArgs,
    "get_request_status": GetStatusArgs,
    "create_request": CreateRequestArgs,
}


def _strip_titles(schema: Any, field_names: bool = False) -> Any:
    """Прибирає службові «title» Pydantic, але не властивість, яка сама називається title."""
    if isinstance(schema, dict):
        return {k: _strip_titles(v, field_names=(k == "properties" and not field_names))
                for k, v in schema.items() if field_names or not (k == "title" and isinstance(v, str))}
    if isinstance(schema, list):
        return [_strip_titles(v) for v in schema]
    return schema


def tool_descriptions(names: list[str] | None = None, strict: bool = True) -> list[dict]:
    """Описи інструментів у форматі function tool Responses API (OpenAI та OpenRouter однаково)."""
    tools = []
    for name, model in CONTRACTS.items():
        if names is not None and name not in names:
            continue
        tools.append({
            "type": "function",
            "name": name,
            "description": " ".join(model.__doc__.split()),
            "parameters": _strip_titles(model.model_json_schema()),
            "strict": strict,      # суворий режим: усі поля обов'язкові, additionalProperties: false
        })
    return tools


# --- обробники з трьома рівнями перевірки (розділ 1.6) -----------------------------------

Handler = Callable[[str, Session], ToolResult]


def parse(model: type[BaseModel], raw_args: str) -> BaseModel | ToolResult:
    """Рівень 1 — форма: JSON, типи, межі, жодних зайвих полів."""
    try:
        return model.model_validate_json(raw_args)
    except ValidationError as e:
        details = [{"field": ".".join(map(str, err["loc"])), "problem": err["type"]} for err in e.errors()]
        return ToolResult.failed("invalid_arguments", "Аргументи не відповідають схемі", details=details)


class Toolbox:
    """Реєстр інструментів однієї розмови. Залежності передаються ззовні, тож тести підставляють заглушки."""

    def __init__(self, rules, adapter, pending=None):
        self.rules = rules                  # RulesSearch — та сама предметна функція, що й у сервері MCP
        self.adapter = adapter              # RequestsAdapter — інтеграційна межа до сховища звернень
        self.pending = pending              # PendingActions — очікувані дії (розділ 6)
        self.log: list[dict] = []           # журнал виконання функцій застосунку

    def registry(self) -> dict[str, Handler]:
        tools = {"search_rules": self.search_rules, "get_request_status": self.get_request_status}
        if self.pending is not None:
            tools["create_request"] = self.create_request
        return tools

    def search_rules(self, raw_args: str, session: Session) -> ToolResult:
        args = parse(SearchRulesArgs, raw_args)                                   # 1. форма
        if isinstance(args, ToolResult):
            return args
        try:
            found = self.rules.search(args.query, top_k=args.top_k, role=session.role)   # роль — із сесії
        except ValueError as e:                                                  # 2. значення
            return ToolResult.failed("invalid_value", str(e))
        self.log.append({"tool": "search_rules", "args": args.model_dump(), "outcome": "ok"})
        return ToolResult.ok([f.model_dump() for f in found])

    def get_request_status(self, raw_args: str, session: Session) -> ToolResult:
        args = parse(GetStatusArgs, raw_args)                                     # 1. форма
        if isinstance(args, ToolResult):
            return args
        found = self.adapter.find(args.request_id)                                # 2. значення
        self.log.append({"tool": "get_request_status", "args": args.model_dump(), "outcome": found.outcome})
        if found.outcome != "ok":
            return found
        if found.data["student_id"] != session.student_id:                        # 3. право
            return ToolResult.failed("not_found", "Звернення не знайдено")        # не розкриваємо, що запис є
        return ToolResult.ok({"request_id": found.data["request_id"], "status": found.data["status"]})

    def create_request(self, raw_args: str, session: Session) -> ToolResult:
        """Нічого не створює: перевіряє пропозицію й формує очікувану дію (actions.py)."""
        from .actions import propose_create_request

        result = propose_create_request(raw_args, session, self.pending)
        self.log.append({"tool": "create_request", "args": raw_args, "outcome": result.outcome})
        return result
