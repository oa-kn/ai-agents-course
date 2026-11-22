"""Єдина форма результату інструмента: ok | pending | failed з кодом причини (не виняток)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class ToolResult:
    outcome: str                  # ok | pending | failed
    data: Any = None
    error: str | None = None
    message: str | None = None

    @classmethod
    def ok(cls, data: Any = None) -> "ToolResult":
        return cls("ok", data)

    @classmethod
    def failed(cls, error: str, message: str | None = None, data: Any = None) -> "ToolResult":
        return cls("failed", data, error, message)

    def to_dict(self) -> dict:
        d: dict[str, Any] = {"outcome": self.outcome}
        if self.data is not None:
            d["data"] = self.data
        if self.error:
            d["error"] = self.error
        if self.message:
            d["message"] = self.message
        return d

    def for_model(self) -> str:
        """Що бачить модель. Відбиток очікуваної дії моделі не передається."""
        d = self.to_dict()
        if self.outcome == "pending" and isinstance(d.get("data"), dict):
            d["data"] = {k: v for k, v in d["data"].items() if k not in ("fingerprint",)}
            d["note"] = "Дію НЕ виконано: вона чекає підтвердження людиною в інтерфейсі."
        return json.dumps(d, ensure_ascii=False)
