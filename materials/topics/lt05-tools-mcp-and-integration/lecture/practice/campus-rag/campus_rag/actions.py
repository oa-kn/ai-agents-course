"""Тема 5, розділ 6: контрольована зміна стану — очікувана дія, підтвердження й ключ ідемпотентності.

Модель лише пропонує створити звернення. Застосунок перевіряє пропозицію, формує очікувану дію
з точними аргументами, відбитком, строком і ключем ідемпотентності та показує її користувачу.
Виконується лише та дія, відбиток якої користувач підтвердив в інтерфейсі.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from .requests_store import RequestsAdapter, fingerprint
from .tools import CreateRequestArgs, Session, ToolResult, parse

CONFIRMATION_TTL = timedelta(minutes=10)
TOPICS_UA = {"topic_change": "зміна теми кваліфікаційної роботи", "recheck": "повторне завантаження на перевірку", "certificate": "довідка"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class PendingAction:
    action_id: str
    tool: str
    args: dict
    student_id: str
    fingerprint: str
    idempotency_key: str              # один на намір: той самий у всіх повторах цієї дії
    expires_at: datetime
    state: str = "pending"            # pending → confirmed | rejected

    def screen(self) -> str:
        """Що бачить користувач: точні аргументи з очікуваної дії, а не переказ моделі."""
        return (f"Створити звернення?\n  тема:  {self.args['topic']} ({TOPICS_UA[self.args['topic']]})\n"
                f"  текст: {self.args['text']}\n  [Підтвердити]  [Скасувати]   (відбиток {self.fingerprint[:12]}…)")


class PendingActions:
    """Очікувані дії в пам'яті процесу. clock підставляють тести, щоб перевірити строк дії."""

    def __init__(self, clock: Callable[[], datetime] = utc_now, new_key: Callable[[], str] = lambda: str(uuid.uuid4())):
        self.clock = clock
        self.new_key = new_key
        self.items: dict[str, PendingAction] = {}
        self.lock = threading.Lock()   # вебчат обслуговує кілька запитів паралельно: номер і запис — атомарно

    def create(self, tool: str, args: dict, student_id: str) -> PendingAction:
        with self.lock:
            action = PendingAction(
                action_id=f"A-{len(self.items) + 1:03d}", tool=tool, args=args, student_id=student_id,
                fingerprint=fingerprint({"student_id": student_id, **args}),  # відбиток точних аргументів
                idempotency_key=self.new_key(),                                # ключ генерує застосунок, не модель
                expires_at=self.clock() + CONFIRMATION_TTL,
            )
            self.items[action.action_id] = action
        return action

    def get(self, action_id: str, student_id: str) -> PendingAction | None:
        action = self.items.get(action_id)
        return action if action and action.student_id == student_id else None

    def expired(self, action: PendingAction) -> bool:
        return self.clock() >= action.expires_at


def check_can_create(session: Session) -> ToolResult | None:
    """Рівень 3 — право: звернення подає сам студент; працівник через цей інструмент не подає за студента."""
    if session.role != "student":
        return ToolResult.failed("forbidden", "Створювати звернення може лише студент від власного імені")
    return None


def propose_create_request(raw_args: str, session: Session, pending: PendingActions) -> ToolResult:
    args = parse(CreateRequestArgs, raw_args)                                 # 1. форма
    if isinstance(args, ToolResult):
        return args
    if not args.text.strip():                                                 # 2. значення
        return ToolResult.failed("invalid_value", "Текст звернення порожній")
    if (denied := check_can_create(session)) is not None:                     # 3. право
        return denied
    action = pending.create("create_request", args.model_dump(), session.student_id)
    return ToolResult.pending({"action_id": action.action_id, "topic": args.topic, "text": args.text})


def reject(action_id: str, session: Session, pending: PendingActions) -> ToolResult:
    """Користувач натиснув «Скасувати»: дію не виконано, модель дізнається про відмову."""
    with pending.lock:
        action = pending.get(action_id, session.student_id)
        if action is None:
            return ToolResult.failed("not_found", "Очікувану дію не знайдено")
        if action.state == "confirmed":
            return ToolResult.failed("already_confirmed", "Дію вже підтверджено; скасувати її цим запитом не можна. "
                                     "Перевірте результат створення звернення")
        action.state = "rejected"
    return ToolResult.failed("user_rejected", "Користувач відмовився створювати звернення")


def execute_confirmed(action_id: str, confirmed_fingerprint: str, session: Session,
                      pending: PendingActions, adapter: RequestsAdapter) -> ToolResult:
    """Користувач натиснув «Підтвердити» на екрані з відбитком confirmed_fingerprint."""
    # Перевірка й рішення — одна операція: підтвердження та скасування не можуть перемогти разом.
    with pending.lock:
        action = pending.get(action_id, session.student_id)
        if action is None or action.state == "rejected" or pending.expired(action):
            return ToolResult.failed("confirmation_expired", "Підтвердження недійсне; сформуйте дію заново")
        if action.fingerprint != confirmed_fingerprint:
            return ToolResult.failed("arguments_changed", "Аргументи змінилися; потрібне нове підтвердження")
        if (denied := check_can_create(session)) is not None:
            return denied
        action.state = "confirmed"
    # Мережу не тримаємо під замком. Повтор підтвердження використовує той самий ключ.
    a = action.args
    outcome = adapter.create(session.student_id, a["topic"], a["text"], action.idempotency_key)
    if outcome.outcome == "unknown":                     # відповідь загубилася: повтор лише з ТИМ САМИМ ключем
        outcome = adapter.create(session.student_id, a["topic"], a["text"], action.idempotency_key)
    elif outcome.outcome == "failed" and outcome.error == "unavailable":
        outcome = adapter.create(session.student_id, a["topic"], a["text"], action.idempotency_key)  # дії не було
    return outcome
