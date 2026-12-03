"""Тема 5, розділи 3 і 6: навчальне сховище звернень, імітація мережі до нього й адаптер.

`RequestsStore` грає роль зовнішньої системи деканату: SQLite, атомарні транзакції, ключі ідемпотентності.
`Network` — навчальна імітація каналу між застосунком і сховищем: можна «вимкнути» сховище
(запит не доходить) або «загубити відповідь» (запит виконано, відповіді немає). Це заміна справжніх
`httpx.ConnectError` і `httpx.ReadTimeout` з розділу 3.3, щоб збій можна було відтворити точно.
`RequestsAdapter` — інтеграційна межа: обмежене очікування, три результати, безпечні повідомлення.
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .tools import ToolResult

STATUSES = ("received", "in_review", "resolved", "rejected")
FIRST_NEW_ID = 4230                     # перше нове звернення — R-004230, як у розділі 3.6 лекції
SEED = [                                # (номер, студент, тема, текст, статус)
    ("R-004207", "S-1077", "certificate", "Довідка про результат перевірки на текстові збіги", "in_review"),
    ("R-004211", "S-2040", "topic_change", "Зміна теми кваліфікаційної роботи", "resolved"),
]


def canonical_json(data: dict) -> str:
    """Одна й та сама дія завжди дає той самий рядок: ключі впорядковано, без зайвих пробілів."""
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(data: dict) -> str:
    """Відбиток точних аргументів дії."""
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


class IdempotencyConflict(Exception):
    """Той самий ключ ідемпотентності, але інші аргументи."""


class RequestsStore:
    """«Зовнішня» система звернень. path=None — база в пам'яті (практика й тести).

    Сервіс FastAPI виконує обробники в різних потоках, тому з'єднання дозволено використовувати
    з будь-якого потоку (check_same_thread=False), а кожна операція виконується під замком:
    одночасні запити не перемішують транзакцій."""

    def __init__(self, path: str | Path | None = None, seed: bool = True):
        self.db = sqlite3.connect(":memory:" if path is None else str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS requests (
                request_id TEXT PRIMARY KEY, student_id TEXT NOT NULL, topic TEXT NOT NULL,
                text TEXT NOT NULL, status TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS idempotency (
                key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, request_id TEXT NOT NULL);
        """)
        if seed and self._count() == 0:
            with self.db:
                self.db.executemany("INSERT INTO requests VALUES (?, ?, ?, ?, ?)", SEED)

    def find(self, request_id: str) -> dict | None:
        with self.lock:
            return self._find(request_id)

    def _find(self, request_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM requests WHERE request_id = ?", (request_id,)).fetchone()
        return dict(row) if row else None

    def count(self, student_id: str | None = None) -> int:
        with self.lock:
            return self._count(student_id)

    def _count(self, student_id: str | None = None) -> int:
        if student_id is None:
            return self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM requests WHERE student_id = ?", (student_id,)).fetchone()[0]

    def rows(self, student_id: str) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(
            "SELECT request_id, topic, text, status FROM requests WHERE student_id = ? ORDER BY request_id",
            (student_id,))]

    def all_rows(self) -> list[dict]:
        """Усі звернення: номер, студент, статус (для стану практики)."""
        with self.lock:
            return [dict(r) for r in self.db.execute(
                "SELECT request_id, student_id, status FROM requests ORDER BY request_id")]

    def _next_id(self) -> str:
        last = self.db.execute("SELECT MAX(CAST(SUBSTR(request_id, 3) AS INTEGER)) FROM requests").fetchone()[0]
        return f"R-{max(FIRST_NEW_ID, (last or 0) + 1):06d}"

    def create(self, student_id: str, topic: str, text: str,
               idempotency_key: str | None = None) -> tuple[str, bool]:
        """Створює звернення. Повертає (номер, чи це повтор). Запис і ключ — в одній транзакції."""
        fp = fingerprint({"student_id": student_id, "topic": topic, "text": text})
        with self.lock, self.db:                                         # усе або нічого
            if idempotency_key is not None:
                seen = self.db.execute("SELECT * FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
                if seen and seen["fingerprint"] == fp:
                    return seen["request_id"], True                     # повтор: той самий результат
                if seen:
                    raise IdempotencyConflict(idempotency_key)          # той самий ключ, інші аргументи
            request_id = self._next_id()
            self.db.execute("INSERT INTO requests VALUES (?, ?, ?, ?, 'received')",
                            (request_id, student_id, topic, text))
            if idempotency_key is not None:
                self.db.execute("INSERT INTO idempotency VALUES (?, ?, ?)", (idempotency_key, fp, request_id))
        return request_id, False

    def close(self) -> None:
        with self.lock:
            self.db.close()


# --- імітація мережі --------------------------------------------------------------------

class StoreUnavailable(ConnectionError):
    """Запит не дійшов до сховища: дії точно не було (як httpx.ConnectError)."""


class ResponseLost(TimeoutError):
    """Запит дійшов і виконався, але відповіді немає (як httpx.ReadTimeout після відправлення)."""


@dataclass
class Network:
    """Канал до сховища. fail(mode, times) — наступні `times` запитів закінчаться збоєм `mode`."""

    mode: str = "ok"                      # "ok" | "down" | "lose_response"
    times: int = 0
    log: list[str] = field(default_factory=list)

    def fail(self, mode: str, times: int = 1) -> None:
        if mode not in ("down", "lose_response"):
            raise ValueError(mode)
        self.mode, self.times = mode, times

    def send(self, operation: str, call: Callable):
        mode = self.mode if self.times > 0 else "ok"
        if self.times > 0:
            self.times -= 1
        if mode == "down":
            self.log.append(f"{operation}: з'єднання не встановлено")
            raise StoreUnavailable(operation)
        result = call()                                                 # сховище виконує запит
        if mode == "lose_response":
            self.log.append(f"{operation}: виконано, але відповідь загубилася")
            raise ResponseLost(operation)
        self.log.append(f"{operation}: відповідь отримано")
        return result


# --- адаптер (інтеграційна межа) --------------------------------------------------------

class RequestsAdapter:
    """Перетворення, обмежене очікування, класифікація результату, безпечні повідомлення.

    Читання повторюється обмежено, з наростаючою паузою й випадковою складовою.
    Створення адаптер НЕ повторює сам: після невідомого результату це вирішує застосунок (actions.py).
    """

    def __init__(self, store: RequestsStore, network: Network | None = None, read_retries: int = 2,
                 base_delay: float = 0.2, sleep: Callable[[float], None] = time.sleep,
                 jitter: Callable[[], float] = random.random):
        self.store = store
        self.network = network or Network()
        self.read_retries = read_retries
        self.base_delay = base_delay
        self.sleep = sleep
        self.jitter = jitter
        self.delays: list[float] = []        # паузи між повторами — для показу в практиці

    def _pause(self, attempt: int) -> None:
        delay = self.base_delay * (2 ** attempt) * (0.5 + self.jitter())      # 2^n, множник 0,5…1,5
        self.delays.append(round(delay, 3))
        self.sleep(delay)

    def find(self, request_id: str) -> ToolResult:
        """Читання: повтор безпечний і для «немає з'єднання», і для «невідомо»."""
        for attempt in range(self.read_retries + 1):
            try:
                row = self.network.send(f"find {request_id}", lambda: self.store.find(request_id))
            except StoreUnavailable:
                outcome = ToolResult.failed("unavailable", "Сховище звернень тимчасово недоступне",
                                            retry_after_s=30)
            except ResponseLost:
                outcome = ToolResult.unknown("timeout", "Сховище не відповіло вчасно")
            else:
                if row is None:
                    return ToolResult.failed("not_found", "Звернення не знайдено")
                return ToolResult.ok(row)
            if attempt < self.read_retries:
                self._pause(attempt)
        return outcome

    def create(self, student_id: str, topic: str, text: str, idempotency_key: str | None) -> ToolResult:
        """Один запит на створення, без автоматичного повтору."""
        try:
            request_id, replayed = self.network.send(
                f"create key={idempotency_key or '—'}",
                lambda: self.store.create(student_id, topic, text, idempotency_key))
        except StoreUnavailable:
            return ToolResult.failed("unavailable", "Сховище звернень тимчасово недоступне; звернення не створено")
        except ResponseLost:
            return ToolResult.unknown("timeout", "Невідомо, чи створено звернення; стан перевіряється")
        except IdempotencyConflict:
            return ToolResult.failed("idempotency_key_conflict",
                                     "Ключ уже використано для іншої дії; потрібне нове підтвердження")
        return ToolResult.ok({"request_id": request_id, "status": "received", "replayed": replayed})
