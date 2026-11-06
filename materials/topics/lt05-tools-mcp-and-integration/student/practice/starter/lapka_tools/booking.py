"""Результат 3: запис на прийом із підтвердженням і ключем ідемпотентності (idempotency key).

Модель лише пропонує записати тварину. Застосунок перевіряє пропозицію (tools.py), формує очікувану
дію з точними аргументами, відбитком, строком і ключем та показує її власнику. Створюється лише той
запис, відбиток якого власник підтвердив в інтерфейсі, і завжди з ключем цієї дії: повтор після
загубленої відповіді або подвійне натискання не створює другого запису.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from .results import Session, ToolResult

CONFIRMATION_TTL = timedelta(minutes=10)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def canonical_json(data: dict) -> str:
    """Одна й та сама дія завжди дає той самий рядок: ключі впорядковано, без зайвих пробілів."""
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(data: dict) -> str:
    """Відбиток точних аргументів дії."""
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


@dataclass
class PendingAction:
    action_id: str
    args: dict                         # slot_id, service_id, pet_id, note — точно те, що підтверджує власник
    owner_id: str
    fingerprint: str
    idempotency_key: str               # один на намір: той самий у всіх повторах цієї дії
    expires_at: datetime
    state: str = "pending"             # pending → done | cancelled

    def screen(self, pet: str) -> str:
        """Що бачить власник: точні аргументи з очікуваної дії, а не переказ моделі."""
        a = self.args
        return (f"Записати {pet} ({a['pet_id']})?\n  послуга: {a['service_id']}\n  вікно:   {a['slot_id']}\n"
                f"  примітка: {a['note'] or '—'}\n  [Підтвердити]  [Скасувати]   (відбиток {self.fingerprint[:12]}…)")


class PendingActions:
    """Очікувані дії в пам'яті процесу. clock і new_key підставляють тести."""

    def __init__(self, clock: Callable[[], datetime] = utc_now,
                 new_key: Callable[[], str] = lambda: str(uuid.uuid4())):
        self.clock = clock
        self.new_key = new_key
        self.items: dict[str, PendingAction] = {}

    def create(self, args: dict, session: Session) -> PendingAction:
        """Очікувана дія: action_id "A-001", "A-002", …; копія аргументів; власник із сесії;
        відбиток fingerprint({"owner_id": …, **args}); новий ключ self.new_key() (генерує застосунок,
        не модель); строк self.clock() + CONFIRMATION_TTL. Збережіть у self.items і поверніть.
        """
        raise NotImplementedError("Реалізуйте PendingActions.create (результат 3)")

    def get(self, action_id: str, session: Session) -> PendingAction | None:
        """Лише власна дія: чужий action_id поводиться як неіснуючий."""
        action = self.items.get(action_id)
        return action if action and action.owner_id == session.owner_id else None

    def expired(self, action: PendingAction) -> bool:
        return self.clock() >= action.expires_at


def confirm(action_id: str, confirmed_fingerprint: str, session: Session,
            pending: PendingActions, clinic) -> ToolResult:
    """Власник натиснув «Підтвердити» на екрані з відбитком confirmed_fingerprint.

    - немає дії цього власника — failed("not_found");
    - дію скасовано або строк минув — failed("confirmation_expired");
    - відбиток не збігається — failed("arguments_changed"): потрібне нове підтвердження;
    - інакше створіть запис clinic.create_appointment({"owner_id": …, **action.args}, action.idempotency_key);
      якщо результат unknown або failed "unavailable" — ОДИН повтор із тим самим ключем;
      успіх — action.state = "done". Поверніть результат створення.
    """
    raise NotImplementedError("Реалізуйте confirm (результат 3)")


def cancel(action_id: str, session: Session, pending: PendingActions) -> ToolResult:
    """Власник натиснув «Скасувати»: немає дії — failed("not_found"); уже створено — failed("already_done");
    інакше state = "cancelled" і failed("user_rejected"), щоб модель дізналася про відмову.
    """
    raise NotImplementedError("Реалізуйте cancel (результат 3)")
