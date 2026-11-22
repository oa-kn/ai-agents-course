"""Оцінювання пошуку на еталонному наборі: hit@3, MRR@3 і витоки для кожного режиму.

    python -m libdesk.eval                 # чотири режими + дослід із префіксами E5
    python -m libdesk.eval --no-models     # лише keyword (перевірка без HF)

Результат: results/retrieval_eval.json і results/retrieval_eval.md
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import date

from . import config
from .corpus import is_allowed, load_corpus
from .retrieval import Retriever


def load_questions() -> list[dict]:
    with config.EVAL_SET.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def evaluate(retriever: Retriever, questions: list[dict], mode: str, today: date) -> dict:
    hits, rrs, leaks, rows = [], [], [], []
    started = time.perf_counter()
    for q in questions:
        result = retriever.search(q["question"], q["role"], today, mode)
        ids = result.ids
        leaks += [f"{q['id']}:{cid}" for cid in ids if not is_allowed(retriever.by_id[cid], q["role"], today)]
        row = {"id": q["id"], "type": q["type"], "retrieved": ids, "retrieval": result.retrieval}
        if q["relevant"]:
            hit = any(c in q["relevant"] for c in ids[:3])
            rr = next((1 / i for i, c in enumerate(ids[:3], 1) if c in q["relevant"]), 0.0)
            hits.append(float(hit))
            rrs.append(rr)
            row |= {"hit@3": hit, "rr": round(rr, 3)}
        rows.append(row)
    return {
        "mode": mode,
        "hit@3": round(sum(hits) / len(hits), 3),
        "mrr@3": round(sum(rrs) / len(rrs), 3),
        "leaks": len(leaks),
        "leak_ids": leaks,
        "questions_in_denominator": len(hits),
        "seconds": round(time.perf_counter() - started, 2),
        "retrieval_labels": sorted({r["retrieval"] for r in rows}),
        "per_question": rows,
    }


def markdown(report: dict) -> str:
    lines = ["| Режим | hit@3 | MRR@3 | Витоки | Питань у знаменнику | Фактичний режим |", "|---|---|---|---|---|---|"]
    for r in report["modes"]:
        lines.append(f"| {r['mode']} | {r['hit@3']} | {r['mrr@3']} | {r['leaks']} | "
                     f"{r['questions_in_denominator']} | {', '.join(r['retrieval_labels'])} |")
    if report.get("prefix_experiment"):
        lines += ["", "Дослід E5 (режим vector): з префіксами `query:`/`passage:` і без них", "",
                  "| Варіант | hit@3 | MRR@3 |", "|---|---|---|"]
        for name, r in report["prefix_experiment"].items():
            lines.append(f"| {name} | {r['hit@3']} | {r['mrr@3']} |")
    lines += ["", "Розбіжності між режимами (питання, де hit@3 відрізняється):", ""]
    by_mode = {r["mode"]: {row["id"]: row for row in r["per_question"]} for r in report["modes"]}
    for qid in by_mode[report["modes"][0]["mode"]]:
        flags = {m: rows[qid].get("hit@3") for m, rows in by_mode.items() if "hit@3" in rows[qid]}
        if len(set(flags.values())) > 1:
            lines.append(f"- {qid}: " + ", ".join(f"{m}={'✓' if v else '✗'}" for m, v in flags.items())
                         + " | " + "; ".join(f"{m}: {by_mode[m][qid]['retrieved']}" for m in flags))
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-models", action="store_true")
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()
    today = date.fromisoformat(args.today)
    chunks = load_corpus(config.DOCS_DIR)
    questions = load_questions()

    from .hf_models import E5Embedder, try_load_models

    embedder = reranker = None
    notes: list[str] = []
    if not args.no_models:
        embedder, reranker, notes = try_load_models()
    retriever = Retriever(chunks, embedder, reranker)
    modes = ["keyword"] if args.no_models else list(config.MODES)
    report = {"today": today.isoformat(), "embedder": getattr(embedder, "name", None),
              "reranker": getattr(reranker, "name", None), "notes": notes,
              "modes": [evaluate(retriever, questions, m, today) for m in modes]}

    if embedder is not None:      # дослід: та сама модель без префіксів
        no_prefix = Retriever(chunks, E5Embedder(use_prefixes=False), None)
        report["prefix_experiment"] = {
            "з префіксами": {k: report["modes"][1][k] for k in ("hit@3", "mrr@3")},
            "без префіксів": {k: v for k, v in evaluate(no_prefix, questions, "vector", today).items()
                              if k in ("hit@3", "mrr@3")},
        }

    config.RESULTS_DIR.mkdir(exist_ok=True)
    (config.RESULTS_DIR / "retrieval_eval.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md = markdown(report)
    (config.RESULTS_DIR / "retrieval_eval.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
