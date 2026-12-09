"""Тема 6: обмежений агент «Кампусу» власним кодом — явний стан, ліміти, повтори, кінцеві стани.

Цикл агента — це обмін попередньої теми, повторений у циклі:
    поки виконання не завершено:
        model_step  — перевірити ліміт → один виклик моделі → облік кроку й token
        tool_step   — перевірити й виконати запропоновані виклики → результати в історію → виявити повтори
Модель лише обирає наступну дію. Рахує кроки, перевіряє ліміти, виявляє повтори й ставить кінцевий
стан застосунок.

`llm` — функція (messages, tools, tool_choice) → ToolTurn: у практиці llm.chat_tools, у тестах — заглушка.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Callable

from .llm import ToolCall, ToolTurn, tool_result_item
from .redact import redact_value
from .tools import Handler, Session, ToolResult

LLM = Callable[[list[dict], list[dict], str | dict], ToolTurn]
Clock = Callable[[], float]

# П'ять кінцевих станів (розділ 4 лекції). Поки виконання триває, статус — "running".
TERMINAL_STATES = ("answered", "awaiting_confirmation", "budget_exhausted", "stuck", "failed")

AGENT_SYSTEM = (
    "Ти — агент довідки «Кампус» для студентів. Ти можеш викликати інструменти кілька разів поспіль, "
    "щоб виконати прохання студента. Перед поданням нового звернення перевір власні звернення студента "
    "(list_my_requests) і правило в документах НаУОА (search_rules). Звернення не створюється одразу: "
    "create_request лише готує дію, яку студент має підтвердити в інтерфейсі. Ніколи не стверджуй, що дію "
    "виконано, якщо результат інструмента цього не підтверджує. Не повторюй виклик із тими самими "
    "аргументами, якщо вже отримав результат. Коли відповідь готова, відповідай текстом без виклику."
)


# --- ліміт -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Budget:
    """Межі одного виконання. max_repeats — скільки разів дозволено той самий виклик із тим самим
    результатом (наступний повтор → stuck); max_errors — скільки невдалих викликів поспіль (→ failed)."""

    max_steps: int = 6                 # викликів моделі
    max_tool_calls: int = 8            # виконаних викликів інструментів
    max_tokens: int = 20_000           # token усіх викликів моделі (usage; без нього — оцінка)
    max_seconds: float = 120.0         # час від старту виконання
    max_repeats: int = 2
    max_errors: int = 3

    @classmethod
    def unlimited(cls) -> Budget:
        """«Без ліміту» для демонстрації збою: межі настільки великі, що не спрацьовують."""
        big = 10**9
        return cls(max_steps=big, max_tool_calls=big, max_tokens=big, max_seconds=float(big),
                   max_repeats=big, max_errors=big)


# --- явний стан ---------------------------------------------------------------------------

@dataclass
class AgentState:
    """Усе, що застосунок знає про одне виконання. Змінюється лише функціями model_step і tool_step."""

    goal: str
    messages: list[dict]               # історія для моделі: частина стану, яку бачить модель
    started_at: float
    steps: int = 0                     # викликів моделі
    tool_calls: int = 0                # виконаних викликів інструментів
    tokens: int = 0
    errors_in_row: int = 0
    seen: dict[str, int] = field(default_factory=dict)         # сигнатура → скільки разів
    proposed: list[dict] = field(default_factory=list)         # виклики, які модель щойно запропонувала
    pending_action: dict | None = None                         # дія запису, що чекає людини
    status: str = "running"
    reason: str = ""
    answer: str = ""
    trace: list[dict] = field(default_factory=list)            # журнал перебігу: рядок на кожну подію

    @property
    def done(self) -> bool:
        return self.status != "running"

    def log(self, event: str, detail: str, outcome: str = "", *, input_data: dict | None = None,
            output_data: dict | None = None, duration_ms: int | None = None) -> None:
        row = {"крок": self.steps, "подія": event, "деталі": detail, "результат": outcome}
        if input_data is not None:
            row.update(input=input_data, output=output_data, duration_ms=duration_ms)
        self.trace.append(redact_value(row))

    def finish(self, status: str, reason: str) -> None:
        """Перехід у кінцевий стан записується в журнал; після нього кроків більше немає."""
        if status not in TERMINAL_STATES:
            raise ValueError(f"Невідомий кінцевий стан: {status}")
        self.status, self.reason = status, reason
        self.log("стоп", reason, status)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> AgentState:
        return cls(**{f.name: data[f.name] for f in dataclasses.fields(cls) if f.name in data})


def new_state(goal: str, clock: Clock = time.monotonic, system: str = AGENT_SYSTEM,
              history: list[dict] | None = None) -> AgentState:
    return AgentState(goal=goal, started_at=clock(),
                      messages=[{"role": "system", "content": system},
                                *(dict(item) for item in history or []),
                                {"role": "user", "content": goal}])


# --- ліміти, token, сигнатури ---------------------------------------------------------------

def estimate_tokens(messages: list[dict]) -> int:
    """Груба оцінка, коли провайдер не повернув usage: ≈ 4 символи JSON на token."""
    return len(json.dumps(messages, ensure_ascii=False)) // 4


def turn_tokens(turn: ToolTurn, messages: list[dict]) -> int:
    if turn.prompt_tokens is not None:
        return turn.prompt_tokens + (turn.completion_tokens or 0)
    return estimate_tokens(messages) + estimate_tokens(turn.items())


def budget_stop(state: AgentState, budget: Budget, clock: Clock) -> str | None:
    """Причина зупинки, якщо наступний виклик моделі вийшов би за ліміт; інакше None."""
    if state.steps >= budget.max_steps:
        return f"кроків моделі {state.steps} з {budget.max_steps}"
    if state.tool_calls >= budget.max_tool_calls:
        return f"викликів інструментів {state.tool_calls} з {budget.max_tool_calls}"
    if state.tokens >= budget.max_tokens:
        return f"token {state.tokens} з {budget.max_tokens}"
    elapsed = clock() - state.started_at
    if elapsed >= budget.max_seconds:
        return f"час {elapsed:.0f} с з {budget.max_seconds:.0f} с"
    return None


def canonical_args(raw: str) -> str:
    """Ті самі аргументи в іншому порядку чи з іншими пробілами дають той самий рядок."""
    try:
        return json.dumps(json.loads(raw or "{}"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except json.JSONDecodeError:
        return raw.strip()


def signature(name: str, raw_args: str, result: ToolResult) -> str:
    """Назва + канонічні аргументи + відбиток результату. Повтор після unknown має інший результат."""
    digest = hashlib.sha256(result.for_model().encode("utf-8")).hexdigest()[:12]
    return f"{name}|{canonical_args(raw_args)}|{digest}"


# --- два кроки циклу ------------------------------------------------------------------------

def tool_log_input(call: dict) -> dict:
    """Структура аргументів для вебчату. Значення беремо лише з полів із закритим набором або числовим діапазоном."""
    data = {"tool": call["name"]}
    try:
        args = json.loads(call["arguments"])
    except json.JSONDecodeError:
        return {**data, "arguments": "invalid_json"}
    if not isinstance(args, dict):
        return {**data, "arguments": "not_object"}
    allowed = ("query", "top_k", "request_id", "topic", "text", "to")
    data["fields"] = [key for key in allowed if key in args]
    data["other_fields"] = len(args) - len(data["fields"])
    if type(args.get("top_k")) is int and 1 <= args["top_k"] <= 5:
        data["top_k"] = args["top_k"]
    if args.get("topic") in ("topic_change", "recheck", "certificate"):
        data["topic"] = args["topic"]
    return data


def model_step(state: AgentState, llm: LLM, descriptions: list[dict], budget: Budget,
               clock: Clock = time.monotonic) -> None:
    """Ліміт → один виклик моделі → облік. Відповідь текстом завершує виконання станом answered."""
    if (why := budget_stop(state, budget, clock)) is not None:
        state.finish("budget_exhausted", why)
        return
    model_input = {"tools": [tool["name"] for tool in descriptions], "tool_choice": "auto",
                   "messages": len(state.messages)}
    started = time.monotonic()
    try:
        turn = llm(state.messages, descriptions, "auto")
    except Exception as err:                                   # провайдер недоступний, ліміт запитів тощо
        state.log("модель", "модель недоступна", "failed", input_data=model_input,
                  output_data={"error": type(err).__name__},
                  duration_ms=round((time.monotonic() - started) * 1000))
        state.finish("failed", f"модель недоступна: {type(err).__name__}")
        return
    duration_ms = round((time.monotonic() - started) * 1000)
    state.steps += 1
    state.tokens += turn_tokens(turn, state.messages)
    if not turn.tool_calls:
        state.answer = turn.text
        state.log("модель", "відповідь текстом", input_data=model_input,
                  output_data={"type": "text", "characters": len(turn.text or "")}, duration_ms=duration_ms)
        state.finish("answered", "модель відповіла без виклику інструмента")
        return
    state.messages.extend(turn.items())                        # зберігаємо порядок елементів Responses API
    state.proposed = [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in turn.tool_calls]
    state.log("модель", "пропозиція: " + ", ".join(c.name for c in turn.tool_calls), input_data=model_input,
              output_data={"tool_calls": [tool_log_input(call) for call in state.proposed]}, duration_ms=duration_ms)


def skip(state: AgentState, call: dict, why: str) -> None:
    """Невиконаний виклик теж отримує результат у історії: кожна пропозиція моделі має пару
    «виклик → результат», тож історію можна передати моделі знову (відновлення в наступній темі)."""
    state.messages.append(tool_result_item(call["id"], json.dumps(
        {"outcome": "skipped", "error": "not_executed", "message": why}, ensure_ascii=False)))
    state.log("інструмент", f"{call['name']}: не виконано — {why}", "пропущено",
              input_data=tool_log_input(call), output_data={"outcome": "skipped", "error": "not_executed"})


def tool_step(state: AgentState, tools: dict[str, Handler], session: Session, budget: Budget) -> None:
    """Кожен запропонований виклик: ліміт → перевірка й виконання застосунком → результат у історію."""
    calls, state.proposed = state.proposed, []
    for call in calls:
        if state.done:                                          # зупинилися посеред пропозицій
            skip(state, call, "виконання вже завершено")
            continue
        if state.tool_calls >= budget.max_tool_calls:
            state.finish("budget_exhausted", f"викликів інструментів {state.tool_calls} з {budget.max_tool_calls}")
            skip(state, call, "ліміт викликів інструментів вичерпано")
            continue
        handler = tools.get(call["name"])
        started = time.monotonic()
        if handler is None:                                     # модель вигадала інструмент
            result = ToolResult.failed("unknown_tool", f"Інструмента {call['name']} немає в реєстрі")
        else:
            result = handler(call["arguments"], session)        # три рівні перевірки — в обробнику
        state.tool_calls += 1
        state.messages.append(tool_result_item(call["id"], result.for_model()))
        output = {"outcome": result.outcome, "error": result.error}
        if isinstance(result.data, list):
            output["items"] = len(result.data)
            if call["name"] == "search_rules":
                output["chunks"] = [item["chunk_id"] for item in result.data
                                    if isinstance(item, dict) and "chunk_id" in item]
        state.log("інструмент", call["name"], result.outcome + (f" {result.error}" if result.error else ""),
                  input_data=tool_log_input(call), output_data=output,
                  duration_ms=round((time.monotonic() - started) * 1000))

        if result.outcome == "pending":                         # дія запису: зупинка перед виконанням
            state.pending_action = result.data
            state.finish("awaiting_confirmation", "дія запису чекає підтвердження людини")
            continue
        sig = signature(call["name"], call["arguments"], result)
        state.seen[sig] = state.seen.get(sig, 0) + 1
        if state.seen[sig] > budget.max_repeats:
            state.finish("stuck", f"{call['name']} повторено {state.seen[sig]} рази з тими самими "
                                  "аргументами й тим самим результатом")
            continue
        # Порядок перевірок: pending → повтор → невдачі поспіль. Третій однаковий невдалий виклик дає stuck;
        # failed настає, коли невдачі різні. Будь-який не-failed результат (ok, unknown) скидає лічильник.
        state.errors_in_row = state.errors_in_row + 1 if result.outcome == "failed" else 0
        if state.errors_in_row >= budget.max_errors:
            state.finish("failed", f"{state.errors_in_row} невдалих викликів інструментів поспіль")


def run_agent(goal: str, session: Session, tools: dict[str, Handler], descriptions: list[dict], llm: LLM,
              budget: Budget = Budget(), clock: Clock = time.monotonic,
              history: list[dict] | None = None, *, system: str = AGENT_SYSTEM,
              on_event: Callable[[dict], None] | None = None) -> AgentState:
    """Обмежений цикл агента: виконується, доки не настане один із п'яти кінцевих станів."""
    state = new_state(goal, clock, system=system, history=history)
    emitted = 0

    def publish_events() -> None:
        nonlocal emitted
        if on_event is not None:
            for event in state.trace[emitted:]:
                on_event(event)
            emitted = len(state.trace)

    while not state.done:
        model_step(state, llm, descriptions, budget, clock)
        publish_events()
        if not state.done:
            tool_step(state, tools, session, budget)
            publish_events()
    return state


# --- для порівняння: цикл без меж і фіксований workflow ---------------------------------------

DEMO_FUSE = 50          # запобіжник лише для демонстрації; у зразку, з якого взято цикл, його немає


@dataclass
class NaiveRun:
    model_calls: int
    tool_calls: int
    stopped_by: str
    answer: str = ""


def naive_loop(goal: str, session: Session, tools: dict[str, Handler], descriptions: list[dict], llm: LLM,
               fuse: int = DEMO_FUSE) -> NaiveRun:
    """Цикл «поки модель просить інструменти» — без стану, ліміту й виявлення повторів."""
    messages = [{"role": "system", "content": AGENT_SYSTEM}, {"role": "user", "content": goal}]
    turn, model_calls, tool_calls = llm(messages, descriptions, "auto"), 1, 0
    while turn.tool_calls:
        if model_calls >= fuse:
            return NaiveRun(model_calls, tool_calls, f"запобіжник демонстрації ({fuse} викликів моделі)")
        messages.extend(turn.items())
        for c in turn.tool_calls:
            handler = tools.get(c.name)
            result = handler(c.arguments, session) if handler else ToolResult.failed("unknown_tool")
            messages.append(tool_result_item(c.id, result.for_model()))
            tool_calls += 1
        turn, model_calls = llm(messages, descriptions, "auto"), model_calls + 1
    return NaiveRun(model_calls, tool_calls, "модель відповіла текстом", turn.text)


def run_workflow(goal: str, session: Session, tools: dict[str, Handler], descriptions: list[dict], llm: LLM,
                 plan: list[tuple[str, dict]], clock: Clock = time.monotonic) -> AgentState:
    """Фіксований workflow: порядок кроків задає код. Модель викликається один раз — сформулювати відповідь."""
    state = new_state(goal, clock)
    results = []
    for i, (name, args) in enumerate(plan, start=1):
        raw = json.dumps(args, ensure_ascii=False)
        result = tools[name](raw, session)
        state.tool_calls += 1
        state.log("код", f"крок {i} плану: {name}({raw})", result.outcome + (f" {result.error}" if result.error else ""))
        results.append({"tool": name, "result": json.loads(result.for_model())})
        if result.outcome == "pending":
            state.pending_action = result.data
    state.messages.append({"role": "user", "content": "Результати фіксованих кроків: "
                           + json.dumps(results, ensure_ascii=False) + "\nСформулюй коротку відповідь студенту."})
    final = llm(state.messages, descriptions, "none")
    state.steps += 1
    state.answer = final.text
    state.log("модель", "відповідь текстом за результатами кроків")
    if state.pending_action is not None:
        state.finish("awaiting_confirmation", "дія запису чекає підтвердження людини")
    else:
        state.finish("answered", "усі кроки плану виконано")
    return state


# --- записані відповіді моделі для офлайн-кроків і тестів -------------------------------------

def proposal(name: str, args: dict | str, call_id: str) -> ToolTurn:
    raw = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    return ToolTurn(text="", tool_calls=[ToolCall(call_id, name, raw)])


class ScriptedLLM:
    """Відтворює записану послідовність відповідей моделі; після неї — `then` (або текстову відповідь).
    tool_choice="none" завжди повертає текст: так поводиться модель, якій заборонено виклики."""

    def __init__(self, turns: list[ToolTurn], then: Callable[[int], ToolTurn] | None = None,
                 final_text: str = "Звернення підготовлено; підтвердіть його в інтерфейсі."):
        self.turns = list(turns)
        self.then = then
        self.final_text = final_text
        self.calls = 0

    def __call__(self, messages: list[dict], tools: list[dict], tool_choice: str | dict = "auto") -> ToolTurn:
        self.calls += 1
        if tool_choice == "none":
            return ToolTurn(self.final_text, [])
        if self.turns:
            return self.turns.pop(0)
        if self.then is not None:
            return self.then(self.calls)
        return ToolTurn(self.final_text, [])
