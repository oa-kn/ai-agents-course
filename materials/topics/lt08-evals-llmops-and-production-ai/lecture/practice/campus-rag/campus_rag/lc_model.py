"""Тема 7: виклик моделі через інтерфейс LangChain — `ChatOpenAI` з `bind_tools`.

Було (тема 6): `llm.chat_tools` сам складав запит Responses API через SDK `openai` і розбирав відповідь.
Стало: вузол "model" графа звертається до моделі через `ChatOpenAI` з `langchain-openai`. Описи інструментів —
ті самі схеми Pydantic (security.secure_tool_descriptions) — передає `bind_tools`, пропозиції викликів
повертаються як `AIMessage.tool_calls`. Провайдер, модель і endpoint — ті самі, що в `llm.route()`:
OpenAI або OpenRouter (`base_url`).

Історія агента лишається в нашому форматі (елементи Responses API, agent.py), бо її бачать журнал, контрольна
точка й тести. Дві функції перекладають її в повідомлення LangChain і назад:

    {"role": "system"/"user"/"assistant"}  ↔  SystemMessage / HumanMessage / AIMessage
    {"type": "function_call", ...}          ↔  AIMessage(tool_calls=[{"name", "args", "id"}])
    {"type": "function_call_output", ...}   ↔  ToolMessage(content, tool_call_id)

Модель лише пропонує виклики; виконує їх застосунок — після policy й погодження.
"""

from __future__ import annotations

import json
import time

from .llm import ToolCall, ToolTurn


def to_langchain(messages: list[dict]) -> list:
    """Історія агента → повідомлення LangChain. Сусідні function_call зливаються в одне AIMessage."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    out: list = []
    for item in messages:
        kind = item.get("type")
        if kind == "function_call":
            call = {"name": item["name"], "args": _args(item.get("arguments", "")), "id": item["call_id"]}
            if out and isinstance(out[-1], AIMessage) and out[-1].tool_calls and not out[-1].content:
                out[-1] = AIMessage(content="", tool_calls=[*out[-1].tool_calls, call])
            else:
                out.append(AIMessage(content="", tool_calls=[call]))
        elif kind == "function_call_output":
            out.append(ToolMessage(content=item["output"], tool_call_id=item["call_id"]))
        elif item.get("role") == "system":
            out.append(SystemMessage(content=item["content"]))
        elif item.get("role") == "assistant":
            out.append(AIMessage(content=item["content"]))
        elif item.get("role") == "user":
            out.append(HumanMessage(content=item["content"]))
    return out


def from_langchain(message, seconds: float = 0.0) -> ToolTurn:
    """AIMessage → ToolTurn: текст, пропозиції викликів і token із usage_metadata."""
    calls = [ToolCall(c["id"], c["name"], json.dumps(c.get("args") or {}, ensure_ascii=False))
             for c in (getattr(message, "tool_calls", None) or [])]
    usage = getattr(message, "usage_metadata", None) or {}
    text = message.text if isinstance(getattr(message, "text", None), str) else str(message.content or "")
    return ToolTurn(text, calls, seconds, prompt_tokens=usage.get("input_tokens"),
                    completion_tokens=usage.get("output_tokens"))


def chat_tool_spec(description: dict) -> dict:
    """Опис інструмента Responses API → формат, який приймає bind_tools (OpenAI function)."""
    return {"type": "function", "function": {k: description[k] for k in ("name", "description", "parameters")}}


def _args(raw: str) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"__raw__": raw}                       # невалідний JSON дійде до перевірки форми як є
    return value if isinstance(value, dict) else {"__raw__": raw}


def chat_model():
    """ChatOpenAI для обраного провайдера: Responses API, без збереження на сервері; ключ, модель і endpoint
    видно тут. Параметри міркування задаємо явно: без явного none провайдер обирає типові міркування, з якими
    temperature=0 недопустима (перевіряє тест фактичного HTTP-пакета, test_lc_model.py)."""
    from langchain_openai import ChatOpenAI

    from . import llm

    r = llm.route()
    if not llm.has_key():
        raise llm.MissingAPIKeyError(f"Немає {r.key_name} у файлі .env (LECTURE_PRACTICE_GUIDE.md, розділ 0.1).")
    extra = {"reasoning": {"effort": r.reasoning_effort}} if r.reasoning_effort is not None else {}
    return ChatOpenAI(model=r.model, base_url=r.base_url, api_key=llm.api_key(), use_responses_api=True,
                      temperature=0 if r.reasoning_effort in (None, "none") else None,
                      store=False, max_retries=2, **extra)


class LangChainLLM:
    """Те саме LLM, що чекають model_step і граф: (messages, tools, tool_choice) → ToolTurn."""

    def __init__(self, model=None):
        self.model = model
        self.calls = 0

    def __call__(self, messages: list[dict], tools: list[dict], tool_choice: str | dict = "auto") -> ToolTurn:
        model = self.model or chat_model()
        bound = model.bind_tools([chat_tool_spec(t) for t in tools], tool_choice=tool_choice, strict=True) \
            if tools and tool_choice != "none" else model
        started = time.monotonic()
        message = bound.invoke(to_langchain(messages))
        self.calls += 1
        return from_langchain(message, time.monotonic() - started)
