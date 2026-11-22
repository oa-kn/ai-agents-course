"""Жива перевірка /ask на всьому еталонному наборі з провайдером LLM.

    python -m libdesk.eval_answers                      # OpenRouter, модель з config
    python -m libdesk.eval_answers --model <id>
    python -m libdesk.eval_answers --llm scripted       # mock — у звіті позначати окремо

Рахує: збіг стану, наявність evidence у відповіді, відсутність forbidden. → results/answers_eval.json
"""

import argparse
import json
from datetime import date

from dotenv import load_dotenv

from . import config
from .eval import load_questions
from .rag import answer_question, normalize
from .search_service import build_search_service


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--provider", choices=sorted(config.PROVIDERS), default="openrouter")
    p.add_argument("--model", default=None)
    p.add_argument("--llm", choices=["live", "scripted"], default="live")
    p.add_argument("--mode", default=config.DEFAULT_MODE)
    args = p.parse_args()
    load_dotenv(config.ROOT / ".env")

    if args.llm == "scripted":
        from .scripted import ScriptedLLM
        llm = ScriptedLLM()
    else:
        from .llm import build_live_adapter
        llm = build_live_adapter(args.provider, args.model)
    service, notes = build_search_service()
    today = date.today()

    rows = []
    for q in load_questions():
        out = answer_question(service, llm, q["question"], q["role"], today, args.mode)
        text = normalize(out["answer"])
        rows.append({
            "id": q["id"], "type": q["type"], "role": q["role"],
            "expected": q["expected_status"], "got": out["status"], "reason": out["reason"],
            "status_ok": out["status"] == q["expected_status"],
            "evidence_missing": [e for e in q.get("evidence", []) if normalize(e) not in text]
                                if q["expected_status"] == "answered" else [],
            "forbidden_found": [f for f in q.get("forbidden", []) if normalize(f) in text],
            "answer": out["answer"], "citations": out["citations"], "retrieved": out["retrieved"],
        })
        print(f"{q['id']} {q['type']:<13} {q['expected_status']:<9} → {out['status']:<9} {out['reason']}")

    summary = {
        "llm": getattr(llm, "label", "?"), "mode": args.mode, "date": today.isoformat(), "notes": notes,
        "status_match": f"{sum(r['status_ok'] for r in rows)}/{len(rows)}",
        "evidence_problems": [r["id"] for r in rows if r["evidence_missing"]],
        "forbidden_problems": [r["id"] for r in rows if r["forbidden_found"]],
    }
    config.RESULTS_DIR.mkdir(exist_ok=True)
    name = "answers_eval.json" if args.llm == "live" else "answers_eval_scripted_mock.json"
    (config.RESULTS_DIR / name).write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False,
                                                      indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
