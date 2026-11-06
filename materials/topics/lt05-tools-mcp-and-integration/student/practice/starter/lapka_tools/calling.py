"""Результат 2: один обмін із моделлю — пропозиція → перевірка → виконання → результат → відповідь.

Формат історії — Responses API: пропозиція моделі — елемент function_call з call_id, результат —
елемент function_call_output з тим самим call_id (llm.py).

Це не автономний цикл: модель отримує результати один раз і на останньому кроці вже не може
запропонувати нових викликів (tool_choice="none"). Повний цикл агента — наступна тема.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .llm import LLM, ToolCall, tool_result_item
from .results import Session, ToolResult
from .tools import tool_descriptions

SYSTEM = (
    "Ти — помічник ветклініки «Лапка». Відповідай українською, коротко й лише за результатами інструментів. "
    "Ціни й послуги бери з search_services, вільний час — з find_free_slots. Не вигадуй даних, яких немає "
    "в результатах. Якщо результат має outcome pending, запис ще НЕ створено: скажи, що власник має "
    "підтвердити його в інтерфейсі. Якщо outcome failed або unknown, чесно поясни, що сталося, і що робити далі. "
    "Дані власника й список його тварин знає застосунок: не питай і не передавай їх в аргументах."
)


@dataclass
class Exchange:
    """Усе, що сталося за один обмін: для відповіді користувачу, журналу й тестів."""

    question: str
    proposals: list[ToolCall] = field(default_factory=list)
    results: list[tuple[str, ToolResult]] = field(default_factory=list)   # (id пропозиції, результат)
    answer: str = ""
    executed: list[str] = field(default_factory=list)


def execute(call: ToolCall, registry: dict, session: Session) -> ToolResult:
    """Крок 3: виконати одну пропозицію через реєстр. Назву шукайте лише в registry — не в globals()
    і не через getattr. Невідома назва — ToolResult.failed("unknown_tool"); будь-який виняток обробника,
    крім NotImplementedError, — ToolResult.failed("internal_error") без подробиць винятку.
    NotImplementedError пропускайте далі: так незавершену частину видно одразу.
    """
    raise NotImplementedError("Реалізуйте execute (результат 2)")


def answer(question: str, session: Session, toolbox, llm: LLM) -> Exchange:
    """Один обмін для питання власника. toolbox дає registry() і журнал executed.

    1. Запит до моделі: SYSTEM, питання, tool_descriptions(), tool_choice "auto".
    2. Немає пропозицій — поверніть текст моделі, нічого не виконуючи.
    3. Є пропозиції — додайте в історію елементи моделі (turn.items(): елементи function_call) і для
       КОЖНОЇ пропозиції виконайте execute(...), збережіть (id, результат) в ex.results і додайте елемент
       tool_result_item(id тієї самої пропозиції, result.for_model()) — function_call_output з тим самим call_id.
    4. Останній запит до моделі з tool_choice "none": модель лише формулює відповідь.
    5. Заповніть ex.proposals, ex.answer, ex.executed.
    """
    raise NotImplementedError("Реалізуйте answer (результат 2)")
