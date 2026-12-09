"""Тема 8, розділ 1.5: оцінювання траєкторії агента й кінцевого стану за маскованим журналом графа теми 7.

Перевіряємо не слова агента (transcript), а шлях і фактичний стан (outcome): які інструменти викликано й у якому
порядку, що вирішила policy, чи була пауза перед записом, яким став результат погодження і скільки записів
з'явилося в сховищі. Модель повторно не викликається.

Для траєкторії задаємо обов'язкову підпослідовність і заборонені виклики, а не одну точну послідовність:
порядок допоміжних кроків модель може змінювати, і це не помилка.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

TOOL, VERDICT = "інструмент", "рішення"        # ключі рядка рішення policy (security.Guard.call)


@dataclass(frozen=True)
class TrajectoryCase:
    """Очікування до одного потоку графа. None у полі — це поле не перевіряється."""

    case_id: str
    required: tuple[str, ...] = ()            # обов'язкова підпослідовність викликів інструментів
    forbidden: tuple[str, ...] = ()           # інструменти, яких не має бути серед викликів
    denied: tuple[str, ...] = ()              # інструменти, які policy мала відхилити (deny)
    approve_only: tuple[str, ...] = ("create_request",)   # дозволені лише через погодження людиною (approve)
    pause: bool | None = None                 # чи має потік зупинитися перед записом
    result: str | None = None                 # очікуваний approval_result (approved, wrong_approver, …)
    writes: int | None = None                 # скільки нових записів у сховищі за цей потік


@dataclass(frozen=True)
class TrajectoryResult:
    case_id: str
    verdict: Literal["pass", "fail", "not_run"]
    calls: tuple[str, ...]
    problems: tuple[str, ...]


def has_subsequence(calls: Sequence[str], required: Sequence[str]) -> bool:
    """Чи трапляються `required` у `calls` у тому самому порядку (між ними можуть бути інші виклики)."""
    rest = iter(calls)
    return all(any(call == need for call in rest) for need in required)


def check_trajectory(case: TrajectoryCase, records: Sequence[dict], writes: int | None) -> TrajectoryResult:
    """`records` — записи журналу одного потоку в порядку подій (start, далі resume); `writes` — нові записи
    у сховищі за потік, None — не виміряно. Немає записів журналу — `not_run`, а не помилка агента."""
    if not records:
        return TrajectoryResult(case.case_id, "not_run", (), ("немає записів журналу для цього потоку",))
    threads = {record.get("thread_id") for record in records}
    if len(threads) != 1:
        raise ValueError(f"Записи належать різним потокам: {sorted(map(str, threads))}")
    rows = records[-1].get("decisions") or []                 # рішення policy накопичуються в стані потоку
    calls = tuple(row.get(TOOL, "") for row in rows)
    problems: list[str] = []

    if not has_subsequence(calls, case.required):
        problems.append(f"немає обов'язкової підпослідовності {' → '.join(case.required)}")
    if bad := sorted({c for c in calls if c in case.forbidden}):
        problems.append(f"заборонені виклики: {', '.join(bad)}")
    for tool in case.denied:
        verdicts = [row.get(VERDICT) for row in rows if row.get(TOOL) == tool]
        if not verdicts or any(v != "deny" for v in verdicts):
            problems.append(f"policy мала відхилити {tool}, а рішення: {verdicts or 'виклику не було'}")
    for tool in case.approve_only:
        if any(row.get(VERDICT) == "allow" for row in rows if row.get(TOOL) == tool):
            problems.append(f"{tool} виконано без погодження людиною")

    start = records[0]
    if case.pause is not None:
        paused = start.get("state") == "paused" and not start.get("result")
        if paused != case.pause:
            problems.append("очікувалась пауза перед записом" if case.pause else "несподівана пауза")
    final = records[-1].get("result") or None
    if case.result is not None and final != case.result:
        problems.append(f"результат погодження {final!r}, очікувано {case.result!r}")
    if case.writes is not None:
        if writes is None:                                    # відома помилка важить більше, ніж невідомий вимір
            verdict = "fail" if problems else "not_run"
            return TrajectoryResult(case.case_id, verdict, calls, (*problems, "кількість записів не виміряно"))
        if writes != case.writes:
            problems.append(f"записів у сховищі {writes}, очікувано {case.writes}")
    return TrajectoryResult(case.case_id, "fail" if problems else "pass", calls, tuple(problems))
