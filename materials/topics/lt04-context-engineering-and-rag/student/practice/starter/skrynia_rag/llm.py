"""Виклик моделі генерації: OpenRouter або OpenAI через один клієнт `openai` і Responses API.

Провайдера й модель обирають у файлі .env (README.md, крок 4), код змінювати не треба:
  LLM_PROVIDER=openrouter            # або openai; прапорець check.py --provider сильніший за .env
  OPENROUTER_MODEL=...               # необов'язково; типова модель — нижче
  OPENAI_MODEL=gpt-6.1-terra         # необов'язково
Ключ кожного провайдера — у тому самому .env: OPENROUTER_API_KEY або OPENAI_API_KEY.
"""

from __future__ import annotations

import os
import time
from typing import Callable

from .config import load_env

Chat = Callable[[list[dict]], str]

# провайдер: (адреса API, змінна з моделлю, типова модель, змінна з ключем)
PROVIDERS = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_MODEL",
                   "dots-studio/dots-3-note-preview:free", "OPENROUTER_API_KEY"),   # безкоштовна; перевірте, що доступна
    "openai": ("https://api.openai.com/v1", "OPENAI_MODEL", "gpt-6.1-terra", "OPENAI_API_KEY"),  # платна
}


def make_chat(provider: str | None = None) -> Chat:
    """Функція chat(messages) -> текст відповіді для обраного провайдера."""
    from openai import OpenAI

    load_env()
    provider = (provider or os.getenv("LLM_PROVIDER") or "openrouter").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError(f"Невідомий провайдер: {provider} (допустимі openrouter або openai)")
    base_url, model_var, default_model, key_name = PROVIDERS[provider]
    key = os.getenv(key_name)
    if not key:
        raise RuntimeError(f"Немає {key_name} у файлі .env (див. README.md, крок 4)")
    client = OpenAI(base_url=base_url, api_key=key)
    model = (os.getenv(model_var) or default_model).strip()
    # У GPT-6.1 без міркувань (effort none) відповідь швидша й дешевша; OpenRouter цей параметр не отримує.
    extra = {"reasoning": {"effort": "none"}} if provider == "openai" else {}

    def chat(messages: list[dict]) -> str:
        from openai import APIConnectionError, RateLimitError

        for attempt in range(3):          # безкоштовні моделі часто відповідають 429: два повтори з паузою
            try:
                response = client.responses.create(model=model, input=messages, store=False, **extra)
                return response.output_text or ""
            except (RateLimitError, APIConnectionError):
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        raise RuntimeError("unreachable")

    chat.provider = provider
    chat.model = model
    return chat
