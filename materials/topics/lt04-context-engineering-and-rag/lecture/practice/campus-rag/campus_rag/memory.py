"""Розділ 5: пам'ять розмови — SQLite за ключем сесії, вікно з підсумком, переписування запиту."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable

from .config import MEMORY_PATH

Chat = Callable[[list[dict]], str]


def _default_chat(messages: list[dict]) -> str:
    from .llm import chat

    return chat(messages).text


class SQLiteMemory:
    """Історія розмов. Кожна операція містить session_id: без нього розмови змішаються."""

    def __init__(self, path: str | Path = MEMORY_PATH):
        # check_same_thread=False: FastAPI обробляє запити в різних потоках
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS messages(
            session_id TEXT, turn INTEGER, role TEXT, content TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS summaries(
            session_id TEXT PRIMARY KEY, summary TEXT)""")

    def add(self, session_id: str, role: str, content: str) -> None:
        turn = self.count(session_id)
        self.db.execute("INSERT INTO messages VALUES (?,?,?,?)",
                        (session_id, turn, role, content))
        self.db.commit()

    def count(self, session_id: str) -> int:
        return self.db.execute("SELECT COUNT(*) FROM messages WHERE session_id=?",
                               (session_id,)).fetchone()[0]

    def recent(self, session_id: str, n: int = 6) -> list[dict]:
        rows = self.db.execute("""SELECT role, content FROM messages WHERE session_id=?
            ORDER BY turn DESC LIMIT ?""", (session_id, n)).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def all(self, session_id: str) -> list[dict]:
        return self.recent(session_id, n=-1)               # LIMIT -1 у SQLite — без обмеження

    def summary(self, session_id: str) -> str | None:
        row = self.db.execute("SELECT summary FROM summaries WHERE session_id=?",
                              (session_id,)).fetchone()
        return row[0] if row else None

    def set_summary(self, session_id: str, summary: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO summaries VALUES (?,?)", (session_id, summary))
        self.db.commit()

    def forget(self, session_id: str) -> None:
        """Видаляє розмову повністю: так виконують запит користувача на видалення даних."""
        self.db.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
        self.db.execute("DELETE FROM summaries WHERE session_id=?", (session_id,))
        self.db.commit()


SUMMARY_PROMPT = """Стисни розмову до 2–3 речень. Збережи мету користувача,
згадані факти й домовленості. Не додавай нічого, чого не було в розмові.

Попередній підсумок: {old}
Нові повідомлення:
{messages}"""


def format_dialogue(messages: list[dict]) -> str:
    names = {"user": "Користувач", "assistant": "Довідка", "system": "Система"}
    return "\n".join(f"{names.get(m['role'], m['role'])}: {m['content']}" for m in messages)


def update_summary(memory: SQLiteMemory, session_id: str, chat: Chat | None = None,
                   window: int = 6) -> None:
    """Коли розмова довша за вікно, стискає старші повідомлення в підсумок.

    Для простоти підсумок перераховується з усіх повідомлень, що випали з вікна.
    """
    history = memory.all(session_id)
    older = history[:-window]
    if not older:
        return
    prompt = SUMMARY_PROMPT.format(old=memory.summary(session_id) or "(немає)",
                                   messages=format_dialogue(older))
    memory.set_summary(session_id, (chat or _default_chat)([{"role": "user", "content": prompt}]).strip())


def build_history(memory: SQLiteMemory, session_id: str, window: int = 6) -> list[dict]:
    summary = memory.summary(session_id)          # None, якщо розмова коротка
    history = memory.recent(session_id, n=window)
    if summary:
        history.insert(0, {"role": "system", "content": f"Підсумок попередньої розмови: {summary}"})
    return history


REWRITE_PROMPT = """Перепиши останнє питання користувача так, щоб воно було зрозуміле
без попередньої розмови. Поверни лише переписане питання.

Розмова:
{history}

Останнє питання: {question}"""


def rewrite_query(memory: SQLiteMemory, session_id: str, question: str,
                  chat: Chat | None = None, window: int = 6) -> str:
    """Перетворює уточнення на самодостатній запит для пошуку.

    Якщо це перше питання розмови, переписувати нічого: запит повертається як є.
    Очікується, що поточне питання вже додано в пам'ять, тому його відкидаємо з історії.
    """
    history = memory.recent(session_id, n=window + 1)
    if history and history[-1] == {"role": "user", "content": question}:
        history = history[:-1]
    summary = memory.summary(session_id)
    if not history and not summary:
        return question
    if summary:
        history.insert(0, {"role": "system", "content": f"Підсумок попередньої розмови: {summary}"})
    prompt = REWRITE_PROMPT.format(history=format_dialogue(history), question=question)
    rewritten = (chat or _default_chat)([{"role": "user", "content": prompt}]).strip().strip("«»\"")
    return rewritten or question
