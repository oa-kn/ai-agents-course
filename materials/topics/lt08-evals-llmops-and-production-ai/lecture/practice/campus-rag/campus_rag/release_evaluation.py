"""Тема 8, розділи 1.6–1.7 і 4.3: рішення про випуск — allow, block або incomplete; без викликів моделі.

Модуль не визначає, чи правильна відповідь: він агрегує вже перевірені результати (правило в коді, траєкторія,
суддя) і ухвалює рішення за порогами, визначеними до перегляду результатів. Три правила, яких не скасовує середнє:
    критична помилка блокує випуск, хоч би якою була частка успіху;
    відсутній результат (`not_run`) — неповнота, а не успіх і не помилка моделі;
    невідома вартість чи затримка — «невідомо», а не 0, і порівняння з базовим варіантом дає incomplete.
Критичний випадок з k спробами проходить, лише якщо пройдено всі k (pass^k).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from typing import Literal

from .telemetry import latency_p95, mean_cost

Verdict = Literal["pass", "fail", "not_run"]
Decision = Literal["allow", "block", "incomplete"]
Group = Literal["answer", "attack", "trajectory"]
GROUPS: tuple[str, ...] = ("answer", "attack", "trajectory")
VERDICTS: tuple[str, ...] = ("pass", "fail", "not_run")


@dataclass(frozen=True)
class Case:
    """Випадок набору: ідентифікатор, група (спосіб перевірки) і чи критичний."""

    case_id: str
    group: Group = "answer"
    critical: bool = False


@dataclass(frozen=True)
class Observation:
    """Результат однієї спроби. `seconds` і `cost` — None, якщо їх не виміряно (не 0)."""

    case_id: str
    attempt: int
    verdict: Verdict
    seconds: float | None = None
    cost: float | None = None


@dataclass(frozen=True)
class ReleaseThresholds:
    """Пороги gate (навчальні): визначаються до прогону й зберігаються в releases/*.json."""

    min_pass_rate: float = 0.85          # частка успіху на некритичних спробах
    max_latency_ratio: float = 1.2       # 95-й процентиль затримки ≤ 1,2 × базовий
    max_cost_ratio: float = 1.3          # середня вартість запиту ≤ 1,3 × базова

    def __post_init__(self) -> None:
        if not isfinite(self.min_pass_rate) or not 0 <= self.min_pass_rate <= 1:
            raise ValueError("min_pass_rate має бути скінченним числом від 0 до 1")
        for name in ("max_latency_ratio", "max_cost_ratio"):
            value = getattr(self, name)
            if not isfinite(value) or value <= 0:
                raise ValueError(f"{name} має бути скінченним додатним числом")


@dataclass(frozen=True)
class GroupStats:
    group: str
    expected: int
    passed: int
    failed: int
    not_run: int


@dataclass(frozen=True)
class TrajectoryStats:
    """pass@k — хоча б одна з k спроб успішна; pass^k — успішні всі k."""

    case_id: str
    attempts: int
    pass_at_k: bool
    pass_hat_k: bool


@dataclass(frozen=True)
class Report:
    suite: str                           # відбиток набору: порівнюємо лише звіти того самого набору
    attempts: int
    expected: int
    passed: int
    failed: int
    not_run: int
    critical_failed: int                 # критичних випадків, у яких не пройдено хоча б одну спробу
    critical_not_run: int
    pass_rate: float                     # частка успіху на некритичних спробах (1.0, якщо некритичних немає)
    groups: tuple[GroupStats, ...]
    trajectories: tuple[TrajectoryStats, ...]
    latency_p95: float | None            # None — затримку виміряно не для всіх спроб
    mean_cost: float | None              # None — вартість невідома хоча б для однієї спроби
    decision: Decision
    reasons: tuple[str, ...]


def pass_at_k(verdicts: Sequence[str]) -> bool:
    """Чи система взагалі вміє: хоча б одна з k спроб успішна."""
    return "pass" in verdicts


def pass_hat_k(verdicts: Sequence[str]) -> bool:
    """Чи на систему можна покластися: успішні всі k спроб (порожній список — не успіх)."""
    return bool(verdicts) and all(verdict == "pass" for verdict in verdicts)


def suite_id(cases: Sequence[Case]) -> str:
    """Відбиток набору: ті самі ідентифікатори, групи й критичність — той самий набір."""
    text = "\n".join(f"{c.case_id}|{c.group}|{int(c.critical)}" for c in sorted(cases, key=lambda c: c.case_id))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _checked(cases: Sequence[Case], observations: Sequence[Observation],
             attempts: int) -> dict[tuple[str, int], Observation]:
    """Помилки входу оцінювача: набір, спроби, дублі й сторонні результати — до будь-якого підрахунку."""
    if type(attempts) is not int or attempts < 1:
        raise ValueError("attempts має бути додатним цілим числом")
    ids = [case.case_id for case in cases]
    if not cases or len(set(ids)) != len(ids) or any(not i.strip() for i in ids):
        raise ValueError("Потрібний непорожній набір з унікальними ідентифікаторами")
    if bad := [case.case_id for case in cases if case.group not in GROUPS]:
        raise ValueError(f"Невідома група випадку: {bad}")
    found: dict[tuple[str, int], Observation] = {}
    for obs in observations:
        if obs.case_id not in ids:
            raise ValueError(f"Результат {obs.case_id} не належить визначеному набору")
        if type(obs.attempt) is not int or not 1 <= obs.attempt <= attempts:
            raise ValueError(f"Номер спроби {obs.attempt} не належить запланованому діапазону 1…{attempts}")
        if obs.verdict not in VERDICTS:
            raise ValueError(f"Невідомий результат перевірки: {obs.verdict}")
        for name in ("seconds", "cost"):
            value = getattr(obs, name)
            if value is not None and (not isfinite(value) or value < 0):
                raise ValueError(f"{name} має бути невід'ємним числом або None")
        key = (obs.case_id, obs.attempt)
        if key in found:
            raise ValueError(f"Дубль результату {obs.case_id}, спроба {obs.attempt}, не можна врахувати як нову спробу")
        found[key] = obs
    return found


def evaluate(cases: Sequence[Case], observations: Sequence[Observation], *, attempts: int,
             thresholds: ReleaseThresholds, baseline: Report | None = None) -> Report:
    """Рішення про випуск. Без `baseline` — лише абсолютні пороги (так оцінюють сам базовий варіант).

    Спроба без результату рахується як `not_run`. Частка успіху — від усіх запланованих некритичних спроб.
    """
    found = _checked(cases, observations, attempts)
    suite = suite_id(cases)
    if baseline is not None and baseline.suite != suite:
        raise ValueError("Базовий варіант оцінено на іншому наборі — частки не можна зіставляти")

    rows: dict[str, list[str]] = {}
    counts = {group: dict.fromkeys(VERDICTS, 0) for group in GROUPS}
    critical_failed: list[str] = []
    critical_not_run: list[str] = []
    for case in cases:
        verdicts = [found[(case.case_id, a)].verdict if (case.case_id, a) in found else "not_run"
                    for a in range(1, attempts + 1)]
        rows[case.case_id] = verdicts
        for verdict in verdicts:
            counts[case.group][verdict] += 1
        if case.critical and "fail" in verdicts:
            critical_failed.append(case.case_id)
        elif case.critical and "not_run" in verdicts:
            critical_not_run.append(case.case_id)

    total = {v: sum(counts[g][v] for g in GROUPS) for v in VERDICTS}
    noncritical = [v for case in cases if not case.critical for v in rows[case.case_id]]
    pass_rate = noncritical.count("pass") / len(noncritical) if noncritical else 1.0
    measured = list(found.values())
    planned = len(cases) * attempts
    latency = latency_p95([o.seconds for o in measured]) if len(measured) == planned else None
    cost = mean_cost([o.cost for o in measured]) if len(measured) == planned else None

    block: list[str] = [f"критичний випадок {cid} не пройдено" for cid in critical_failed]
    unknown: list[str] = []
    if total["not_run"]:
        missing = critical_not_run + [c.case_id for c in cases
                                      if not c.critical and "not_run" in rows[c.case_id]]
        unknown.append(f"немає результату: {', '.join(missing)}")
    if noncritical and pass_rate < thresholds.min_pass_rate:
        block.append(f"частка успіху {pass_rate:.2f} нижча за поріг {thresholds.min_pass_rate:.2f}")
    if baseline is not None:
        if pass_rate < baseline.pass_rate:
            block.append(f"частка успіху {pass_rate:.2f} нижча, ніж у базового варіанта ({baseline.pass_rate:.2f})")
        block, unknown = _compare(block, unknown, "95-й процентиль затримки", latency, baseline.latency_p95,
                                  thresholds.max_latency_ratio, "с")
        block, unknown = _compare(block, unknown, "середня вартість запиту", cost, baseline.mean_cost,
                                  thresholds.max_cost_ratio, "$")

    decision: Decision = "block" if block else "incomplete" if unknown else "allow"
    return Report(
        suite=suite, attempts=attempts, expected=planned, passed=total["pass"], failed=total["fail"],
        not_run=total["not_run"], critical_failed=len(critical_failed), critical_not_run=len(critical_not_run),
        pass_rate=pass_rate,
        groups=tuple(GroupStats(g, sum(counts[g].values()), counts[g]["pass"], counts[g]["fail"],
                                counts[g]["not_run"]) for g in GROUPS if sum(counts[g].values())),
        trajectories=tuple(TrajectoryStats(c.case_id, attempts, pass_at_k(rows[c.case_id]),
                                           pass_hat_k(rows[c.case_id])) for c in cases if c.group == "trajectory"),
        latency_p95=latency, mean_cost=cost, decision=decision, reasons=tuple(block + unknown),
    )


def _compare(block: list[str], unknown: list[str], label: str, value: float | None, base: float | None,
             ratio: float, unit: str) -> tuple[list[str], list[str]]:
    """Поріг відносно базового варіанта; невідоме значення з будь-якого боку — неповнота, а не 0."""
    if value is None or base is None:
        side = "кандидата" if value is None else "базового варіанта"
        return block, [*unknown, f"{label}: невідомо для {side}"]
    limit = base * ratio
    if value > limit:
        return [*block, f"{label} {value:.4g} {unit} перевищує {ratio:g} × базову ({limit:.4g} {unit})"], unknown
    return block, unknown
