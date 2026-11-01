"""Розділ 4.4: виклик моделі генерації через OpenRouter або OpenAI одним клієнтом `openai`.

Обидва провайдери викликаються через Responses API (`client.responses.create`): OpenAI радить його
для нових застосунків, а OpenRouter приймає той самий формат за адресою https://openrouter.ai/api/v1/responses.
Провайдера й модель обирають у файлі .env, код змінювати не треба (LECTURE_PRACTICE_GUIDE.md, крок 5):

    LLM_PROVIDER=openrouter              # або openai
    OPENROUTER_MODEL=...                 # необов'язково; типове значення — DEFAULT_OPENROUTER_MODEL нижче
    OPENAI_MODEL=gpt-6.1-terra           # необов'язково
    OPENAI_REASONING_EFFORT=none         # необов'язково: none | low | medium | high

Змінна, задана в самому терміналі (PowerShell: $env:LLM_PROVIDER = "openai"), сильніша за .env.
Запит не зберігається на сервері (store=False): історію розмови застосунок щоразу надсилає сам.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from .config import load_env

# Типові значення: діють, якщо відповідної змінної немає ні в терміналі, ні в .env.
DEFAULT_PROVIDER = "openai"

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Безкоштовна; перед заняттям перевірте, що вона доступна (python -m campus_rag.check --live).
# Обрано 2026-10-26 порівнянням кандидатів на питаннях лекції (JSON-схема, перевірка цитат, відмова,
# впровадження інструкцій). Запасна, що пройшла ту саму перевірку: "xingchen-agi/xing4.0-29b-a4b:free".
DEFAULT_OPENROUTER_MODEL = "dots-studio/dots-3-note-preview:free"

OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-6.1-terra"           # платна: $1 / $5 за 1 млн token входу / виходу (жовтень 2026)
# none — без прихованих міркувань: швидше, дешевше й дозволяє temperature=0. Для складніших задач — low або medium.
DEFAULT_OPENAI_REASONING_EFFORT = "none"

PROVIDERS = {   # провайдер: (адреса API, змінна з моделлю, типова модель, змінна з ключем)
    "openrouter": (OPENROUTER_BASE_URL, "OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL, "OPENROUTER_API_KEY"),
    "openai": (OPENAI_BASE_URL, "OPENAI_MODEL", DEFAULT_OPENAI_MODEL, "OPENAI_API_KEY"),
}

# Необов'язково: шлях до файлу JSONL, куди кожен виклик дописує рядок (час, модель, token, фрагмент
# запиту й відповіді, помилка). Ключ туди не потрапляє. Використовує teacher/verify_topic4.ps1.
LOG_ENV = "CAMPUS_LLM_LOG"


@dataclass(frozen=True)
class Route:
    provider: str
    base_url: str
    model: str
    key_name: str
    reasoning_effort: str | None = None          # лише для OpenAI

    def describe(self) -> str:
        effort = f", reasoning_effort={self.reasoning_effort}" if self.reasoning_effort else ""
        return f"{self.provider} / {self.model}{effort} — Responses API, {self.base_url}"


@dataclass
class ChatResult:
    text: str
    seconds: float
    prompt_tokens: int | None
    completion_tokens: int | None
    model: str = ""


class MissingAPIKeyError(RuntimeError):
    """Ключ відсутній: пояснення користувачу без запиту до провайдера."""


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def route() -> Route:
    """Провайдер, адреса, модель і назва змінної з ключем — з .env або типових значень вище."""
    load_env()
    provider = (_env("LLM_PROVIDER") or DEFAULT_PROVIDER).lower()
    if provider not in PROVIDERS:
        raise ValueError(f"Невідомий LLM_PROVIDER={provider!r}: допустимі значення openrouter або openai (LECTURE_PRACTICE_GUIDE.md, крок 5)")
    base_url, model_var, default_model, key_name = PROVIDERS[provider]
    effort = (_env("OPENAI_REASONING_EFFORT") or DEFAULT_OPENAI_REASONING_EFFORT).lower() if provider == "openai" else None
    return Route(provider, base_url, _env(model_var) or default_model, key_name, effort)


@lru_cache(maxsize=4)
def _client(base_url: str, key_name: str):
    from openai import OpenAI

    key = _env(key_name)
    if not key or key.lower().startswith(("впишіть", "your-", "your_", "<")):
        raise MissingAPIKeyError(
            f"Немає {key_name} у файлі .env. Створіть його за зразком .env.example (див. LECTURE_PRACTICE_GUIDE.md, крок 5)."
        )
    return OpenAI(base_url=base_url, api_key=key)


def get_client():
    r = route()
    return _client(r.base_url, r.key_name)


def api_key() -> str | None:
    """Ключ обраного провайдера з .env; сам ключ ніде не друкується."""
    return os.getenv(route().key_name)


def has_key() -> bool:
    """Чи задано ключ для моделі генерації (сам ключ не показується)."""
    key = (api_key() or "").strip()
    return bool(key) and not key.lower().startswith(("впишіть", "your-", "your_", "<"))


def model_name() -> str:
    return route().model


def request_params(r: Route, messages: list[dict], temperature: float) -> dict:
    """Параметри responses.create. Повідомлення {role, content} Responses API приймає як є."""
    params = {"model": r.model, "input": messages, "store": False}
    if r.reasoning_effort:
        params["reasoning"] = {"effort": r.reasoning_effort}
    if r.reasoning_effort in (None, "none"):
        params["temperature"] = temperature      # з міркуваннями (low…high) OpenAI не приймає temperature
    return params


def _redact(text: str) -> str:
    """Прибирає з тексту помилки навіть замаскований ключ (OpenAI показує його останні символи)."""
    return re.sub(r"(sk|key)-[A-Za-z0-9_\-*.]{6,}", r"\1-…", text)


def _log(r: Route, messages: list[dict], **fields) -> None:
    path = _env(LOG_ENV)
    if not path:
        return
    last = messages[-1].get("content", "") if messages else ""
    row = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "provider": r.provider,
           "model": r.model, "reasoning_effort": r.reasoning_effort, "messages": len(messages),
           "input_chars": sum(len(str(m.get("content", ""))) for m in messages),
           "last_message": str(last)[:300], **fields}
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass                                     # журнал допоміжний: його збій не зупиняє застосунок


def chat(messages: list[dict], temperature: float = 0, retries: int = 2) -> ChatResult:
    """Один виклик моделі. Безкоштовні моделі часто відповідають 429, тому є кілька повторів."""
    from openai import APIConnectionError, InternalServerError, RateLimitError

    r = route()
    client = _client(r.base_url, r.key_name)
    for attempt in range(retries + 1):
        start = time.perf_counter()
        try:
            response = client.responses.create(**request_params(r, messages, temperature))
        except (RateLimitError, APIConnectionError, InternalServerError) as err:
            _log(r, messages, attempt=attempt + 1, seconds=round(time.perf_counter() - start, 2),
                 error=_redact(f"{type(err).__name__}: {str(err)[:300]}"))
            if attempt == retries:
                raise
            time.sleep(5 * (attempt + 1))
            continue
        except Exception as err:
            _log(r, messages, attempt=attempt + 1, seconds=round(time.perf_counter() - start, 2),
                 error=_redact(f"{type(err).__name__}: {str(err)[:300]}"))
            raise
        usage = getattr(response, "usage", None)
        result = ChatResult(
            text=getattr(response, "output_text", "") or "",
            seconds=time.perf_counter() - start,
            prompt_tokens=getattr(usage, "input_tokens", None),
            completion_tokens=getattr(usage, "output_tokens", None),
            model=getattr(response, "model", "") or r.model,
        )
        _log(r, messages, attempt=attempt + 1, seconds=round(result.seconds, 2),
             status=getattr(response, "status", None), served_model=result.model,
             input_tokens=result.prompt_tokens, output_tokens=result.completion_tokens,
             output=result.text[:500])
        return result
    raise RuntimeError("unreachable")
