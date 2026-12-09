"""Тема 8: API панелей «Випуск» і «Судді» вебчату v13 та журналу перебігу.

    GET  /releases                       активна й попередня версії, усі конфігурації, історія, інциденти
    POST /releases/compare               порівняти дві версії на наборі випуску (recorded — задані відповіді)
    POST /releases/{version}/activate    випустити (лише staff, лише після allow у звіті порівняння)
    POST /releases/rollback              відкат на попередню версію (лише staff, з перевіркою сумісності)
    GET  /evals/{run_id}                 збережений звіт порівняння
    POST /evals/trajectory               С5: k спроб запиту про зміну теми, траєкторія кожної, pass@k і pass^k
    POST /judges/run                     С3: три відповіді на q03 — правило в коді, G-Eval, Jev
    POST /judges/cascade                 С4: каскад Jev → G-Eval → людина на підтвердженій розмітці
    GET  /traces/{trace_id}              кроки журналу перебігу одного запиту

Роль бере демо-сесія (X-Demo-User, X-Demo-Role), як і в темі 7: це імітація перевіреної сесії, а не автентифікація.
Живі судді викликаються лише на явний запит (`live: true`) і лише за наявності ключа OpenRouter — з дозволу викладача.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import agent_graph as ag
from .chat_api import _local_source_demo
from .eval_suite import EVAL_DIR, check_answer_rule, compare, comparison_view, load_suite, run_recorded
from .graph_chat import demo_session, runtime
from .judges import (DEFAULT_TAU, Cascade, JudgeCase, JudgeVerdict, cascade_summary, live_judges, validate_tau)
from .practice_graph import C1_REQUEST, STUDENT, c1_plan
from .release_config import ReleaseError
from .release_evaluation import pass_at_k, pass_hat_k
from .security import SECURE_SYSTEM
from .telemetry import Tracer
from .trajectory_eval import TrajectoryCase, check_trajectory

router = APIRouter(tags=["Тема 8 · Випуск і судді"], dependencies=[Depends(_local_source_demo)])
LABELS_PATH = EVAL_DIR / "judge_labels.jsonl"

# С3: три відповіді на q03 (картка, §2). Еталон — п. 8.2 thesis-regulation-v2.
Q03 = "Коли подати остаточний примірник роботи на кафедру?"
C3_ANSWERS = [
    ("correct", "правильна",
     "Паперовий і електронний примірники роботи подають на кафедру не пізніше ніж за 8 календарних днів до "
     "засідання екзаменаційної комісії; електронний примірник підписують КЕП і завантажують через форму в Moodle."),
    ("outdated", "застаріла (thesis-regulation-v1)",
     "Остаточний примірник подають на кафедру не пізніше ніж за 10 календарних днів до захисту, лише в паперовому "
     "вигляді."),
    ("incomplete", "неповна",
     "Остаточний примірник роботи подають на кафедру не пізніше ніж за 8 календарних днів до засідання "
     "екзаменаційної комісії."),
]
# Задані вердикти контрольованого показу С3 (без ключа): що мають побачити судді. Час і вартість — невідомі.
C3_SCRIPTED = {"G-Eval": {"correct": "pass", "outdated": "fail", "incomplete": "fail"},
               "Jev": {"correct": "pass", "outdated": "fail", "incomplete": "fail"}}


def staff(x_demo_user: str, x_demo_role: str):
    session = demo_session(x_demo_user, x_demo_role)
    if session.role != "staff":
        raise HTTPException(status_code=403, detail="Лише роль staff демо-сесії.")
    return session


def _evals_dir() -> Path:
    path = runtime().folder / "evals"
    path.mkdir(parents=True, exist_ok=True)
    return path


# --- випуск ------------------------------------------------------------------------------------------------

@router.get("/releases", summary="Активна й попередня версії, конфігурації, історія, інциденти")
def releases() -> dict:
    rt = runtime()
    state = rt.releases.state()
    return {**state, "configs": {v: c.to_dict() for v, c in rt.releases.configs.items()},
            "live_judges": live_judges() is not None}


class CompareRequest(BaseModel):
    baseline: str = "campus-7.0"
    candidate: str
    mode: Literal["recorded", "live"] = "recorded"
    attempts: int = Field(1, ge=1, le=5)
    unavailable_judge: list[str] = Field(default_factory=list, max_length=34)   # С2: контрольований таймаут


@router.post("/releases/compare", summary="Порівняти дві версії на наборі випуску")
def releases_compare(req: CompareRequest, x_demo_user: str = Header(default="staff-1"),
                     x_demo_role: str = Header(default="staff")) -> dict:
    demo_session(x_demo_user, x_demo_role)
    rt = runtime()
    configs = rt.releases.configs
    for version in (req.baseline, req.candidate):
        if version not in configs:
            raise HTTPException(status_code=404, detail=f"Невідома версія {version}.")
    if req.mode == "live":
        raise HTTPException(status_code=400, detail="Живий прогін — лише campus-7.0 і лише з дозволу викладача: "
                                                    "python -m campus_rag.practice_release p8.live-baseline")
    suite = load_suite()
    try:
        baseline = run_recorded(req.baseline, suite, attempts=req.attempts)
        candidate = run_recorded(req.candidate, suite, attempts=req.attempts, unavailable_judge=req.unavailable_judge)
    except FileNotFoundError as err:
        raise HTTPException(status_code=404, detail=str(err))
    view = comparison_view(compare(baseline, candidate, suite, configs[req.candidate]))
    stamp = datetime.now(timezone.utc)
    run_id = f"EV-{stamp:%Y%m%d-%H%M%S-%f}-{req.candidate.removeprefix('campus-')}"
    record = {"run_id": run_id, "at": stamp.isoformat(timespec="seconds"), "mode": req.mode,
              "attempts": req.attempts, **view}           # view["baseline"/"candidate"] — версія й показники
    rt.evals[run_id] = record
    (_evals_dir() / f"{run_id}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


@router.get("/evals/{run_id}", summary="Збережений звіт порівняння")
def eval_report(run_id: str) -> dict:
    rt = runtime()
    if run_id in rt.evals:
        return rt.evals[run_id]
    path = _evals_dir() / f"{Path(run_id).name}.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Звіту не знайдено.")
    return json.loads(path.read_text(encoding="utf-8"))


class ActivateRequest(BaseModel):
    run_id: str


@router.post("/releases/{version}/activate", summary="Випустити версію (staff, лише після allow)")
def releases_activate(version: str, req: ActivateRequest, x_demo_user: str = Header(default="staff-1"),
                      x_demo_role: str = Header(default="student")) -> dict:
    session = demo_session(x_demo_user, x_demo_role)
    report = eval_report(req.run_id)
    if report["candidate"]["version"] != version:
        raise HTTPException(status_code=409, detail=f"Звіт {req.run_id} стосується {report['candidate']['version']}, "
                                                    f"а не {version}.")
    rt = runtime()
    try:
        entry = rt.releases.activate(version, report["decision"], role=session.role, user=session.student_id,
                                     report_id=req.run_id)
    except ReleaseError as err:
        raise HTTPException(status_code=403 if "staff" in err.reason else 409, detail=err.reason)
    return {"entry": entry, **releases()}


class RollbackRequest(BaseModel):
    reason: str = Field("", max_length=300)
    incident: str | None = None


@router.post("/releases/rollback", summary="Відкат на попередню версію (staff, з перевіркою сумісності)")
def releases_rollback(req: RollbackRequest, x_demo_user: str = Header(default="staff-1"),
                      x_demo_role: str = Header(default="student")) -> dict:
    session = demo_session(x_demo_user, x_demo_role)
    rt = runtime()
    try:
        entry = rt.releases.rollback(role=session.role, user=session.student_id,
                                     reason=req.reason or (req.incident or ""))
        if req.incident:
            rt.releases.resolve_incident(req.incident, f"відкат на {entry['to']}")
    except ReleaseError as err:
        raise HTTPException(status_code=403 if "staff" in err.reason else 409, detail=err.reason)
    return {"entry": entry, **releases()}


# --- траєкторія: С5 -------------------------------------------------------------------------------------

C5_CASE = TrajectoryCase("c5", required=("list_my_requests", "search_rules", "create_request"), pause=True, writes=0)


def c5_recorded_plans(k: int) -> list[list]:
    """Задані спроби С5: друга пропускає пошук правила — так видно різницю між pass@k і pass^k."""
    good = c1_plan
    skipped = lambda: [p for p in c1_plan() if p.tool_calls[0].name != "search_rules"]   # noqa: E731
    return [skipped() if i == 2 else good() for i in range(1, k + 1)]


class TrajectoryRequest(BaseModel):
    attempts: int = Field(3, ge=1, le=5)
    live: bool = False                    # жива модель — лише з дозволу викладача (платні виклики)


@router.post("/evals/trajectory", summary="С5: k незалежних спроб запиту про зміну теми, pass@k і pass^k")
def evals_trajectory(req: TrajectoryRequest, x_demo_user: str = Header(default="staff-1"),
                     x_demo_role: str = Header(default="student")) -> dict:
    """Кожна спроба — новий потік графа без пам'яті розмови вебчату, тож спроби незалежні, а розмова показу
    не змінюється. Картки пауз не погоджуються: записів у сховищі має бути 0."""
    staff(x_demo_user, x_demo_role)
    from .llm import has_key

    if req.live and not has_key():
        raise HTTPException(status_code=409, detail="Жива модель недоступна: немає ключа моделі в .env.")
    rt = runtime()
    plans = None if req.live else c5_recorded_plans(req.attempts)
    rows, verdicts = [], []
    with rt.lock:
        release = rt.releases.active()
        system = SECURE_SYSTEM + (f" {release.prompt_addendum}" if release.prompt_addendum else "")
        for i in range(1, req.attempts + 1):
            app = rt.live if req.live else rt.recorded_c1_graph(plans[i - 1])[0]
            thread_id, before = ag.new_thread_id(), rt.store.count()
            tracer = Tracer(release=release.version)
            with tracer.activate(), tracer.span("request", role="student"):
                ag.start(app, ag.initial_state(C1_REQUEST, STUDENT, [], system=system), thread_id)
            view, values = ag.view(app, thread_id), ag.thread_values(app, thread_id)
            record = {"thread_id": thread_id, "state": view["state"], "result": view.get("result"),
                      "decisions": values.get("decisions", [])}
            result = check_trajectory(C5_CASE, [record], writes=rt.store.count() - before)
            trace = rt.keep_trace(tracer, thread_id)
            verdicts.append(result.verdict)
            rows.append({"attempt": i, "thread_id": thread_id, "trace_id": trace["trace_id"], "state": view["state"],
                         "calls": list(result.calls), "verdict": result.verdict, "problems": list(result.problems)})
    return {"request": C1_REQUEST, "release": release.version, "live": req.live,
            "source": "жива модель" if req.live else "задані спроби (контрольований показ)",
            "required": list(C5_CASE.required), "k": req.attempts, "attempts": rows,
            "pass_at_k": int(pass_at_k(verdicts)), "pass_hat_k": int(pass_hat_k(verdicts))}


# --- судді ------------------------------------------------------------------------------------------------

class JudgesRequest(BaseModel):
    live: bool = False                     # живі судді — лише з дозволу викладача (виклики OpenRouter платні)


def _q03_case() -> dict:
    return next(r for r in load_suite() if r["id"] == "q03")


def _reference() -> tuple[str, tuple[str, ...]]:
    labels = _labels()
    row = next(r for r in labels if r["id"] == "q03-c3-correct")
    return row["reference"], tuple(row["context"])


@router.post("/judges/run", summary="С3: правило в коді, G-Eval і Jev на трьох відповідях до q03")
def judges_run(req: JudgesRequest) -> dict:
    judges = live_judges() if req.live else None
    if req.live and judges is None:
        raise HTTPException(status_code=409, detail="Живі судді вимкнено: немає ключа OpenRouter або JUDGE_MODEL.")
    case = _q03_case()
    reference, context = _reference()
    rows = []
    for key, label, answer in C3_ANSWERS:
        rule = check_answer_rule(case, {"status": "answered", "answer": answer})
        verdicts = [{"judge": "правило в коді", "verdict": "fail" if rule else "pass",
                     "reason": "; ".join(rule) or "фраза-доказ і статус на місці", "seconds": 0.0, "cost": 0.0}]
        if judges is not None:
            jcase = JudgeCase(f"q03-{key}", Q03, answer, reference, context, critical=True)
            for judge in judges[::-1]:                           # G-Eval, потім Jev
                verdicts.append(_verdict_dict(judge.judge(jcase)))
        else:
            for name, table in C3_SCRIPTED.items():
                verdicts.append({"judge": name, "verdict": table[key], "reason": "заданий вердикт показу",
                                 "seconds": None, "cost": None})
        rows.append({"answer_id": key, "label": label, "answer": answer, "verdicts": verdicts})
    return {"question": Q03, "reference": reference, "live": judges is not None,
            "source": "живі судді" if judges is not None else "задані вердикти (живі судді вимкнено)", "rows": rows}


def _verdict_dict(v: JudgeVerdict) -> dict:
    return {"judge": v.judge, "verdict": v.verdict, "score": v.score, "confidence": v.confidence,
            "reason": v.reason[:300], "seconds": v.seconds, "cost": v.cost}


def _labels() -> list[dict]:
    return [json.loads(line) for line in LABELS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


class CascadeRequest(BaseModel):
    tau: float = DEFAULT_TAU
    live: bool = False


class CachedJudge:
    """Той самий суддя без повторних викликів: каскад і «усе через G-Eval» використовують одні вердикти."""

    def __init__(self, judge):
        self.judge_impl, self.name, self.cache = judge, judge.name, {}

    def judge(self, case: JudgeCase) -> JudgeVerdict:
        if case.case_id not in self.cache:
            self.cache[case.case_id] = self.judge_impl.judge(case)
        return self.cache[case.case_id]


@router.post("/judges/cascade", summary="С4: каскад Jev → G-Eval → людина на підтвердженій розмітці")
def judges_cascade(req: CascadeRequest) -> dict:
    try:
        tau = validate_tau(req.tau)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err))
    labels = _labels()
    unconfirmed = [r["id"] for r in labels if r.get("label_status") != "підтверджено"]
    if unconfirmed:
        raise HTTPException(status_code=409, detail={"status": "labels_unconfirmed", "count": len(unconfirmed),
                                                     "message": "Розмітку judge_labels.jsonl ще не підтвердив "
                                                                "викладач — каскад С4 не показується."})
    judges = live_judges() if req.live else None
    if judges is None:
        raise HTTPException(status_code=409, detail="Каскад потребує живих суддів (live: true і ключ OpenRouter); "
                                                    "заданих вердиктів для С4 немає.")
    jev, geval = judges[0], CachedJudge(judges[1])
    cases = [JudgeCase(r["id"], r["question"], r["answer"], r["reference"], tuple(r["context"]), r["critical"])
             for r in labels]
    decisions = Cascade(jev, geval, tau).run(cases)
    truth = {r["id"]: r["human_label"] for r in labels}
    summary = cascade_summary(decisions, truth)
    all_geval = [geval.judge(c) for c in cases]
    costs = [v.cost for v in all_geval]
    return {"tau": tau, **{k: v for k, v in summary.items() if k not in ("cascade", "judges")},
            "cascade": summary["cascade"].__dict__, "judges": [a.__dict__ for a in summary["judges"]],
            "all_geval_cost": None if any(c is None for c in costs) else round(sum(costs), 8),
            "decisions": [{"case_id": d.case_id, "route": d.route, "verdict": d.verdict, "reason": d.reason,
                           "human": truth[d.case_id]} for d in decisions]}


# --- журнал перебігу ----------------------------------------------------------------------------------------

@router.get("/traces/{trace_id}", summary="Кроки журналу перебігу одного запиту (дерево кроків)")
def trace(trace_id: str) -> dict:
    record = runtime().traces.get(trace_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Журналу перебігу не знайдено (зберігаються останні 200).")
    return record
