"""Обмежений цикл агента в тій самій розмові «Кампусу».

Маршрут обирає людина: повідомлення з командою `/агент` іде в цикл агента, решта — у фіксований
конвеєр пошуку за джерелами. Так на одному запиті можна порівняти обидва маршрути. Агент має ті самі
чотири інструменти, що й у записаних сценаріях лекції.
"""

import json

from .agent import AGENT_SYSTEM, Budget, run_agent
from .agent_tools import AGENT_TOOL_NAMES, AgentToolbox, agent_tool_descriptions
from .chat_tools import action_card
from .llm import chat_tools
from .memory import build_history
from .source_chat import action_session, session_key
from .tools_api import state

PIPELINE = [
    {"id": "goal", "label": "Мета", "stages": ["agent.goal"]},
    {"id": "model", "label": "Модель", "stages": ["agent.model"]},
    {"id": "tool", "label": "Інструменти", "stages": ["agent.tool"]},
    {"id": "stop", "label": "Умова зупинки", "stages": ["agent.stop"]},
    {"id": "final", "label": "Результат", "stages": ["final"]},
]
REQUEST_TOOLS = AGENT_TOOL_NAMES
KIND = {"ok": "process", "pending": "decision", "unknown": "warning", "failed": "fail", "пропущено": "warning",
        "answered": "final", "awaiting_confirmation": "decision", "budget_exhausted": "warning",
        "stuck": "fail"}
CHAT_BUDGET = Budget(max_steps=4, max_tool_calls=5, max_seconds=45)


def run(req, goal: str, memory, tracer) -> dict:
    demo = state()
    session = action_session(req.session_id)
    box = AgentToolbox(demo["rules"], demo["adapter"], demo["pending"])
    registry = box.registry()
    tools = {name: registry[name] for name in REQUEST_TOOLS}
    sid = session_key(req.session_id)
    history = build_history(memory, sid)
    tracer.emit("agent.goal", "Кампус", "process", "Мета агента", goal)
    outcome = run_agent(goal, session, tools, agent_tool_descriptions(REQUEST_TOOLS),
                        chat_tools, CHAT_BUDGET, history=history)
    stages = {"модель": "agent.model", "інструмент": "agent.tool", "стоп": "agent.stop"}
    for event in outcome.trace:
        kind = KIND.get(event["результат"].split(" ")[0], "process") if event["результат"] else "model"
        if event["подія"] == "модель":
            kind = "model"
        tracer.emit(stages[event["подія"]], "Агент", kind, event["подія"], event["деталі"],
                    output={"крок": event["крок"], "результат": event["результат"]})
    status = outcome.status
    cards = []
    answer = outcome.answer or outcome.reason
    if outcome.pending_action is not None:
        pending = demo["pending"].get(outcome.pending_action["action_id"], session.student_id)
        cards = [action_card(pending)]
        status = "pending"
        answer = pending_answer(outcome.messages)
    memory.add(sid, "user", f"/агент {goal}")
    memory.add(sid, "assistant", answer)
    tracer.emit("final", "Кампус", "final", "Результат", answer,
                output={"стан": outcome.status, "кроки": outcome.steps,
                        "виклики інструментів": outcome.tool_calls, "token": outcome.tokens,
                        "причина": outcome.reason})
    return {"session_id": req.session_id, "status": status,
            "answer": {"answer": answer, "status": status, "citations": [], "actions": cards},
            "model_calls": outcome.steps, "pipeline": "agent", "trace": tracer.to_list()}


def pending_answer(messages: list[dict]) -> str:
    """Після pending модель більше не викликається, тому відповідь складає застосунок: що агент уже
    з'ясував інструментами читання і що звернення чекає підтвердження. Нічого не вигадує."""
    facts = []
    for item in messages:
        if item.get("type") != "function_call_output":
            continue
        try:
            result = json.loads(item["output"])
        except (KeyError, json.JSONDecodeError):
            continue
        data = result.get("data")
        if result.get("outcome") != "ok" or data is None:
            continue
        if isinstance(data, dict) and "request_id" in data:
            facts.append(f"звернення {data['request_id']}: стан {data.get('status', 'невідомий')}")
        elif isinstance(data, list) and data and isinstance(data[0], dict) and "request_id" in data[0]:
            facts.append("ваші звернення: " + ", ".join(f"{r['request_id']} ({r['status']})" for r in data))
        elif isinstance(data, list) and data:
            facts.append(f"знайдено правил: {len(data)}")
    checked = ("Що перевірено: " + "; ".join(facts) + ". ") if facts else ""
    return checked + "Звернення підготовлено, але не подано: перевірте текст на картці й підтвердьте або скасуйте."
