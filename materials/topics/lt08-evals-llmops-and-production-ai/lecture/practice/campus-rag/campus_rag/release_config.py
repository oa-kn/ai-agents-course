"""Тема 8, розділ 4: конфігурація випуску, активна й попередня версії, відкат, інцидент.

Версія «Кампусу» — це не лише код, а й prompt, модель і маршрут провайдера, версія індексу й корпусу, правила
policy, ліміти, схема стану. `ReleaseConfig` фіксує все разом (файли `releases/*.json`); `ReleaseStore` зберігає
в папці стану, яка версія активна, яка попередня, хто й коли випустив і на підставі якого звіту.

Правила, на яких тримається випуск:
- випуск — лише після рішення `allow` і лише в ролі `staff` (як і в темі 7, роль бере демо-сесія — це імітація
  перевіреної сесії, а не автентифікація);
- відкат — заздалегідь перевірена операція, а не ручне редагування: перед ним `check_compatible` звіряє схему
  стану й версію індексу, щоб паузи, які чекають погодження, продовжилися на попередній версії;
- інцидент записується з причиною, номерами запитів і рішенням; онлайн-перевірка (`OnlineMonitor`) відкриває його,
  коли серед останніх N запитів забагато помилок.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .release_evaluation import ReleaseThresholds

RELEASES_DIR = Path(__file__).resolve().parent.parent / "releases"


class ReleaseError(Exception):
    """Випуск або відкат відхилено; `reason` — пояснення для панелі «Випуск» і журналу."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class OnlineCheck:
    """Онлайн-перевірка після випуску: `max_failures` помилок серед останніх `window` запитів → інцидент."""

    window: int = 5
    max_failures: int = 3

    def __post_init__(self) -> None:
        if not 1 <= self.max_failures <= self.window:
            raise ValueError("max_failures має бути від 1 до window")


@dataclass(frozen=True)
class ReleaseConfig:
    """Усе, що разом становить версію. Змінилося хоч одне поле — це вже інша версія."""

    version: str
    description: str
    prompt_base: str                     # звідки базовий prompt: security.SECURE_SYSTEM теми 7
    prompt_addendum: str                 # що додає ця версія до базового prompt ("" — нічого)
    provider: str                        # маршрут провайдера: openai | openrouter
    model: str
    index_version: str                   # версія індексу (корпус, модель векторів, фільтр чинності)
    validity_filter: bool                # фільтр чинності редакцій теми 4
    policy: str                          # версія правил policy
    budget: str                          # ліміти виконання (CHAT_BUDGET теми 6)
    state_schema: int                    # схема стану графа: від неї залежить, чи продовжаться паузи
    thresholds: ReleaseThresholds = field(default_factory=ReleaseThresholds)
    online: OnlineCheck = field(default_factory=OnlineCheck)

    @classmethod
    def from_dict(cls, data: Mapping) -> "ReleaseConfig":
        data = dict(data)
        data["thresholds"] = ReleaseThresholds(**data.get("thresholds", {}))
        data["online"] = OnlineCheck(**data.get("online", {}))
        return cls(**data)

    def to_dict(self) -> dict:
        return asdict(self)


def load_releases(folder: Path = RELEASES_DIR) -> dict[str, ReleaseConfig]:
    """Усі `releases/*.json`; назва файлу має збігатися з полем version (інакше — помилка конфігурації)."""
    configs: dict[str, ReleaseConfig] = {}
    for path in sorted(folder.glob("*.json")):
        config = ReleaseConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))
        if config.version != path.stem:
            raise ValueError(f"{path.name}: version {config.version!r} не збігається з назвою файлу")
        configs[config.version] = config
    return configs


def check_compatible(target: ReleaseConfig, current: ReleaseConfig,
                     available_indexes: Iterable[str] | None = None) -> list[str]:
    """Причини, чому на `target` не можна перейти зі збереженим станом `current`; порожній список — можна."""
    problems = []
    if target.state_schema != current.state_schema:
        problems.append(f"схема стану {current.state_schema} → {target.state_schema}: паузи, що чекають "
                        "погодження, не продовжаться")
    if available_indexes is not None and target.index_version not in set(available_indexes):
        problems.append(f"індексу {target.index_version} немає серед доступних")
    return problems


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ReleaseStore:
    """Активна й попередня версії, історія випусків та інциденти — у `release_state.json` папки стану."""

    def __init__(self, folder: Path, configs: Mapping[str, ReleaseConfig], *, initial: str = "campus-7.0",
                 available_indexes: Iterable[str] | None = None, now=utc_now):
        self.path = Path(folder) / "release_state.json"
        self.configs = dict(configs)
        self.available_indexes = None if available_indexes is None else set(available_indexes)
        self.now = now
        self.lock = threading.Lock()
        if initial not in self.configs:
            raise ValueError(f"Початкової версії {initial} немає серед конфігурацій")
        if not self.path.is_file():
            self._save({"active": initial, "previous": None, "activated_at": self.now(), "activated_by": "init",
                        "report": None, "history": [], "incidents": []})

    # --- стан ---------------------------------------------------------------------------------------

    def state(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, state: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)                       # атомарна заміна: файл ніколи не буває напівзаписаним

    def active(self) -> ReleaseConfig:
        return self.configs[self.state()["active"]]

    def previous(self) -> ReleaseConfig | None:
        name = self.state()["previous"]
        return self.configs[name] if name else None

    # --- випуск і відкат ------------------------------------------------------------------------------

    def activate(self, version: str, decision: str, *, role: str, user: str, report_id: str | None = None) -> dict:
        """Випустити `version`: лише `staff`, лише після `allow`, лише сумісну зі збереженим станом."""
        if role != "staff":
            raise ReleaseError("випускати може лише роль staff")
        if version not in self.configs:
            raise ReleaseError(f"невідома версія {version}")
        if decision != "allow":
            raise ReleaseError(f"рішення gate — {decision}, а випуск можливий лише після allow")
        with self.lock:
            state = self.state()
            if state["active"] == version:
                raise ReleaseError(f"{version} уже активна")
            problems = check_compatible(self.configs[version], self.configs[state["active"]],
                                        self.available_indexes)
            if problems:
                raise ReleaseError("; ".join(problems))
            entry = {"action": "activate", "from": state["active"], "to": version, "at": self.now(), "by": user,
                     "report": report_id}
            state.update(previous=state["active"], active=version, activated_at=entry["at"], activated_by=user,
                         report=report_id, history=[*state["history"], entry])
            self._save(state)
            return entry

    def rollback(self, *, role: str, user: str, reason: str = "") -> dict:
        """Повернути попередню версію, якщо вона є й сумісна зі збереженим станом; інакше активна не змінюється."""
        if role != "staff":
            raise ReleaseError("відкат може зробити лише роль staff")
        with self.lock:
            state = self.state()
            if not state["previous"]:
                raise ReleaseError("немає попередньої версії — відкатувати нікуди")
            target, current = self.configs[state["previous"]], self.configs[state["active"]]
            problems = check_compatible(target, current, self.available_indexes)
            if problems:
                raise ReleaseError("відкат відхилено: " + "; ".join(problems))
            entry = {"action": "rollback", "from": current.version, "to": target.version, "at": self.now(),
                     "by": user, "reason": reason}
            state.update(active=target.version, previous=current.version, activated_at=entry["at"],
                         activated_by=user, report=None, history=[*state["history"], entry])
            self._save(state)
            return entry

    # --- інциденти ------------------------------------------------------------------------------------

    def record_incident(self, reason: str, request_ids: list[str], decision: str = "") -> dict:
        with self.lock:
            state = self.state()
            incident = {"id": f"INC-{len(state['incidents']) + 1:03d}", "release": state["active"],
                        "at": self.now(), "reason": reason, "requests": list(request_ids), "decision": decision}
            state["incidents"] = [*state["incidents"], incident]
            self._save(state)
            return incident

    def resolve_incident(self, incident_id: str, decision: str) -> dict:
        with self.lock:
            state = self.state()
            for incident in state["incidents"]:
                if incident["id"] == incident_id:
                    incident["decision"] = decision
                    self._save(state)
                    return incident
        raise ReleaseError(f"інциденту {incident_id} не знайдено")


class OnlineMonitor:
    """Ковзне вікно останніх запитів активної версії. `observe` повертає інцидент, коли поріг досягнуто."""

    def __init__(self, store: ReleaseStore):
        self.store = store
        self.window: deque[tuple[str, bool]] = deque()
        self.release = store.active().version

    def observe(self, request_id: str, ok: bool) -> dict | None:
        config = self.store.active()
        if config.version != self.release:                # нова активна версія — нове вікно
            self.window.clear()
            self.release = config.version
        self.window.append((request_id, ok))
        while len(self.window) > config.online.window:
            self.window.popleft()
        failed = [rid for rid, good in self.window if not good]
        if len(failed) < config.online.max_failures:
            return None
        self.window.clear()                               # один інцидент на серію, а не на кожен наступний запит
        return self.store.record_incident(
            f"{len(failed)} з останніх {config.online.window} запитів завершилися помилкою", failed)
