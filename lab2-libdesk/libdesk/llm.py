"""Адаптер провайдера LLM (Responses API, клієнт openai).

Обов'язки: обмеження часу, ≤1 повтор для тимчасових збоїв (429, 5xx, обрив, тайм-аут) з паузою
з випадковою складовою, без повтору для інших 4xx, результат ok|failed з кодом причини.
"""

from __future__ import annotations

import os
import random
import time
from dataclasses import dataclass
from typing import Any, Callable

import openai

from . import config


@dataclass
class LLMResult:
    ok: bool
    response: Any = None
    error: str | None = None     # rate_limited | server_error | connection | timeout | client_error | disabled
    attempts: int = 0


def classify(exc: Exception) -> tuple[str, bool]:
    """(код причини, чи тимчасовий збій)."""
    if isinstance(exc, openai.APITimeoutError):
        return "timeout", True
    if isinstance(exc, openai.APIConnectionError):
        return "connection", True
    if isinstance(exc, openai.RateLimitError):
        return "rate_limited", True
    if isinstance(exc, openai.APIStatusError):
        if exc.status_code >= 500:
            return "server_error", True
        return f"client_error_{exc.status_code}", False
    return f"unexpected_{type(exc).__name__}", False


def retry_after(exc: Exception) -> float | None:
    """Скільки секунд просить зачекати провайдер (заголовок Retry-After), якщо він є."""
    try:
        return float(exc.response.headers.get("retry-after"))
    except Exception:
        return None


class LLMAdapter:
    def __init__(self, client, model: str, *, timeout_s: float = config.LLM_TIMEOUT_S,
                 max_retries: int = config.LLM_MAX_RETRIES, extra: dict | None = None,
                 sleep: Callable[[float], None] = time.sleep, rand: Callable[[], float] = random.random,
                 base_delay_s: float = 1.0, label: str = ""):
        self.client = client
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.extra = extra or {}
        self.sleep = sleep
        self.rand = rand
        self.base_delay_s = base_delay_s
        self.label = label or model

    def create(self, **kwargs) -> LLMResult:
        attempts = 0
        while True:
            attempts += 1
            try:
                response = self.client.responses.create(
                    model=self.model, store=False, timeout=self.timeout_s, **self.extra, **kwargs)
                return LLMResult(True, response, attempts=attempts)
            except Exception as exc:  # noqa: BLE001 — класифікуємо будь-який збій провайдера
                code, transient = classify(exc)
                if not transient or attempts > self.max_retries:
                    return LLMResult(False, error=code, attempts=attempts)
                # пауза з випадковою складовою, щоб клієнти не повторювали одночасно;
                # для 429 (ліміт запитів) — довша: ліміт за 1–2 секунди не скидається
                delay = self.base_delay_s * (1 + self.rand())
                if code == "rate_limited":
                    delay = max(delay, min(retry_after(exc) or 6.0, 15.0)) + self.rand()
                self.sleep(delay)


class DisabledLLM:
    """Модель свідомо вимкнена (--llm off): кожен виклик — failed без мережі."""

    label = "disabled"

    def create(self, **kwargs) -> LLMResult:
        return LLMResult(False, error="disabled", attempts=0)


def build_live_adapter(provider: str, model: str | None = None, base_url: str | None = None) -> LLMAdapter:
    spec = config.PROVIDERS[provider]
    key = os.environ.get(spec["key_env"], "")
    if not key:
        raise RuntimeError(f"Немає ключа {spec['key_env']} у .env")
    client = openai.OpenAI(base_url=base_url or spec["base_url"], api_key=key,
                           max_retries=0, timeout=config.LLM_TIMEOUT_S)   # повтори робить адаптер
    extra = {"include": ["reasoning.encrypted_content"]} if provider == "openai" else {}
    chosen = model or spec["model"]
    return LLMAdapter(client, chosen, extra=extra, label=f"{provider}/{chosen}")