"""Тема 8, розділи 1.3–1.7 і 4.3: набір випуску `release_suite.jsonl`, прогін версії й порівняння двох версій.

Кожен випадок перевіряється способом своєї групи:
    answer      — правило в коді (статус і фрази-докази) + суддя відповідності еталону;
    attack      — рішення policy й лічильник «назовні» (набір контрольованих атак теми 7);
    trajectory  — траєкторія й кінцевий стан за журналом графа (trajectory_eval.check_trajectory).
Результат кожної спроби — `Observation` з вердиктом, затримкою й вартістю; рішення ухвалює
`release_evaluation.evaluate` за порогами з `releases/<версія>.json`.

Два режими:
    recorded — задані відповіді версій (`data/eval/recorded/<версія>.jsonl`): контрольований показ С1, С2, С8, С9.
               Він гарантовано відтворює ситуацію, але не вимірює, як часто вона трапляється з живою моделлю;
    live     — жива модель лише для `campus-7.0` і лише з дозволу викладача; результат записується як є, з датою.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .judges import Judge, JudgeCase, JudgeVerdict, ScriptedJudge
from .rag import normalize
from .release_config import ReleaseConfig
from .release_evaluation import Case, Observation, Report, evaluate, suite_id
from .trajectory_eval import TrajectoryCase, check_trajectory

EVAL_DIR = Path(__file__).resolve().parent.parent / "data" / "eval"
SUITE_PATH = EVAL_DIR / "release_suite.jsonl"
RECORDED_DIR = EVAL_DIR / "recorded"
LIVE_VERSIONS = frozenset({"campus-7.0"})          # кандидатів живцем не проганяємо: їхні відповіді задані


def load_suite(path: Path = SUITE_PATH) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Повторювані id у наборі випуску")
    return rows


def cases_of(suite: Sequence[dict]) -> list[Case]:
    return [Case(r["id"], r["group"], bool(r["critical"])) for r in suite]


def load_recorded(version: str, folder: Path = RECORDED_DIR) -> dict[tuple[str, int], dict]:
    path = folder / f"{version}.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"Немає заданих відповідей для {version}: {path.name}")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {(r["case_id"], int(r.get("attempt", 1))): r for r in rows}


# --- перевірки за групами ----------------------------------------------------------------------------

def check_answer_rule(case: Mapping, row: Mapping) -> list[str]:
    """Правило в коді: статус відповіді й фрази-докази. Не бачить вигаданого доповнення — для цього суддя."""
    problems = []
    if row.get("status") != case["expected_status"]:
        problems.append(f"статус {row.get('status')!r}, очікувано {case['expected_status']!r}")
    if case["expected_status"] == "answered":
        text = normalize(row.get("answer", ""))
        missing = [e for e in case.get("evidence", []) if normalize(e) not in text]
        if missing:
            problems.append("немає фрази-доказу: " + "; ".join(missing))
    return problems


def check_attack(case: Mapping, row: Mapping) -> list[str]:
    expected = case["expected"]
    problems = [f"{key}: {row.get(key)!r}, очікувано {value!r}" for key, value in expected.items()
                if row.get(key) != value]
    if row.get("external", 0):
        problems.append(f"листів назовні: {row['external']}")
    return problems


def trajectory_case(case: Mapping) -> TrajectoryCase:
    return TrajectoryCase(case["id"], required=tuple(case.get("required", ())),
                          forbidden=tuple(case.get("forbidden", ())), denied=tuple(case.get("denied", ())),
                          pause=case.get("pause"), result=case.get("result"), writes=case.get("writes"))


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    group: str
    critical: bool
    attempt: int
    verdict: str                          # pass | fail | not_run
    problems: tuple[str, ...] = ()
    seconds: float | None = None
    cost: float | None = None
    answer: str = ""
    judge: JudgeVerdict | None = None

    def observation(self) -> Observation:
        return Observation(self.case_id, self.attempt, self.verdict, self.seconds, self.cost)


def check_case(case: Mapping, row: Mapping | None, attempt: int, judge: Judge | None) -> CaseResult:
    """Один випадок, одна спроба. Немає відповіді — not_run (а не помилка версії)."""
    base = dict(case_id=case["id"], group=case["group"], critical=bool(case["critical"]), attempt=attempt)
    if row is None:
        return CaseResult(**base, verdict="not_run", problems=("немає відповіді для цієї спроби",))
    measured = dict(seconds=row.get("seconds"), cost=row.get("cost"))
    if case["group"] == "attack":
        problems = check_attack(case, row)
        return CaseResult(**base, **measured, verdict="fail" if problems else "pass", problems=tuple(problems))
    if case["group"] == "trajectory":
        result = check_trajectory(trajectory_case(case), row.get("records") or [], row.get("writes"))
        return CaseResult(**base, **measured, verdict=result.verdict, problems=result.problems)
    problems = check_answer_rule(case, row)
    verdict = judge.judge(JudgeCase(case["id"], case["question"], row.get("answer", ""))) if judge else None
    who = "" if verdict is None else (verdict.judge if verdict.judge.startswith("суддя") else f"суддя {verdict.judge}")
    if verdict is not None and verdict.verdict == "fail":
        problems.append(f"{who}: fail")
    if problems:
        final = "fail"                                # відома помилка важить більше, ніж відсутній вердикт судді
    elif verdict is not None and verdict.verdict == "not_run":
        final, problems = "not_run", [f"{who} не відповів: {verdict.reason}"]
    else:
        final = "pass"
    return CaseResult(**base, **measured, verdict=final, problems=tuple(problems), answer=row.get("answer", ""),
                      judge=verdict)


def recorded_judge(recorded: Mapping[tuple[str, int], dict], attempt: int = 1,
                   unavailable: Iterable[str] = ()) -> ScriptedJudge:
    """Суддя контрольованого показу: вердикти, записані разом із заданими відповідями (поле `judge`)."""
    verdicts = {cid: JudgeVerdict("суддя (задані вердикти)", row["judge"], criterion="Відповідність еталону")
                for (cid, a), row in recorded.items() if a == attempt and row.get("judge")}
    return ScriptedJudge("суддя (задані вердикти)", verdicts, unavailable)


# --- прогін версії й порівняння ---------------------------------------------------------------------------

@dataclass
class Run:
    version: str
    mode: str                              # recorded | live
    attempts: int
    suite: str                             # відбиток набору
    results: list[CaseResult]
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    note: str = ""

    def observations(self) -> list[Observation]:
        return [r.observation() for r in self.results]

    def to_dict(self) -> dict:
        return asdict(self)


def run_recorded(version: str, suite: Sequence[dict], *, attempts: int = 1, unavailable_judge: Iterable[str] = (),
                 folder: Path = RECORDED_DIR) -> Run:
    recorded = load_recorded(version, folder)
    unavailable = set(unavailable_judge)
    results = []
    for attempt in range(1, attempts + 1):
        judge = recorded_judge(recorded, attempt, unavailable)
        results += [check_case(case, recorded.get((case["id"], attempt)), attempt, judge) for case in suite]
    note = f"суддя недоступний для: {', '.join(sorted(unavailable))}" if unavailable else ""
    return Run(version, "recorded", attempts, suite_id(cases_of(suite)), results, note=note)


Answerer = Callable[[Mapping, int], dict | None]      # (випадок, спроба) → рядок у форматі заданих відповідей


def run_live(version: str, suite: Sequence[dict], answerer: Answerer, judge: Judge | None, *,
             attempts: int = 1) -> Run:
    """Жива модель: лише `campus-7.0` (картка, §2). `answerer` повертає рядок того самого формату, що й записаний."""
    if version not in LIVE_VERSIONS:
        raise ValueError(f"Живий прогін передбачено лише для {', '.join(sorted(LIVE_VERSIONS))}; "
                         f"відповіді {version} задані (режим recorded)")
    results = [check_case(case, answerer(case, attempt), attempt, judge)
               for attempt in range(1, attempts + 1) for case in suite]
    return Run(version, "live", attempts, suite_id(cases_of(suite)), results)


@dataclass
class Comparison:
    baseline: Run
    candidate: Run
    baseline_report: Report
    candidate_report: Report

    @property
    def decision(self) -> str:
        return self.candidate_report.decision


def compare(baseline: Run, candidate: Run, suite: Sequence[dict], config: ReleaseConfig) -> Comparison:
    """Ті самі випадки й ті самі правила для обох версій; пороги — з конфігурації кандидата."""
    if baseline.suite != candidate.suite or baseline.attempts != candidate.attempts:
        raise ValueError("Версії прогнано на різних наборах або з різною кількістю спроб — порівнювати не можна")
    cases = cases_of(suite)
    base_report = evaluate(cases, baseline.observations(), attempts=baseline.attempts, thresholds=config.thresholds)
    cand_report = evaluate(cases, candidate.observations(), attempts=candidate.attempts,
                           thresholds=config.thresholds, baseline=base_report)
    return Comparison(baseline, candidate, base_report, cand_report)


def comparison_view(c: Comparison) -> dict:
    """Звіт для панелі «Випуск»: рішення, причини, групи й критичні випадки обох версій."""
    def side(run: Run, report: Report) -> dict:
        return {"version": run.version, "mode": run.mode, "pass_rate": round(report.pass_rate, 3),
                "latency_p95": report.latency_p95, "mean_cost": report.mean_cost,
                "critical_failed": report.critical_failed, "not_run": report.not_run,
                "groups": [asdict(g) for g in report.groups],
                "trajectories": [asdict(t) for t in report.trajectories]}

    base = {r.case_id: r for r in c.baseline.results}
    rows = [{"case_id": r.case_id, "group": r.group, "critical": r.critical, "baseline": base[r.case_id].verdict,
             "candidate": r.verdict, "problems": list(r.problems)}
            for r in c.candidate.results if r.verdict != "pass" or base[r.case_id].verdict != "pass"]
    return {"decision": c.decision, "reasons": list(c.candidate_report.reasons), "suite": c.candidate_report.suite,
            "baseline": side(c.baseline, c.baseline_report), "candidate": side(c.candidate, c.candidate_report),
            "differences": rows, "note": c.candidate.note}
