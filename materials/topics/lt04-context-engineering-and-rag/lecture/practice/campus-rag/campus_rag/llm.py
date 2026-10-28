"""Розділ 4.4: виклик моделі генерації через OpenRouter або OpenAI одним клієнтом `openai`.

Адреса API і назва моделі записані тут, у коді, щоб було видно, куди саме йде запит.
У файлі .env лежить лише ключ обраного провайдера: OPENROUTER_API_KEY або OPENAI_API_KEY (див. SETUP.md).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from functools import lru_cache

from .config import load_env

PROVIDER = "openrouter"            # або "openai" — платний маршрут напряму до OpenAI

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Безкоштовна; перед заняттям перевірте, що вона доступна (python -m campus_rag.check --live).
# Обрано 2026-10-26 порівнянням кандидатів на питаннях лекції (JSON-схема, перевірка цитат, відмова,
# впровадження інструкцій). Запасна, що пройшла ту саму перевірку: "xingchen-agi/xing4.0-29b-a4b:free".
OPENROUTER_MODEL = "dots-studio/dots-3-note-preview:free"

OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENAI_MODEL = "gpt-5.4-mini"                       # платна


@dataclass
class ChatResult:
    text: str
    seconds: float
    prompt_tokens: int | None
    completion_tokens: int | None


def route() -> tuple[str, str, str]:
    """Адреса API, назва моделі й назва змінної з ключем для провайдера PROVIDER."""
    if PROVIDER == "openrouter":
        return OPENROUTER_BASE_URL, OPENROUTER_MODEL, "OPENROUTER_API_KEY"
    if PROVIDER == "openai":
        return OPENAI_BASE_URL, OPENAI_MODEL, "OPENAI_API_KEY"
    raise ValueError(f"Невідомий провайдер: {PROVIDER}")


@lru_cache(maxsize=1)
def get_client():
    from openai import OpenAI

    base_url, _, key_name = route()
    key = api_key()
    if not key:
        raise RuntimeError(
            f"Немає {key_name} у файлі .env. Створіть його за зразком .env.example (див. SETUP.md, крок 5)."
        )
    return OpenAI(base_url=base_url, api_key=key)


def api_key() -> str | None:
    """Ключ обраного провайдера з .env; сам ключ ніде не друкується."""
    load_env()
    return os.getenv(route()[2])


def has_key() -> bool:
    """Чи задано ключ для моделі генерації (сам ключ не показується)."""
    return bool(api_key())


def model_name() -> str:
    return route()[1]


def chat(messages: list[dict], temperature: float = 0, retries: int = 2) -> ChatResult:
    """Один виклик моделі. Безкоштовні моделі часто відповідають 429, тому є кілька повторів."""
    from openai import APIConnectionError, RateLimitError

    for attempt in range(retries + 1):
        start = time.perf_counter()
        try:
            response = get_client().chat.completions.create(
                model=model_name(), messages=messages, temperature=temperature,
            )
        except (RateLimitError, APIConnectionError):
            if attempt == retries:
                raise
            time.sleep(5 * (attempt + 1))
            continue
        usage = response.usage
        return ChatResult(
            text=response.choices[0].message.content or "",
            seconds=time.perf_counter() - start,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
        )
    raise RuntimeError("unreachable")
