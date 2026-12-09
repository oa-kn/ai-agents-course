"""Тема 8, розділи 2–3: журнал перебігу (trace) із кроків (span), вартість і процентилі затримки.

Кожен запит отримує `trace_id`; кожен компонент — вузол графа, виклик моделі, суддя — пише крок журналу
перебігу: `span_id`, батьківський крок, назву, статус, тривалість, token, вартість і версію випуску. За скаргою
так знаходять компонент, а не гадають.

Що записуємо (Huyen, розд. 10): лише дозволені поля (`ALLOWED_ATTRS`), а не все доступне. Сирого prompt,
відповіді моделі, ключів і персональних рядків у кроці немає; значення проходять маскування `redact` теми 7.
Статус і тривалість має кожен крок, зокрема невдалий: виняток позначає крок `error` і йде далі без змін;
пауза LangGraph (interrupt) — це не помилка, крок отримує статус `paused`.

Невідоме — це None, а не 0: якщо провайдер не повернув вартість і в таблиці цін моделі немає, вартість кроку
«невідома», і підсумок запиту теж невідомий, а gate за вартістю дає `incomplete`.

OpenTelemetry, LangSmith, Opik роблять те саме як стандарт і готові платформи; у застосунку їх немає (рішення К1а):
модуль показує, які поля потрібні й чому, без зовнішніх залежностей.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from math import ceil

from .redact import redact_value

try:                                        # пауза графа — не помилка кроку
    from langgraph.errors import GraphInterrupt as _PAUSE
except ImportError:                         # pragma: no cover — модуль працює й без LangGraph
    _PAUSE = ()

Status = str                                # "ok" | "error" | "paused"

# Дозволені поля кроку. Чого тут немає (prompt, messages, answer, args, text…), те не потрапляє в журнал.
ALLOWED_ATTRS = frozenset({
    "node", "model", "tool", "judge", "route", "role", "attempt", "verdict", "decision",
    "agent_status", "approval_result", "outcome", "prompt_tokens", "completion_tokens", "error",
})


def new_trace_id() -> str:
    return "tr-" + uuid.uuid4().hex[:12]


def new_span_id() -> str:
    return "sp-" + uuid.uuid4().hex[:8]


@dataclass
class Span:
    """Один крок журналу перебігу. `tokens`/`cost` = None — не виміряно; `billable` — крок, що коштує грошей."""

    trace_id: str
    span_id: str
    parent_id: str | None
    name: str                               # компонент: route, model, tools, model.call, judge.jev …
    release: str = ""
    status: Status = "ok"
    duration_ms: int | None = None
    tokens: int | None = None
    cost: float | None = None
    billable: bool = False
    attrs: dict = field(default_factory=dict)
    dropped: list[str] = field(default_factory=list)     # назви полів, які не записали (для тестів і пояснення)

    def set(self, **attrs) -> None:
        """Записати дозволені поля (замасковані); None пропускаємо, недозволені — лише назвою в `dropped`."""
        for key, value in attrs.items():
            if value is None:
                continue
            if key not in ALLOWED_ATTRS:
                self.dropped.append(key)
                continue
            self.attrs[key] = redact_value(value)

    def usage(self, prompt_tokens: int | None, completion_tokens: int | None, cost: float | None) -> None:
        """Облік виклику моделі: token з відповіді провайдера (None, якщо їх немає) і вартість із `cost_of`."""
        self.billable = True
        self.set(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
        if prompt_tokens is not None or completion_tokens is not None:
            self.tokens = (prompt_tokens or 0) + (completion_tokens or 0)
        self.cost = cost

    def to_dict(self) -> dict:
        return asdict(self)


_CURRENT: ContextVar["Tracer | None"] = ContextVar("campus_tracer", default=None)


def current() -> "Tracer | None":
    """Збирач кроків поточного запиту; None — телеметрію не ввімкнено (тести теми 7, командний рядок)."""
    return _CURRENT.get()


class Tracer:
    """Збирач кроків одного запиту. Вкладені `span` автоматично отримують батьківський крок."""

    def __init__(self, release: str = "", trace_id: str | None = None,
                 clock: Callable[[], float] = time.perf_counter,
                 on_span: Callable[[Span], None] | None = None):
        self.trace_id = trace_id or new_trace_id()
        self.release = release
        self.clock = clock
        self.on_span = on_span
        self.spans: list[Span] = []
        self._stack: list[Span] = []

    @contextmanager
    def span(self, name: str, **attrs) -> Iterator[Span]:
        parent = self._stack[-1].span_id if self._stack else None
        step = Span(self.trace_id, new_span_id(), parent, name, self.release)
        step.set(**attrs)
        self._stack.append(step)
        started = self.clock()
        try:
            yield step
        except _PAUSE:
            step.status = "paused"
            raise
        except BaseException as exc:
            step.status = "error"
            step.set(error=type(exc).__name__)
            raise
        finally:
            step.duration_ms = round((self.clock() - started) * 1000)
            self._stack.pop()
            self.spans.append(step)
            if self.on_span is not None:
                self.on_span(step)

    @contextmanager
    def activate(self) -> Iterator["Tracer"]:
        """Зробити збирач поточним для коду всередині (вузли графа беруть його через `current()`)."""
        token = _CURRENT.set(self)
        try:
            yield self
        finally:
            _CURRENT.reset(token)

    def summary(self) -> dict:
        return trace_summary(self.spans)


def trace_summary(spans: Sequence[Span]) -> dict:
    """Підсумок запиту: статус, тривалість, token, вартість і невдалі кроки. Невідоме — None, не 0."""
    if not spans:
        return {"trace_id": None, "release": "", "spans": 0, "status": "empty", "duration_ms": None,
                "tokens": None, "cost": None, "failed": []}
    roots = [s for s in spans if s.parent_id is None]
    billable = [s for s in spans if s.billable]
    failed = [s.name for s in spans if s.status == "error"]
    status = "error" if failed else "paused" if any(s.status == "paused" for s in spans) else "ok"
    tokens = None if any(s.tokens is None for s in billable) else sum(s.tokens for s in billable)
    cost = None if any(s.cost is None for s in billable) else round(sum(s.cost for s in billable), 8)
    durations = [s.duration_ms for s in roots]
    return {"trace_id": spans[0].trace_id, "release": spans[0].release, "spans": len(spans), "status": status,
            "duration_ms": None if any(d is None for d in durations) else sum(durations),
            "tokens": tokens, "cost": cost, "failed": failed}


# --- вартість ------------------------------------------------------------------------------------------

Prices = Mapping[str, tuple[float, float]]   # модель → ($ за 1 млн вхідних token, $ за 1 млн вихідних)


def parse_prices(text: str | None) -> dict[str, tuple[float, float]]:
    """Таблиця цін з `.env`: "gpt-6.1-terra=1.25/10; інша-модель=0.4/1.6" ($ за 1 млн token, вхід/вихід)."""
    prices: dict[str, tuple[float, float]] = {}
    for item in (text or "").split(";"):
        if "=" not in item:
            continue
        model, _, rates = item.partition("=")
        prompt_rate, _, completion_rate = rates.partition("/")
        prices[model.strip()] = (float(prompt_rate), float(completion_rate))
    return prices


def cost_of(model: str, prompt_tokens: int | None, completion_tokens: int | None, *,
            usage_cost: float | None = None, prices: Prices | None = None) -> float | None:
    """Вартість виклику, $. Спершу — що повернув провайдер (`usage.cost` в OpenRouter), потім — таблиця цін.

    Якщо немає ні того, ні іншого або невідомі token — повертаємо None («невідомо»), а не 0.
    """
    if usage_cost is not None:
        return float(usage_cost)
    rates = (prices or {}).get(model)
    if rates is None or prompt_tokens is None or completion_tokens is None:
        return None
    return (prompt_tokens * rates[0] + completion_tokens * rates[1]) / 1_000_000


# --- підключення навколо графа (логіка вузлів не змінюється) ------------------------------------------

def traced_node(name: str, fn: Callable[[dict, dict], dict]) -> Callable[[dict, dict], dict]:
    """Вузол графа → той самий вузол у кроці журналу. Без активного збирача — просто виклик `fn`."""

    def node(state, config):                # без анотацій: LangGraph передає config лише без типу або з RunnableConfig
        tracer = current()
        if tracer is None:
            return fn(state, config)
        with tracer.span(name, node=name) as step:
            out = fn(state, config)
            step.set(agent_status=out.get("status"), approval_result=out.get("approval_result") or None)
            return out

    node.__name__ = f"traced_{name}"
    return node


def traced_llm(llm: Callable, model: str | Callable[[], str], prices: Prices | None = None) -> Callable:
    """Функція моделі → та сама функція, що пише крок `model.call` з token і вартістю (без тексту запиту)."""

    def call(messages: list[dict], tools: list[dict], tool_choice: str | dict = "auto"):
        tracer = current()
        if tracer is None:
            return llm(messages, tools, tool_choice)
        name = model() if callable(model) else model
        with tracer.span("model.call", model=name) as step:
            turn = llm(messages, tools, tool_choice)
            prompt, completion = turn.prompt_tokens, turn.completion_tokens
            step.usage(prompt, completion, cost_of(name, prompt, completion,
                                                   usage_cost=getattr(turn, "cost", None), prices=prices))
            return turn

    return call


# --- процентилі й середнє для рішення про випуск -------------------------------------------------------

def latency_p95(seconds: Sequence[float | None]) -> float | None:
    """95-й процентиль затримки (метод найближчого рангу); None — якщо хоча б одна затримка невідома."""
    if not seconds or any(value is None for value in seconds):
        return None
    ordered = sorted(seconds)
    return float(ordered[ceil(0.95 * len(ordered)) - 1])


def mean_cost(costs: Sequence[float | None]) -> float | None:
    """Середня вартість запиту, $; None — якщо вартість хоча б одного запиту невідома."""
    if not costs or any(value is None for value in costs):
        return None
    return sum(costs) / len(costs)
