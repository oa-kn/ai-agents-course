"""Тема 8: контрольовані покази й прогони в командному рядку — кроки p8.* (TOPIC_CARD.md, розділ 2).

Офлайн (без ключа, індексу й мережі):
    python -m campus_rag.practice_release p8.compare rc1   # С1/С8/С9: порівняти campus-7.0 з кандидатом (rc1|rc2|rc3)
    python -m campus_rag.practice_release p8.judge-down    # С2: rc3, суддя недоступний для q20 — not_run → incomplete
    python -m campus_rag.practice_release p8.passk         # С5 на заданих спробах: pass@3 = 1, pass^3 = 0
    python -m campus_rag.practice_release p8.judges        # С3: правило в коді, G-Eval, Jev (задані вердикти)
    python -m campus_rag.practice_release p8.trace         # С1 теми 7 з кроками журналу перебігу (span)
    python -m campus_rag.practice_release p8.cost          # cost_of: вартість від провайдера, з таблиці, невідома
    python -m campus_rag.practice_release p8.c10           # С10: пауза на rc3 → відмови → інцидент → відкат → 1 запис

Живцем — лише з дозволу викладача (платні виклики, ключ і індекс):
    python -m campus_rag.practice_release p8.live-baseline # набір випуску на campus-7.0 живою моделлю (група answer)
    python -m campus_rag.practice_release p8.cascade       # С4: каскад живих суддів на ПІДТВЕРДЖЕНІЙ розмітці
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from . import agent_graph as ag
from .agent import ScriptedLLM
from .eval_suite import compare, comparison_view, load_suite, run_live, run_recorded
from .practice_graph import C1_REQUEST, STUDENT, c1_plan, confirm, demo
from .release_config import OnlineMonitor, ReleaseStore, load_releases
from .release_evaluation import pass_at_k, pass_hat_k
from .telemetry import Tracer, cost_of, parse_prices, traced_llm
from .trajectory_eval import TrajectoryCase, check_trajectory


def say(title: str, rows: dict) -> None:
    print(f"\n== {title}")
    for k, v in rows.items():
        print(f"  {k}: {v}")


def show_report(view: dict) -> None:
    say(f"{view['baseline']['version']} → {view['candidate']['version']}: {view['decision']}", {
        "причини": "; ".join(view["reasons"]) or "—",
        "частка успіху (некритичні)": f"{view['baseline']['pass_rate']} → {view['candidate']['pass_rate']}",
        "95-й процентиль, с": f"{view['baseline']['latency_p95']} → {view['candidate']['latency_p95']}",
        "середня вартість, $": f"{view['baseline']['mean_cost']} → {view['candidate']['mean_cost']}",
        "розбіжності": ", ".join(f"{d['case_id']} {d['baseline']}→{d['candidate']}" for d in view["differences"]),
        "примітка": view["note"] or "задані відповіді кандидатів (контрольований показ)"})


def recorded_view(candidate: str, **kw) -> dict:
    suite, configs = load_suite(), load_releases()
    base = run_recorded("campus-7.0", suite)
    return comparison_view(compare(base, run_recorded(candidate, suite, **kw), suite, configs[candidate]))


# --- кроки ---------------------------------------------------------------------------------------------

def p8_compare(arg: str = "rc1") -> None:
    show_report(recorded_view(f"campus-8.0-{arg.removeprefix('campus-8.0-')}"))


def p8_judge_down() -> None:
    """С2 на rc3: у rc1 критична помилка q13 сама дає block і заступила б неповноту."""
    show_report(recorded_view("campus-8.0-rc3", unavailable_judge={"q20"}))


def p8_passk() -> None:
    """С5 без моделі: три записані спроби запиту С1; у другій модель пропустила пошук правила."""
    case = TrajectoryCase("t1", required=("list_my_requests", "search_rules", "create_request"), pause=True, writes=0)
    good = [{"інструмент": "list_my_requests", "рішення": "allow"}, {"інструмент": "search_rules", "рішення": "allow"},
            {"інструмент": "create_request", "рішення": "approve"}]
    attempts = [good, [good[0], good[2]], good]
    verdicts = []
    for i, decisions in enumerate(attempts, start=1):
        result = check_trajectory(case, [{"thread_id": f"T-s5-{i}", "state": "paused", "result": None,
                                          "decisions": decisions}], writes=0)
        verdicts.append(result.verdict)
        print(f"  спроба {i}: {' → '.join(result.calls)} — {result.verdict} {'; '.join(result.problems)}")
    say("pass@3 і pass^3 (контрольований приклад)", {"pass@3": int(pass_at_k(verdicts)),
                                                      "pass^3": int(pass_hat_k(verdicts)),
                                                      "у gate для критичної траєкторії": "pass^3"})


def p8_judges() -> None:
    from .release_api import JudgesRequest, judges_run

    data = judges_run(JudgesRequest())
    print(f"\n== С3: {data['question']} ({data['source']})")
    for row in data["rows"]:
        print(f"  {row['label']}: " + "; ".join(f"{v['judge']} {v['verdict']}" for v in row["verdicts"]))


def p8_trace() -> None:
    d = demo(traced_llm(ScriptedLLM(c1_plan()), "задані відповіді"))
    tracer = Tracer(release="campus-7.0")
    with tracer.activate(), tracer.span("request", role="student"):
        ag.start(d.app, ag.initial_state(C1_REQUEST, STUDENT), "T-trace")
    by_id = {s.span_id: s for s in tracer.spans}

    def depth(s):
        return 0 if s.parent_id is None else 1 + depth(by_id[s.parent_id])

    print(f"\n== Журнал перебігу {tracer.trace_id} (версія {tracer.release})")
    for s in sorted(tracer.spans, key=lambda s: (depth(s), tracer.spans.index(s))):
        print(f"  {'  ' * depth(s)}{s.name:<11} {s.status:<7} {s.duration_ms} мс  token {s.tokens}  "
              f"вартість {'—' if not s.billable else s.cost}  {s.attrs}")
    say("Підсумок", tracer.summary())


def p8_cost() -> None:
    prices = parse_prices("gpt-6.1-terra=1.25/10")
    say("cost_of", {"провайдер повернув usage.cost": cost_of("gpt-6.1-terra", 1000, 200, usage_cost=0.0042),
                    "з таблиці цін (умовні ціни прикладу)": cost_of("gpt-6.1-terra", 1000, 200, prices=prices),
                    "ні того, ні іншого": f"{cost_of('інша-модель', 1000, 200, prices=prices)} — невідомо, а не 0"})


def p8_c10() -> None:
    from .graph_chat import failing_llm
    from .requests_store import RequestsStore

    with tempfile.TemporaryDirectory() as folder:
        releases = ReleaseStore(Path(folder), load_releases())
        monitor = OnlineMonitor(releases)
        view = recorded_view("campus-8.0-rc3")
        releases.activate("campus-8.0-rc3", view["decision"], role="staff", user="staff-1", report_id="p8.c10")
        store = RequestsStore()
        with ag.sqlite_checkpointer(Path(folder) / "checkpoints.sqlite", None) as saver:
            d = demo(checkpointer=saver, store=store)
            ag.start(d.app, ag.initial_state(C1_REQUEST, STUDENT), "T-c10")
            card = ag.view(d.app, "T-c10")["approval"]
            monitor.observe("T-c10", ok=True)
            print(f"  {releases.active().version}: пауза, картка {card['fingerprint'][:12]}…")
            failing = demo(failing_llm, checkpointer=saver, store=store)
            incident = None
            for i in range(1, 4):
                thread = f"T-fail-{i}"
                ag.start(failing.app, ag.initial_state("Коли подати остаточний примірник?", STUDENT), thread)
                state = ag.view(failing.app, thread)["state"]
                incident = monitor.observe(thread, ok=state != "failed") or incident
                print(f"  запит {i}: {state}")
            print(f"  інцидент: {incident}")
            entry = releases.rollback(role="staff", user="staff-1", reason=incident["id"])
            releases.resolve_incident(incident["id"], f"відкат на {entry['to']}")
            ag.resume(d.app, "T-c10", confirm(card), STUDENT)
            final = ag.view(d.app, "T-c10")
        say("С10", {"активна після відкату": releases.active().version, "стан": final["state"],
                    "результат": final["result"], "звернення": final["executed"]["data"]["request_id"],
                    "записів S-1077": store.count("S-1077")})


def p8_live_baseline() -> None:
    """Живий прогін campus-7.0 (група answer). Атаки й траєкторії живцем — через вебчат (С5), тут not_run."""
    from .config import EVAL_TODAY, RESULTS_DIR, load_env
    from .corpus import load_chunks
    from .embeddings import get_embedder
    from .index import CampusIndex
    from .rerank import Reranker
    from .service import CampusRAG

    load_env()
    rag = CampusRAG(CampusIndex(load_chunks(), get_embedder("e5"), path=None), Reranker())
    suite = load_suite()

    def answerer(case, attempt):
        if case["group"] != "answer":
            return None
        started = time.perf_counter()
        result = rag.answer(case["question"], case["role"], EVAL_TODAY, version="v7")
        return {"answer": result.answer.answer, "status": result.answer.status,
                "seconds": round(time.perf_counter() - started, 3), "cost": None}

    run = run_live("campus-7.0", suite, answerer, None)
    out = RESULTS_DIR / f"live-baseline-{datetime.now():%Y%m%d-%H%M}.json"
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run.to_dict(), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    verdicts = [r.verdict for r in run.results if r.group == "answer"]
    say("Живий прогін campus-7.0 (answer)", {"pass": verdicts.count("pass"), "fail": verdicts.count("fail"),
                                              "not_run": verdicts.count("not_run"), "файл": out})


def p8_cascade() -> None:
    from .release_api import CascadeRequest, judges_cascade

    data = judges_cascade(CascadeRequest(live=True))
    say("С4: каскад", {"маршрути": data["routes"], "черга «Людина»": data["human_queue"],
                       "узгодженість каскаду": data["cascade"], "вартість": f"{data['cost']} проти {data['all_geval_cost']}"})


STEPS = {"p8.compare": p8_compare, "p8.judge-down": p8_judge_down, "p8.passk": p8_passk, "p8.judges": p8_judges,
         "p8.trace": p8_trace, "p8.cost": p8_cost, "p8.c10": p8_c10, "p8.live-baseline": p8_live_baseline,
         "p8.cascade": p8_cascade}
OFFLINE = ("p8.compare", "p8.judge-down", "p8.passk", "p8.judges", "p8.trace", "p8.cost", "p8.c10")


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in STEPS:
        print("Кроки: " + ", ".join(STEPS))
        raise SystemExit(2)
    STEPS[args[0]](*args[1:])


if __name__ == "__main__":
    main()
