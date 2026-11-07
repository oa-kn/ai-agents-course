"""Слід виконання для технічного чату: кожен етап конвеєра повідомляє одну подію.

Компоненти не знають про інтерфейс: подію створює `Tracer.emit`, а що з нею робити
(накопичити для /chat/sync чи одразу надіслати потоком /chat) вирішує той, хто створив збирач.
Схема події однакова для всіх тем курсу; нові теми додають лише нові значення `stage`.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Literal

Kind = Literal["process", "decision", "fail", "warning", "model", "final"]


@dataclass
class TraceEvent:
    seq: int
    stage: str                 # ієрархічна назва: memory.load, retrieval.bm25, answer.verify …
    component: str             # хто виконав крок: BM25, Qdrant, модель генерації …
    kind: Kind                 # тип для кольору й символу в інтерфейсі
    title: str
    summary: str               # одне речення для шапки картки
    input: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)
    duration_ms: int | None = None
    parent: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class Tracer:
    """Збирач подій одного запиту. `on_event` викликається для кожної події (потік SSE)."""

    def __init__(self, on_event: Callable[[TraceEvent], None] | None = None):
        self.events: list[TraceEvent] = []
        self.on_event = on_event

    @staticmethod
    def clock() -> float:
        return time.perf_counter()

    def emit(self, stage: str, component: str, kind: Kind, title: str, summary: str, *,
             input: dict | None = None, output: dict | None = None,
             since: float | None = None, parent: int | None = None) -> TraceEvent:
        duration = None if since is None else round((time.perf_counter() - since) * 1000)
        event = TraceEvent(len(self.events) + 1, stage, component, kind, title, summary,
                           input or {}, output or {}, duration, parent)
        self.events.append(event)
        if self.on_event is not None:
            self.on_event(event)
        return event

    def to_list(self) -> list[dict]:
        return [e.to_dict() for e in self.events]
