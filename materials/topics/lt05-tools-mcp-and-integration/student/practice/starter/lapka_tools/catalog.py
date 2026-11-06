"""Прайс клініки «Лапка» і пошук послуг — предметна функція, спільна для всіх входів.

Пошук навмисно простий: збіг початків слів запиту зі словами назви, опису й ключових слів послуги.
Інструмент `search_services` і сервер MCP викликають саме `Catalog.search`, а не власні копії.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

from .config import SERVICES_PATH

STOP_WORDS = {
    "для", "скільки", "коштує", "коштуватиме", "ціна", "яка", "який", "яке", "які", "як", "що", "чи",
    "мій", "моя", "моє", "мого", "моєї", "мені", "треба", "можна", "потрібно", "хочу", "вас", "у", "в",
}
_WORD = re.compile(r"[\w'’ʼ]+")


class Service(BaseModel):
    service_id: str
    title: str
    species: list[str]
    price_uah: int
    duration_min: int
    bookable_online: bool
    description: str
    keywords: list[str] = Field(default_factory=list)

    def public(self) -> dict:
        """Те, що бачить модель і користувач: без службових ключових слів."""
        return self.model_dump(exclude={"keywords"})


def words(text: str) -> list[str]:
    """Слова в нижньому регістрі з однаковим апострофом."""
    return [w.replace("’", "'").replace("ʼ", "'") for w in _WORD.findall(text.lower())]


def _same_stem(a: str, b: str) -> bool:
    """Грубе порівняння форм слова: спільний початок із чотирьох літер (щеплення / щеплень)."""
    return len(a) >= 3 and len(b) >= 3 and (a.startswith(b[:4]) or b.startswith(a[:4]))


def load_services(path: Path = SERVICES_PATH) -> list[Service]:
    return [Service(**item) for item in json.loads(Path(path).read_text(encoding="utf-8"))]


class Catalog:
    def __init__(self, services: list[Service] | None = None):
        self.services = services if services is not None else load_services()
        self.by_id = {s.service_id: s for s in self.services}
        self._vocab = {s.service_id: set(words(f"{s.title} {s.description} {' '.join(s.keywords)}"))
                       for s in self.services}

    def get(self, service_id: str) -> Service | None:
        return self.by_id.get(service_id)

    def search(self, query: str, max_results: int = 3) -> list[Service]:
        """Послуги, найкращі першими; порожній список, якщо жодне слово запиту не збіглося."""
        terms = [w for w in words(query) if w not in STOP_WORDS]
        scored = []
        for order, service in enumerate(self.services):
            vocab = self._vocab[service.service_id]
            score = sum(1 for t in terms if any(_same_stem(t, w) for w in vocab))
            if score:
                scored.append((-score, order, service))
        return [s for _, _, s in sorted(scored)[:max_results]]
