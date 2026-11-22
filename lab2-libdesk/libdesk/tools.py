"""Реєстр інструментів host: контракти (Pydantic, strict), три рівні перевірки, виконавці.

Модель бачить лише описи function tool з цього реєстру й не знає, що за частиною з них стоїть MCP.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Callable

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from . import config
from .actions import Actions
from .corpus import ROLE_AUDIENCES
from .editions import compare_editions
from .loans import LoanIn, RuleError, Store
from .results import ToolResult
from .search_service import sanitize


@dataclass
class Session:
    user: str
    role: str


# --- контракти (форма) ---------------------------------------------------------------------------

class SearchRulesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=3, max_length=300, description="Питання про правила своїми словами")


class ListLoansArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader_id: Annotated[str, StringConstraints(pattern=r"^(R-\d{4})?$")] = Field(
        description="Читацький номер R-1234 або порожній рядок — усі доступні видачі")


class CompareEditionsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchCatalogArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=100, description="Назва книги або автор")


def strict_schema(model: type[BaseModel]) -> dict:
    """JSON Schema для суворого режиму: без title, усі поля обов'язкові, additionalProperties: false."""
    schema = model.model_json_schema()

    def clean(node):
        """node — схема (не словник властивостей): службові title/default прибираємо лише тут."""
        if isinstance(node, list):
            for v in node:
                clean(v)
            return node
        if not isinstance(node, dict):
            return node
        node.pop("title", None)
        node.pop("default", None)
        if node.get("type") == "object":
            props = node.setdefault("properties", {})
            for prop_schema in props.values():          # назви полів (напр. "title") не чіпаємо
                clean(prop_schema)
            node["additionalProperties"] = False
            node["required"] = list(props)
        for key, value in node.items():
            if key != "properties":
                clean(value)
        return node

    return clean(schema)


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[..., ToolResult]
    executor: str                     # хто виконує після перевірок host
    roles: frozenset[str] = frozenset({"reader", "librarian"})

    def description_for_model(self) -> dict:
        return {"type": "function", "name": self.name, "description": self.description,
                "parameters": strict_schema(self.args_model), "strict": True}


@dataclass
class ExchangeContext:
    """Те, що host збирає за один обмін: фрагменти для перевірки цитат, очікувані дії, слід."""
    fragments: dict[str, str] = field(default_factory=dict)
    pending: list[dict] = field(default_factory=list)
    trace: list[dict] = field(default_factory=list)


class ToolHost:
    def __init__(self, store: Store, actions: Actions, rules_server: Callable[[str], Any],
                 fs_server: Any, catalog_server: Any, editions_dir: Path = config.EDITIONS_DIR):
        self.store = store
        self.actions = actions
        self.rules_server = rules_server      # role -> клієнт власного MCP (роль задається при запуску)
        self.fs_server = fs_server
        self.catalog_server = catalog_server
        self.editions_dir = editions_dir
        self.registry: dict[str, ToolSpec] = {s.name: s for s in [
            ToolSpec("search_rules",
                     "Шукає фрагменти ЧИННИХ правил бібліотеки: строки видачі, ліміти примірників, втрата книг, "
                     "читальний зал, заборгованість, квиток. Повертає фрагменти з chunk_id для цитування. "
                     "Не використовуй для перегляду видач чи пошуку книг у каталозі.",
                     SearchRulesArgs, self._search_rules, "mcp:libdesk-rules"),
            ToolSpec("list_loans",
                     "Показує наявні видачі книг сервісу. reader_id — номер читача R-1234 або порожній рядок.",
                     ListLoansArgs, self._list_loans, "host"),
            ToolSpec("propose_loan",
                     "ГОТУЄ (не виконує) видачу книги читачу. Сервіс сам розрахує строк повернення за чинними "
                     "правилами. Запис з'явиться лише після підтвердження людиною в інтерфейсі.",
                     LoanIn, self._propose_loan, "host", frozenset({"librarian"})),
            ToolSpec("compare_editions",
                     "Порівнює дві редакції правил видачі (2025 і 2026): що змінилося, що додано, що лишилося "
                     "сталим. Аргументів немає — які редакції читати, знає сервіс.",
                     CompareEditionsArgs, self._compare_editions, "host via mcp:filesystem"),
            ToolSpec("search_catalog",
                     "Шукає книгу в ЗОВНІШНЬОМУ публічному каталозі Open Library (автор, рік, посилання). "
                     "Це не правила бібліотеки і не наявність у нашому фонді.",
                     SearchCatalogArgs, self._search_catalog, "mcp:libdesk-catalog"),
        ]}

    def descriptions(self, role: str) -> list[dict]:
        """Дозволена підмножина: інструменти, на які в ролі немає права, моделі не показуємо."""
        return [s.description_for_model() for s in self.registry.values() if role in s.roles]

    # --- головний вхід: назва лише з реєстру → форма → (право, значення в обробнику) → виконання ---
    def execute(self, name: str, raw_args: str, session: Session, ctx: ExchangeContext) -> ToolResult:
        started = time.perf_counter()
        spec = self.registry.get(name)
        if spec is None:
            result = ToolResult.failed("unknown_tool", f"Інструмента {name} немає")
        else:
            try:
                args = spec.args_model.model_validate_json(raw_args or "{}")
            except ValidationError as e:
                errors = [{"field": ".".join(map(str, err["loc"])), "problem": err["type"]} for err in e.errors()]
                result = ToolResult.failed("invalid_arguments", "Аргументи не відповідають контракту", errors)
            else:
                if session.role not in spec.roles:                       # право
                    result = ToolResult.failed("forbidden", "Немає права на цей інструмент")
                else:
                    try:
                        result = spec.handler(args, session, ctx)
                    except Exception as e:   # збій обробника — теж результат, розмова триває
                        result = ToolResult.failed("tool_error", type(e).__name__)
        ctx.trace.append({"layer": "host", "tool": name, "executor": spec.executor if spec else None,
                          "outcome": result.outcome, "error": result.error,
                          "ms": round((time.perf_counter() - started) * 1000)})
        return result

    # --- обробники ---
    def _search_rules(self, args: SearchRulesArgs, s: Session, ctx: ExchangeContext) -> ToolResult:
        if s.role not in ROLE_AUDIENCES:
            return ToolResult.ok({"fragments": [], "retrieved": []})    # невідома роль не бачить нічого
        result = self.rules_server(s.role).call("search_rules", {"query": args.query}, ctx.trace)
        if result.outcome == "ok" and isinstance(result.data, dict):
            for f in result.data.get("fragments", []):
                ctx.fragments[f["chunk_id"]] = f["text"]
        return result

    def _list_loans(self, args: ListLoansArgs, s: Session, ctx: ExchangeContext) -> ToolResult:
        if s.role == "librarian":
            return ToolResult.ok({"loans": self.store.list_loans(args.reader_id or None)})
        # читач бачить лише власні видачі; чужий номер — така сама відповідь, як порожній список
        if args.reader_id and args.reader_id != s.user:
            return ToolResult.ok({"loans": []})
        return ToolResult.ok({"loans": self.store.list_loans(s.user)})

    def _propose_loan(self, args: LoanIn, s: Session, ctx: ExchangeContext) -> ToolResult:
        try:
            action = self.actions.propose(args, s.user, s.role)           # право + значення
        except RuleError as e:
            return ToolResult.failed(e.code, e.message, {"source": e.source} if e.source else None)
        ctx.pending.append(action)
        return ToolResult("pending", {k: action[k] for k in ("action_id", "fingerprint", "expires_at", "state", "record")})

    def _compare_editions(self, args: CompareEditionsArgs, s: Session, ctx: ExchangeContext) -> ToolResult:
        return compare_editions(self.fs_server, self.editions_dir, trace=ctx.trace)

    def _search_catalog(self, args: SearchCatalogArgs, s: Session, ctx: ExchangeContext) -> ToolResult:
        result = self.catalog_server.call("search_books", {"query": args.query, "limit": 5}, ctx.trace)
        if result.outcome != "ok":
            msg = result.message or ""
            if result.error == "external_tool_error" and "upstream_timeout" in msg:
                return ToolResult.failed("external_timeout", "Open Library не відповів вчасно")
            if result.error == "external_tool_error" and "upstream_" in msg:
                return ToolResult.failed("external_unavailable", "Open Library недоступний")
            return result
        data = result.data if isinstance(result.data, dict) else {}
        items = [{**i, "title": sanitize("x\n" + i.get("title", "")).partition("\n")[2]}   # текст ззовні — дані
                 for i in data.get("items", []) if i.get("source")]                       # без джерела не беремо
        return ToolResult.ok({"external": True, "service": data.get("service", "openlibrary.org"), "items": items})


def short_args(raw: str) -> Any:
    try:
        return json.loads(raw)
    except Exception:
        return raw
