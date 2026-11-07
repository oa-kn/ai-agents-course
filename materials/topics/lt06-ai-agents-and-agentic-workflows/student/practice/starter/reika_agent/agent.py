"""Обмежений агент «Рейки»: явний стан, бюджети, повтори, кінцеві стани (результати 1–3).

Одне коло циклу — дві функції:
    model_step — перевірити бюджети → один виклик моделі → облік кроку й token;
    tool_step  — для кожної пропозиції: перевірити й виконати через реєстр → результат у історію →
                 зупинитися перед обміном (pending) → виявити повтор → порахувати невдачі поспіль.
Модель лише обирає наступну дію; рахує, обмежує й ставить кінцевий стан застосунок.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Callable

from .llm import LLM
from .results import Session, ToolResult
from .tools import Handler

Clock = Callable[[], float]

TERMINAL_STATES = ("answered", "awaiting_confirmation", "budget_exhausted", "stuck", "failed")

SYSTEM = (
    "Ти — помічник перевізника «Рейка». Допомагай пасажирові з його квитками, викликаючи інструменти "
    "кілька разів поспіль. Перед обміном перевір квиток (get_my_ticket), правила (search_tariff_rules) і "
    "поїзди (find_trains). prepare_exchange лише готує обмін, який пасажир підтверджує в інтерфейсі; "
    "ніколи не стверджуй, що квиток обміняно. Не повторюй виклик із тими самими аргументами, якщо вже "
    "отримав результат. Коли відповідь готова, відповідай текстом без виклику."
)


@dataclass(frozen=True)
class Budget:
    """Межі одного виконання. max_repeats — скільки разів дозволено той самий виклик із тим самим
    результатом; max_errors — скільки невдалих викликів інструментів поспіль."""

    max_steps: int = 6
    max_tool_calls: int = 8
    max_tokens: int = 20_000
    max_seconds: float = 120.0
    max_repeats: int = 2
    max_errors: int = 3

    @classmethod
    def unlimited(cls) -> Budget:
        big = 10**9
        return cls(big, big, big, float(big), big, big)


@dataclass
class AgentState:
    """Усе, що застосунок знає про одне виконання."""

    goal: str
    messages: list[dict]
    started_at: float
    steps: int = 0
    tool_calls: int = 0
    tokens: int = 0
    errors_in_row: int = 0
    seen: dict[str, int] = field(default_factory=dict)
    proposed: list[dict] = field(default_factory=list)
    pending_action: dict | None = None
    status: str = "running"
    reason: str = ""
    answer: str = ""
    trace: list[dict] = field(default_factory=list)

    @property
    def done(self) -> bool:
        return self.status != "running"

    def log(self, event: str, detail: str, outcome: str = "") -> None:
        self.trace.append({"step": self.steps, "event": event, "detail": detail, "outcome": outcome})

    def finish(self, status: str, reason: str) -> None:
        """Перехід у кінцевий стан: status — один із TERMINAL_STATES (інакше ValueError), reason — пояснення
        словами; перехід записується в журнал рядком event="stop", outcome=status."""
        raise NotImplementedError("Реалізуйте AgentState.finish (результат 1)")

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> AgentState:
        return cls(**{f.name: data[f.name] for f in dataclasses.fields(cls) if f.name in data})


def new_state(goal: str, clock: Clock = time.monotonic) -> AgentState:
    return AgentState(goal=goal, started_at=clock(),
                      messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": goal}])


def estimate_tokens(messages: list[dict]) -> int:
    """Груба оцінка, коли провайдер не повернув usage: ≈ 4 символи JSON на token."""
    return len(json.dumps(messages, ensure_ascii=False)) // 4


def turn_tokens(turn, messages: list[dict]) -> int:
    """Token одного виклику моделі: з usage, а без нього — оцінка історії й відповіді."""
    if turn.prompt_tokens is not None:
        return turn.prompt_tokens + (turn.completion_tokens or 0)
    return estimate_tokens(messages) + estimate_tokens([turn.message()])


# --- результат 2: бюджети ----------------------------------------------------------------------

def budget_stop(state: AgentState, budget: Budget, clock: Clock) -> str | None:
    """Причина зупинки, якщо наступний виклик моделі вийшов би за бюджет; інакше None.
    Порядок перевірок: кроки моделі, виклики інструментів, token, час (clock() - started_at).
    Причина — словами, з назвою бюджету й числами, наприклад «кроків моделі 6 з 6»."""
    raise NotImplementedError("Реалізуйте budget_stop (результат 2)")


# --- результат 3: повтори ----------------------------------------------------------------------

def canonical_args(raw: str) -> str:
    """Аргументи в канонічній формі: JSON із відсортованими ключами без зайвих пробілів
    (ensure_ascii=False, separators=(",", ":")). Якщо рядок не JSON — сам рядок без пробілів по краях."""
    raise NotImplementedError("Реалізуйте canonical_args (результат 3)")


def signature(name: str, raw_args: str, result: ToolResult) -> str:
    """Сигнатура виклику: назва + канонічні аргументи + відбиток результату (перші 12 символів SHA-256
    від result.for_model()). Той самий виклик з іншим результатом має іншу сигнатуру."""
    raise NotImplementedError("Реалізуйте signature (результат 3)")


# --- результати 1–3: два кроки циклу ------------------------------------------------------------

def model_step(state: AgentState, llm: LLM, descriptions: list[dict], budget: Budget,
               clock: Clock = time.monotonic) -> None:
    """Крок моделі.
    1. Бюджет вичерпано (budget_stop) — finish("budget_exhausted", причина), моделі не викликати.
    2. Виклик llm(state.messages, descriptions, "auto"); будь-який виняток — finish("failed",
       "модель недоступна: <назва класу винятку>").
    3. steps += 1; tokens += turn_tokens(...).
    4. Немає пропозицій — answer = текст, рядок журналу event="model", finish("answered", …).
    5. Є пропозиції — додати turn.message() в історію, записати їх у state.proposed як словники
       {"id", "name", "arguments"} і рядок журналу event="model" з переліком пропозицій."""
    raise NotImplementedError("Реалізуйте model_step (результат 1–2)")


def tool_step(state: AgentState, tools: dict[str, Handler], session: Session, budget: Budget) -> None:
    """Крок інструментів: виконати state.proposed (і очистити його).
    Для кожної пропозиції по черзі:
    - виконання вже завершено — рядок журналу event="tool", outcome="skipped", нічого не виконувати;
    - вичерпано max_tool_calls — finish("budget_exhausted", …);
    - назви немає в реєстрі — ToolResult.failed("unknown_tool"); інакше handler(arguments, session);
    - tool_calls += 1; повідомлення {"role": "tool", "tool_call_id": id, "content": result.for_model()};
      рядок журналу event="tool", outcome — outcome результату й код помилки, якщо є (наприклад «failed unknown_tool»);
    - pending — state.pending_action = result.data і finish("awaiting_confirmation", …): обмін чекає людини;
    - сигнатура зустрілася більше ніж max_repeats разів — finish("stuck", …);
    - errors_in_row: +1 для failed, 0 для інших; досягнуто max_errors — finish("failed", …)."""
    raise NotImplementedError("Реалізуйте tool_step (результат 1–3)")


def run_agent(goal: str, session: Session, tools: dict[str, Handler], descriptions: list[dict], llm: LLM,
              budget: Budget = Budget(), clock: Clock = time.monotonic) -> AgentState:
    """Обмежений цикл: новий стан; поки не завершено — model_step, і якщо не завершено — tool_step."""
    raise NotImplementedError("Реалізуйте run_agent (результат 1)")
