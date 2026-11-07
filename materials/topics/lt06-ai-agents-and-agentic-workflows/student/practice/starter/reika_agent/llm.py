"""Виклик моделі з описами інструментів: OpenRouter або OpenAI напряму через один клієнт `openai`.

Ключ береться з .env: OPENROUTER_API_KEY або OPENAI_API_KEY. Адреса API й назва моделі записані тут,
у коді, щоб було видно, куди саме йде запит. Функції інструментів тут НЕ виконуються: модель лише
повертає пропозиції викликів, а виконує їх застосунок.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import load_env


@dataclass
class ToolCall:
    """Пропозиція моделі: ідентифікатор виклику, назва функції й аргументи рядком JSON."""

    id: str
    name: str
    arguments: str


@dataclass
class ToolTurn:
    """Одна відповідь моделі: текст, пропозиції викликів або обидва; token — з поля usage відповіді."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    seconds: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None

    def message(self) -> dict:
        """Повідомлення assistant для історії: пропозицію теж повертаємо моделі разом із результатами."""
        msg: dict = {"role": "assistant", "content": self.text or None}
        if self.tool_calls:
            msg["tool_calls"] = [{"id": c.id, "type": "function",
                                  "function": {"name": c.name, "arguments": c.arguments}}
                                 for c in self.tool_calls]
        return msg


LLM = Callable[[list[dict], list[dict], str], ToolTurn]     # (повідомлення, описи інструментів, tool_choice)


def make_llm(provider: str = "openrouter") -> LLM:
    """Функція llm(messages, tools, tool_choice) -> ToolTurn для обраного провайдера."""
    from openai import OpenAI

    load_env()
    if provider == "openrouter":
        key = os.getenv("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("Немає OPENROUTER_API_KEY у файлі .env (див. README.md, крок 4)")
        client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key)
        model = "dots-studio/dots-3-note-preview:free"   # безкоштовна, з підтримкою tools; перед запуском перевірте
    elif provider == "openai":
        key = os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("Немає OPENAI_API_KEY у файлі .env (див. README.md, крок 4)")
        client = OpenAI(base_url="https://api.openai.com/v1", api_key=key)
        model = "gpt-5.4-mini"                            # платна
    else:
        raise ValueError(f"Невідомий провайдер: {provider}")

    def llm(messages: list[dict], tools: list[dict], tool_choice: str = "auto") -> ToolTurn:
        from openai import APIConnectionError, RateLimitError

        for attempt in range(3):          # безкоштовні моделі часто відповідають 429: два повтори з паузою
            start = time.perf_counter()
            try:
                response = client.chat.completions.create(
                    model=model, messages=messages, tools=tools, tool_choice=tool_choice, temperature=0,
                )
            except (RateLimitError, APIConnectionError):
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
                continue
            msg = response.choices[0].message
            calls = [ToolCall(c.id, c.function.name, c.function.arguments or "") for c in (msg.tool_calls or [])]
            usage = response.usage
            return ToolTurn(text=(msg.content or "").strip(), tool_calls=calls, seconds=time.perf_counter() - start,
                            prompt_tokens=getattr(usage, "prompt_tokens", None),
                            completion_tokens=getattr(usage, "completion_tokens", None))
        raise RuntimeError("unreachable")

    llm.provider = provider
    llm.model = model
    return llm


class ScriptedLLM:
    """Заглушка моделі для тестів і check.py: повертає задані відповіді по черзі, потім — `then(n)`
    (n — номер виклику) або текстову відповідь. Записує кожен запит, щоб тест міг перевірити історію."""

    provider = "scripted"
    model = "scripted"

    def __init__(self, turns: list[ToolTurn], then: Callable[[int], ToolTurn] | None = None,
                 final_text: str = "Готово."):
        self.turns = list(turns)
        self.then = then
        self.final_text = final_text
        self.requests: list[dict] = []

    @property
    def calls(self) -> int:
        return len(self.requests)

    def __call__(self, messages: list[dict], tools: list[dict], tool_choice: str = "auto") -> ToolTurn:
        self.requests.append({"messages": [dict(m) for m in messages], "tool_choice": tool_choice})
        if tool_choice == "none":
            return ToolTurn(text=self.final_text)
        if self.turns:
            return self.turns.pop(0)
        if self.then is not None:
            return self.then(self.calls)
        return ToolTurn(text=self.final_text)


def proposal(call_id: str, name: str, arguments: str, **usage) -> ToolTurn:
    """Відповідь моделі з однією пропозицією виклику — скорочення для тестів і сценаріїв."""
    return ToolTurn(tool_calls=[ToolCall(call_id, name, arguments)], **usage)
