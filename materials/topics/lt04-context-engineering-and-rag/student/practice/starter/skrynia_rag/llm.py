"""Виклик моделі генерації: OpenRouter або OpenAI напряму через один клієнт `openai`.

Ключ кожного провайдера береться з власного файлу .env: OPENROUTER_API_KEY або OPENAI_API_KEY.
Адреса API і назва моделі записані тут, у коді, щоб було видно, куди саме йде запит.
"""

from __future__ import annotations

import os
import time
from typing import Callable

from .config import load_env

Chat = Callable[[list[dict]], str]


def make_chat(provider: str = "openrouter") -> Chat:
    """Функція chat(messages) -> текст відповіді для обраного провайдера."""
    from openai import OpenAI

    load_env()
    if provider == "openrouter":
        key = os.getenv("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("Немає OPENROUTER_API_KEY у файлі .env (див. README.md, крок 4)")
        client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key)
        model = "dots-studio/dots-3-note-preview:free"      # безкоштовна; перед запуском перевірте, що вона доступна
    elif provider == "openai":
        key = os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("Немає OPENAI_API_KEY у файлі .env (див. README.md, крок 4)")
        client = OpenAI(base_url="https://api.openai.com/v1", api_key=key)
        model = "gpt-5.4-mini"                     # платна
    else:
        raise ValueError(f"Невідомий провайдер: {provider}")

    def chat(messages: list[dict]) -> str:
        from openai import APIConnectionError, RateLimitError

        for attempt in range(3):          # безкоштовні моделі часто відповідають 429: два повтори з паузою
            try:
                response = client.chat.completions.create(model=model, messages=messages)
                return response.choices[0].message.content or ""
            except (RateLimitError, APIConnectionError):
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        raise RuntimeError("unreachable")

    chat.provider = provider
    chat.model = model
    return chat
