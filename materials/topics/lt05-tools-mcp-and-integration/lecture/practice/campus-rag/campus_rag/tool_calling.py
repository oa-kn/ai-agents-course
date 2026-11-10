"""Тема 5, розділ 2.2: один обмін (Responses API: function_call → function_call_output) із викликом інструментів — п'ять кроків, без автономного циклу.

Модель пропонує, застосунок перевіряє й виконує, результат повертається з ідентифікатором пропозиції.
`llm` — функція (messages, tools, tool_choice) → ToolTurn; у практиці це llm.chat_tools, у тестах — заглушка.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .llm import ToolCall, ToolTurn, tool_result_item
from .tools import Handler, Session, ToolResult

LLM = Callable[[list[dict], list[dict], str | dict], ToolTurn]

SYSTEM = (
    "Ти — довідка «Кампус» для студентів. Для питань про правила навчання користуйся пошуком правил "
    "і відповідай лише за знайденими фрагментами з посиланням на doc_id. Для питань про звернення "
    "користуйся інструментом статусу. Ніколи не стверджуй, що дію виконано, якщо результат інструмента "
    "цього не підтверджує: outcome=pending означає «чекає підтвердження», unknown — «невідомо»."
    " Продовжуй розмову з урахуванням попередніх реплік: уточнення на кшталт «а які умови?» стосується "
    "попереднього питання. Номер створеного звернення бери з підтвердженого результату в історії, "
    "ніколи не вигадуй. Якщо бракує потрібних даних, запитай користувача. Для нового або зміненого "
    "тексту звернення підготуй очікувану дію через create_request. Підтвердження або скасування "
    "виконує лише кнопка застосунку: згода словами не означає, що запис уже створено. "
    "Не створюй нову очікувану дію лише через репліку «так» чи питання про статус."
    " Якщо порівнюєш редакції правил, явно зазначай синтетичність попередньої навчальної редакції. "
    "Створення навчального звернення не є дозволом університету на повторне завантаження роботи."
    " Усі звернення існують лише в локальному навчальному сховищі й університетові не надсилаються. "
    "Статус received означає «отримано локальним навчальним сервісом». Не стверджуй, що звернення "
    "отримали деканат, адміністратор університету чи будь-яка зовнішня установа."
)


@dataclass
class Exchange:
    """Усе, що сталося за один обмін: для показу в практиці й для тестів."""

    question: str
    proposals: list[ToolCall] = field(default_factory=list)
    results: list[tuple[str, object]] = field(default_factory=list)          # (id виклику, результат)
    answer: str = ""
    stopped_after_proposal: bool = False


def tool_result_message(call_id: str, result: ToolResult) -> dict:
    """Елемент function_call_output: результат іде моделі з тим самим call_id, що й пропозиція."""
    return tool_result_item(call_id, result.for_model())


def answer_with_tools(question: str, session: Session, tools: dict[str, Handler], descriptions: list[dict],
                      llm: LLM | None, tool_choice: str | dict = "auto", stop_after_proposal: bool = False,
                      first_turn: ToolTurn | None = None, previous: list[dict] | None = None) -> Exchange:
    """first_turn — заздалегідь задана пропозиція (кроки з відхиленими викликами); llm=None — без кроку 5."""
    ex = Exchange(question)
    history = [{"role": "system", "content": SYSTEM}, *(previous or []),
               {"role": "user", "content": question}]
    turn = first_turn or llm(history, descriptions, tool_choice)                     # крок 1
    ex.proposals = list(turn.tool_calls)                                            # крок 2
    if not turn.tool_calls:
        ex.answer = turn.text                                                       # інструмент не потрібен
        return ex
    if stop_after_proposal:                                                         # зупинка перед кроком 3
        ex.stopped_after_proposal = True
        return ex

    history.extend(turn.items())                   # пропозицію теж повертаємо в історію
    for call in turn.tool_calls:
        handler = tools.get(call.name)
        if handler is None:                                                          # невідома назва
            result = ToolResult.failed("unknown_tool", f"Інструмента {call.name} немає в реєстрі")
        else:
            result = handler(call.arguments, session)                               # крок 3
        ex.results.append((call.id, result))
        history.append(tool_result_message(call.id, result))                        # крок 4

    if llm is not None:
        final = llm(history, descriptions, "none")  # крок 5: лише відповідь, без нових викликів
        ex.answer = final.text
    return ex
