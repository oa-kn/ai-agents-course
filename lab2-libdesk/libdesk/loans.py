"""Видачі книг: сховище SQLite, унікальна функція «строк повернення з джерелом правила»,
спільна змістова перевірка для ручного створення й пропозиції помічника, ідемпотентне створення."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import config

Category = Literal["textbook", "high_demand", "scientific", "fiction"]
ReaderId = Annotated[str, StringConstraints(pattern=r"^R-\d{4}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

TEXTBOOK_LIMIT = 15   # limits#home
OTHER_LIMIT = 5       # limits#home


class LoanIn(BaseModel):
    """Форма запису. Той самий клас — контракт інструмента propose_loan (див. tools.py)."""
    model_config = ConfigDict(extra="forbid")
    reader_id: ReaderId = Field(description="Читацький номер, формат R-1234")
    title: Title = Field(description="Назва книги")
    category: Category = Field(description="textbook — навчальна; high_demand — навчальна з підвищеним "
                                           "попитом; scientific — наукова; fiction — художня")


@dataclass
class RuleError(Exception):
    code: str
    message: str
    source: str | None = None   # фрагмент правила, на якому ґрунтується відмова

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "source": self.source}


# --- унікальна функція: строк повернення за чинною редакцією -----------------------------------

def load_editions(editions_dir: Path = config.EDITIONS_DIR) -> list[dict]:
    eds = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(editions_dir.glob("*.json"))]
    return sorted(eds, key=lambda e: e["valid_from"])


def edition_for(day: date, editions: list[dict]) -> dict:
    valid = [e for e in editions if date.fromisoformat(e["valid_from"]) <= day]
    if not valid:
        raise RuleError("no_rules", "Немає чинної редакції правил видачі на цю дату")
    return valid[-1]


def semester_end(day: date) -> date:
    if 2 <= day.month <= 6:
        return date(day.year, 6, 30)
    return date(day.year + (1 if day.month >= 7 else 0), 1, 31)


def due_date(category: str, issued_on: date, editions: list[dict]) -> tuple[date, str]:
    """(строк повернення, chunk_id правила). Редакція — чинна на дату видачі."""
    ed = edition_for(issued_on, editions)
    doc = f"loan-rules-{ed['version']}"
    values = ed["values"]
    if category == "textbook":
        return semester_end(issued_on), f"{doc}#textbooks"
    if category == "high_demand":
        return issued_on + timedelta(days=values["high_demand_days"]), f"{doc}#high-demand"
    return issued_on + timedelta(days=values["fiction_science_days"]), f"{doc}#fiction-science"


# --- сховище -------------------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS loans(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, loan_id TEXT UNIQUE, reader_id TEXT, title TEXT, category TEXT,
  issued_on TEXT, due_on TEXT, rule_chunk_id TEXT, created_by TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS idempotency(
  key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, loan_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS actions(
  action_id TEXT PRIMARY KEY, owner TEXT, role TEXT, tool TEXT, args TEXT, fingerprint TEXT,
  idempotency_key TEXT, created_at TEXT, expires_at TEXT, state TEXT, loan_id TEXT);
CREATE TABLE IF NOT EXISTS messages(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT, role TEXT, content TEXT);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Store:
    """Одне SQLite-сховище: видачі, ключі ідемпотентності, очікувані дії, історія розмов."""

    def __init__(self, path: str | Path = ":memory:", editions: list[dict] | None = None, today=date.today):
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self.editions = editions if editions is not None else load_editions()
        self.today = today

    def tx(self):
        return _Tx(self)

    # --- читання ---
    def list_loans(self, reader_id: str | None = None) -> list[dict]:
        sql, params = "SELECT * FROM loans", ()
        if reader_id:
            sql, params = sql + " WHERE reader_id=?", (reader_id,)
        return [_loan(r) for r in self.db.execute(sql + " ORDER BY seq", params)]

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM loans").fetchone()[0]

    # --- спільна змістова перевірка («значення») ---
    def check_loan(self, loan: LoanIn, today: date) -> None:
        rows = self.list_loans(loan.reader_id)
        overdue = [r for r in rows if date.fromisoformat(r["due_on"]) < today]
        if overdue:
            raise RuleError("reader_has_overdue",
                            f"У читача {loan.reader_id} прострочена видача {overdue[0]['loan_id']}: "
                            "нові книги видаються лише після повернення", "debts#overdue-block")
        if any(r["title"].casefold() == loan.title.casefold() for r in rows):
            raise RuleError("duplicate_loan", f"Книга «{loan.title}» уже видана читачу {loan.reader_id}")
        same_group = [r for r in rows if (r["category"] == "textbook") == (loan.category == "textbook")]
        limit = TEXTBOOK_LIMIT if loan.category == "textbook" else OTHER_LIMIT
        if len(same_group) >= limit:
            raise RuleError("limit_exceeded", f"Ліміт {limit} примірників для цієї групи вичерпано",
                            "limits#home")
        due_date(loan.category, today, self.editions)   # немає чинної редакції → RuleError

    # --- створення ---
    def create_loan(self, loan: LoanIn, created_by: str, *, idempotency_key: str | None = None,
                    fingerprint: str | None = None, issued_on: date | None = None) -> tuple[dict, bool]:
        """Повертає (видача, replayed). Видача й ключ — в одній транзакції."""
        with self.tx():
            return self.create_in_tx(loan, created_by, idempotency_key, fingerprint, issued_on)

    def create_in_tx(self, loan: LoanIn, created_by: str, idempotency_key: str | None,
                     fingerprint: str | None, issued_on: date | None = None) -> tuple[dict, bool]:
        """Тіло створення; викликати лише всередині self.tx()."""
        issued = issued_on or self.today()
        if idempotency_key:
            seen = self.db.execute("SELECT * FROM idempotency WHERE key=?", (idempotency_key,)).fetchone()
            if seen:
                if seen["fingerprint"] != fingerprint:
                    raise RuleError("idempotency_key_conflict", "Той самий ключ з іншими аргументами")
                row = self.db.execute("SELECT * FROM loans WHERE loan_id=?", (seen["loan_id"],)).fetchone()
                return _loan(row), True                       # повтор: той самий запис
        self.check_loan(loan, issued)                        # повторна змістова перевірка
        due, rule = due_date(loan.category, issued, self.editions)
        cur = self.db.execute(
            "INSERT INTO loans(reader_id,title,category,issued_on,due_on,rule_chunk_id,created_by,created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (loan.reader_id, loan.title, loan.category, issued.isoformat(), due.isoformat(), rule,
             created_by, utcnow().isoformat()))
        loan_id = f"L-{cur.lastrowid:04d}"
        self.db.execute("UPDATE loans SET loan_id=? WHERE seq=?", (loan_id, cur.lastrowid))
        if idempotency_key:   # PRIMARY KEY(key): другий такий самий insert відхилить сама база
            self.db.execute("INSERT INTO idempotency(key,fingerprint,loan_id) VALUES (?,?,?)",
                            (idempotency_key, fingerprint, loan_id))
        row = self.db.execute("SELECT * FROM loans WHERE loan_id=?", (loan_id,)).fetchone()
        return _loan(row), False

    # --- історія розмови помічника ---
    def add_message(self, user: str, role: str, content: str) -> None:
        with self.lock:
            self.db.execute("INSERT INTO messages(user,role,content) VALUES (?,?,?)", (user, role, content))

    def recent_messages(self, user: str, n: int = 8) -> list[dict]:
        rows = self.db.execute("SELECT role, content FROM messages WHERE user=? ORDER BY seq DESC LIMIT ?",
                               (user, n)).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


class _Tx:
    """BEGIN IMMEDIATE … COMMIT/ROLLBACK під замком: усе або нічого."""

    def __init__(self, store: Store):
        self.store = store

    def __enter__(self):
        self.store.lock.acquire()
        self.store.db.execute("BEGIN IMMEDIATE")
        return self.store.db

    def __exit__(self, exc_type, exc, tb):
        try:
            self.store.db.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.store.lock.release()
        return False


def _loan(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("loan_id", "reader_id", "title", "category", "issued_on", "due_on",
                                "rule_chunk_id", "created_by")}
