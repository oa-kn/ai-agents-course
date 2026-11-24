"""Виклик моделі з описами інструментів через Responses API: OpenRouter або OpenAI одним клієнтом `openai`.

Обидва провайдери приймають той самий формат Responses API (`client.responses.create`); OpenRouter — за
адресою https://openrouter.ai/api/v1/responses. Провайдера обирає змінна LLM_PROVIDER (openrouter або
openai) у терміналі або в .env, ключ — OPENROUTER_API_KEY або OPENAI_API_KEY у .env. Адреси API й назви
моделей записані тут, у коді, щоб було видно, куди саме йде запит. Запит не зберігається на сервері
(store=False): історію обміну застосунок щоразу надсилає сам.

Функції інструментів тут НЕ виконуються: модель лише повертає пропозиції викликів — елементи function_call
з ідентифікатором call_id, — а виконує їх застосунок (calling.py) і повертає результат елементом
function_call_output з тим самим call_id.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import load_env

# провайдер: (адреса API, змінна з ключем, модель)
PROVIDERS = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY",
                   "apodex/apodex-1.1-mini:free"),   # безкоштовна, з підтримкою tools; перед запуском перевірте
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY",
               "gpt-6.1-terra"),                              # платна: $1 / $5 за 1 млн token входу / виходу (жовтень 2026)
}
DEFAULT_PROVIDER = "openrouter"
# OpenAI: none — без прихованих міркувань; швидше, дешевше й дозволяє temperature=0.
OPENAI_REASONING_EFFORT = "none"


@dataclass
class ToolCall:
    """Пропозиція моделі — елемент function_call: ідентифікатор виклику (call_id), назва функції й аргументи рядком JSON."""

    id: str
    name: str
    arguments: str


@dataclass
class ToolTurn:
    """Одна відповідь моделі: текст, пропозиції викликів або обидва."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    seconds: float = 0.0

    def items(self) -> list[dict]:
        """Елементи для історії: пропозиції теж повертаємо моделі разом із результатами (з тими самими call_id)."""
        out: list[dict] = [{"role": "assistant", "content": self.text}] if self.text else []
        out += [{"type": "function_call", "call_id": c.id, "name": c.name, "arguments": c.arguments}
                for c in self.tool_calls]
        return out


def tool_result_item(call_id: str, output: str) -> dict:
    """Результат виконання для моделі — елемент function_call_output з тим самим call_id, що й пропозиція."""
    return {"type": "function_call_output", "call_id": call_id, "output": output}


LLM = Callable[[list[dict], list[dict], str], ToolTurn]     # (елементи історії, описи інструментів, tool_choice)


def parse_turn(response, seconds: float = 0.0) -> ToolTurn:
    """Відповідь Responses API → ToolTurn: текст (output_text) і всі елементи function_call."""
    calls = [ToolCall(item.call_id, item.name, item.arguments or "")
             for item in (getattr(response, "output", None) or []) if getattr(item, "type", "") == "function_call"]
    return ToolTurn(text=(getattr(response, "output_text", "") or "").strip(), tool_calls=calls, seconds=seconds)


def make_llm(provider: str | None = None) -> LLM:
    """Функція llm(items, tools, tool_choice) -> ToolTurn. Провайдер — аргумент або LLM_PROVIDER, типово openrouter."""
    from openai import OpenAI

    load_env()
    provider = (provider or os.getenv("LLM_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if provider not in PROVIDERS:
        raise ValueError(f"Невідомий провайдер: {provider} (допустимо openrouter або openai)")
    base_url, key_name, model = PROVIDERS[provider]
    key = os.getenv(key_name)
    if not key:
        raise RuntimeError(f"Немає {key_name} у файлі .env (див. README.md, крок 4)")
    client = OpenAI(base_url=base_url, api_key=key)

    def llm(messages: list[dict], tools: list[dict], tool_choice: str = "auto") -> ToolTurn:
        from openai import APIConnectionError, InternalServerError, RateLimitError

        params = {"model": model, "input": messages, "tools": tools, "tool_choice": tool_choice,
                  "temperature": 0, "store": False}
        if provider == "openai":
            params["reasoning"] = {"effort": OPENAI_REASONING_EFFORT}
        for attempt in range(3):          # безкоштовні моделі часто відповідають 429: два повтори з паузою
            start = time.perf_counter()
            try:
                response = client.responses.create(**params)
            except (RateLimitError, APIConnectionError, InternalServerError):
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
                continue
            return parse_turn(response, time.perf_counter() - start)
        raise RuntimeError("unreachable")

    llm.provider = provider
    llm.model = model
    return llm


class ScriptedLLM:
    """Заглушка (mock) моделі для тестів, сервісу й check.py: повертає заздалегідь задані відповіді по черзі
    й записує кожен запит, щоб тест міг перевірити, що саме застосунок надіслав моделі."""

    provider = "scripted"
    model = "scripted"

    def __init__(self, turns: list[ToolTurn]):
        self.turns = list(turns)
        self.requests: list[dict] = []

    def __call__(self, messages: list[dict], tools: list[dict], tool_choice: str = "auto") -> ToolTurn:
        self.requests.append({"messages": [dict(m) for m in messages], "tools": tools, "tool_choice": tool_choice})
        if not self.turns:
            return ToolTurn(text="(заглушка: відповідей більше немає)")
        return self.turns.pop(0)


def proposal(call_id: str, name: str, arguments: str) -> ToolTurn:
    """Відповідь моделі з однією пропозицією виклику — скорочення для тестів і сценаріїв."""
    return ToolTurn(tool_calls=[ToolCall(call_id, name, arguments)])
