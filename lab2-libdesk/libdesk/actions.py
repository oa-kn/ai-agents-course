"""Очікувані дії: пропозиція нічого не зберігає; запис з'являється лише після підтвердження відбитка."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from . import config
from .loans import LoanIn, RuleError, Store, utcnow

PRIVILEGED = "librarian"


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def fingerprint(owner: str, args: dict) -> str:
    """SHA-256 від канонічного JSON власника й точних полів."""
    return hashlib.sha256(canonical_json({"owner": owner, "args": args}).encode("utf-8")).hexdigest()


@dataclass
class ActionError(Exception):
    status: int       # HTTP-код для ендпоінта
    code: str
    message: str


class Actions:
    def __init__(self, store: Store, now: Callable[[], datetime] = utcnow):
        self.store = store
        self.now = now

    def propose(self, loan: LoanIn, owner: str, role: str) -> dict:
        """Форма вже перевірена; тут — право й значення. Створює лише очікувану дію."""
        if role != PRIVILEGED:
            raise RuleError("forbidden", "Оформлювати видачі може лише бібліотекар")
        self.store.check_loan(loan, self.store.today())
        args = loan.model_dump()
        created = self.now()
        with self.store.tx() as db:
            n = db.execute("SELECT COUNT(*) FROM actions").fetchone()[0] + 1
            action = {
                "action_id": f"A-{n:03d}", "owner": owner, "role": role, "tool": "propose_loan",
                "args": canonical_json(args), "fingerprint": fingerprint(owner, args),
                "idempotency_key": str(uuid.uuid4()),          # ключ генерує застосунок, один на намір
                "created_at": created.isoformat(),
                "expires_at": (created + timedelta(minutes=config.ACTION_TTL_MIN)).isoformat(),
                "state": "pending", "loan_id": None,
            }
            db.execute("INSERT INTO actions VALUES (:action_id,:owner,:role,:tool,:args,:fingerprint,"
                       ":idempotency_key,:created_at,:expires_at,:state,:loan_id)", action)
        return self._public(action)

    def confirm(self, action_id: str, given_fingerprint: str, owner: str, role: str) -> tuple[dict, bool]:
        """Створює видачу або повертає вже створену (replayed). Усе — в одній транзакції."""
        with self.store.tx() as db:
            row = db.execute("SELECT * FROM actions WHERE action_id=? AND owner=?", (action_id, owner)).fetchone()
            if row is None:                                       # немає або чужа — однакова відповідь
                raise ActionError(404, "action_not_found", "Дію не знайдено")
            if role != PRIVILEGED:
                raise ActionError(403, "forbidden", "Підтверджувати видачі може лише бібліотекар")
            if row["fingerprint"] != given_fingerprint:
                raise ActionError(409, "fingerprint_mismatch", "Поля дії не збігаються з показаними")
            if row["state"] == "cancelled":
                raise ActionError(409, "action_cancelled", "Дію скасовано")
            if row["state"] == "pending" and self.now() > datetime.fromisoformat(row["expires_at"]):
                raise ActionError(409, "action_expired", "Строк підтвердження минув")
            loan = LoanIn.model_validate_json(row["args"])
            try:   # створення видачі, ключ і зміна стану дії — у цій самій транзакції
                result = self.store.create_in_tx(loan, owner, row["idempotency_key"], row["fingerprint"])
            except RuleError as e:                               # стан міг змінитися за 10 хвилин
                raise ActionError(409, e.code, e.message) from None
            db.execute("UPDATE actions SET state='confirmed', loan_id=? WHERE action_id=?",
                       (result[0]["loan_id"], action_id))
            return result

    def cancel(self, action_id: str, owner: str) -> dict:
        with self.store.tx() as db:
            row = db.execute("SELECT * FROM actions WHERE action_id=? AND owner=?", (action_id, owner)).fetchone()
            if row is None:
                raise ActionError(404, "action_not_found", "Дію не знайдено")
            if row["state"] == "confirmed":
                raise ActionError(409, "already_confirmed", "Дію вже підтверджено")
            db.execute("UPDATE actions SET state='cancelled' WHERE action_id=?", (action_id,))
        return {"action_id": action_id, "state": "cancelled"}

    def list_for(self, owner: str) -> list[dict]:
        rows = self.store.db.execute("SELECT * FROM actions WHERE owner=? ORDER BY action_id", (owner,))
        return [self._public(dict(r)) for r in rows]

    @staticmethod
    def _public(a: dict) -> dict:
        return {"action_id": a["action_id"], "fingerprint": a["fingerprint"], "expires_at": a["expires_at"],
                "state": a["state"], "record": json.loads(a["args"]), "loan_id": a.get("loan_id")}

