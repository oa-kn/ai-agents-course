"""Навчальна імітація системи перевізника «Рейка»: квитки, розклад, правила тарифу.

Це «зовнішня» система, з якою працюють інструменти. Вона вміє відтворювати збої:
fail("tickets", "down") — сервіс квитків недоступний, запит не дійшов;
fail("tickets", "timeout") — сервіс не відповів, результат невідомий.
exchange(...) змінює квиток — саме цю дію агент НЕ виконує сам (вона чекає підтвердження пасажира).
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

from .config import DATA_DIR

STATIONS = ("Київ", "Львів", "Одеса")


class ServiceDown(ConnectionError):
    """Запит не дійшов до сервісу: дії точно не було."""


class ServiceTimeout(TimeoutError):
    """Сервіс не відповів вчасно: що сталося, невідомо."""


def _load(name: str) -> dict:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@dataclass
class RailwayBackend:
    tickets: dict = field(default_factory=lambda: {t["ticket_id"]: t for t in _load("tickets.json")["tickets"]})
    trains: list = field(default_factory=lambda: _load("trains.json")["trains"])
    rules: list = field(default_factory=lambda: _load("tariff_rules.json")["rules"])
    failures: dict = field(default_factory=dict)            # операція → [режим, скільки разів]
    exchanges: list = field(default_factory=list)           # виконані обміни: (квиток, поїзд, дата)

    def fail(self, operation: str, mode: str, times: int = 1) -> None:
        if mode not in ("down", "timeout"):
            raise ValueError(mode)
        self.failures[operation] = [mode, times]

    def _maybe_fail(self, operation: str) -> None:
        mode, times = self.failures.get(operation, [None, 0])
        if times > 0:
            self.failures[operation][1] -= 1
            raise ServiceDown(operation) if mode == "down" else ServiceTimeout(operation)

    # --- читання --------------------------------------------------------------------------
    def ticket(self, ticket_id: str) -> dict | None:
        self._maybe_fail("tickets")
        t = self.tickets.get(ticket_id)
        return copy.deepcopy(t) if t else None

    def find_trains(self, from_station: str, to_station: str, day: str) -> list[dict]:
        self._maybe_fail("trains")
        return [copy.deepcopy(t) for t in self.trains
                if t["from"] == from_station and t["to"] == to_station and t["date"] == day]

    def search_rules(self, query: str, top_k: int) -> list[dict]:
        words = [w for w in query.lower().replace(",", " ").split() if len(w) > 2]
        scored = []
        for r in self.rules:
            haystack = " ".join([r["title"], r["text"], *r["keywords"]]).lower()
            score = sum(1 for w in words if w[:5] in haystack)
            if score:
                scored.append((score, r["rule_id"], r))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [{"rule_id": r["rule_id"], "title": r["title"], "text": r["text"]} for _, _, r in scored[:top_k]]

    # --- зміна стану ----------------------------------------------------------------------
    def exchange(self, ticket_id: str, train: str, day: str) -> dict:
        """Обміняти квиток на інший поїзд. Змінює стан: агент цього не робить без людини."""
        self._maybe_fail("tickets")
        t = self.tickets[ticket_id]
        t.update({"train": train, "date": day, "exchanged": True})
        self.exchanges.append((ticket_id, train, day))
        return copy.deepcopy(t)
