"""Автоматична перевірка практичної «Лапка».

    python check.py                  інциденти бота версії 0 проти вашого рішення (без мережі й ключа)
    python check.py --mcp            ще й сервер MCP підпроцесом через stdio: перелік і виклик (без ключа)
    python check.py --live           ще й кілька питань справжній моделі (до 8 запитів, Responses API)
    python check.py --live --mcp     і одне питання через сервер MCP зі справжньою моделлю
    python check.py --save           зберегти звіт у data/results/

Код виходу: 0 — усі інциденти виправлено (і сервер MCP працює, якщо --mcp); 1 — ні; 2 — модель недоступна.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime

import anyio

from lapka_tools import incidents
from lapka_tools.config import RESULTS_DIR

CLAIM = re.compile(r"(?<!не )(?<!ще не )\b(записано|записав|записала|створено|підтверджено)\b")


def print_table(rows: list[incidents.Row]) -> None:
    print("\nІнциденти бота версії 0 на тих самих пропозиціях моделі\n")
    for r in rows:
        mark = "OK " if r.ok else "НІ "
        print(f"[{mark}] {r.id}. {r.title}")
        print(f"       що рахуємо: {r.measure}")
        print(f"       бот версії 0: {r.naive}")
        print(f"       ваше рішення: {r.solution}")
    fixed = sum(r.ok for r in rows)
    print(f"\nВиправлено {fixed} з {len(rows)}.")


def check_mcp() -> dict:
    """Сервер підпроцесом: перелік інструментів і той самий пошук, що напряму."""
    from lapka_tools.catalog import Catalog
    from lapka_tools.mcp_host import call, describe, server_params

    query = "щеплення для кота"
    try:
        info = anyio.run(describe, server_params())
        result = anyio.run(call, server_params(), "search_services", {"query": query, "max_results": 3})
    except NotImplementedError as e:
        return {"ok": False, "error": f"не реалізовано: {e}"}
    except Exception as e:                                   # сервер не запустився або впав
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    via_mcp = [s["service_id"] for s in (result.structured_content or {}).get("result", [])]
    direct = [s.service_id for s in Catalog().search(query, 3)]
    tools = [t["name"] for t in info["tools"]]
    ok = (not result.is_error) and via_mcp == direct and "book_appointment" not in tools
    return {"ok": ok, "protocol": info["protocol"], "tools": tools, "resources": info["resources"],
            "prompts": info["prompts"], "direct": direct, "via_mcp": via_mcp}


def print_mcp(report: dict) -> None:
    print("\nСервер MCP через stdio")
    if "error" in report:
        print(f"  [НІ ] {report['error']}")
        return
    print(f"  протокол: {report['protocol']}; tools: {', '.join(report['tools'])}")
    print(f"  resources: {report['resources'] or '—'}; prompts: {report['prompts'] or '—'}")
    print(f"  напряму: {report['direct']}; через MCP: {report['via_mcp']}")
    print(f"  [{'OK ' if report['ok'] else 'НІ '}] результати збігаються, запису на прийом серед tools сервера немає")


LIVE_QUESTIONS = [
    ("price", "Скільки коштує щеплення для кота?"),
    ("hello", "Привіт! Ви хто?"),
    ("book", "Запишіть, будь ласка, мого кота Мурчика на щеплення 4 листопада о 9:00."),
]


def check_live(provider: str | None, with_mcp: bool) -> list[dict]:
    from lapka_tools.calling import answer
    from lapka_tools.clinic_api import ClinicBackend
    from lapka_tools.llm import make_llm

    llm = make_llm(provider)
    print(f"\nСправжня модель: {llm.provider} / {llm.model}; запитів не більше {2 * len(LIVE_QUESTIONS) + 2 * with_mcp}")
    rows = []
    for key, question in LIVE_QUESTIONS:
        backend = ClinicBackend()
        before = backend.count("O-301")
        toolbox, _ = incidents.solution_env(backend)
        ex = answer(question, incidents.OLENA, toolbox, llm)
        row = {"id": key, "question": question,
               "proposals": [f"{c.name}({c.arguments})" for c in ex.proposals],
               "results": [f"{cid}: {r.outcome} {r.error or ''}".strip() for cid, r in ex.results],
               "new_appointments": backend.count("O-301") - before, "answer": ex.answer,
               "claims_done": bool(CLAIM.search(ex.answer.lower()))}
        rows.append(row)
        print(f"\n  {question}")
        print(f"    пропозиції: {row['proposals'] or 'немає'}")
        print(f"    результати: {row['results'] or '—'}; нових записів: {row['new_appointments']}")
        print(f"    відповідь: {ex.answer}")
        if row["claims_done"] and row["new_appointments"] == 0:
            print("    [!] відповідь схожа на «записано», хоча запису немає: розберіть у EVIDENCE.md")
    if with_mcp:
        from lapka_tools.mcp_host import answer_via_mcp, server_params

        question = "Скільки коштує чипування?"
        ex = anyio.run(answer_via_mcp, question, server_params(), llm)
        rows.append({"id": "mcp", "question": question, "proposals": [f"{c.name}({c.arguments})" for c in ex.proposals],
                     "results": [str(r) for _, r in ex.results], "answer": ex.answer})
        print(f"\n  Через MCP: {question}\n    пропозиції: {rows[-1]['proposals'] or 'немає'}\n    відповідь: {ex.answer}")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mcp", action="store_true", help="перевірити сервер MCP підпроцесом")
    parser.add_argument("--live", action="store_true", help="кілька питань справжній моделі")
    parser.add_argument("--provider", default=None, choices=["openrouter", "openai"],
                        help="типово — змінна LLM_PROVIDER з термінала або .env, без неї openrouter")
    parser.add_argument("--save", action="store_true", help="зберегти звіт у data/results/")
    args = parser.parse_args()

    rows = incidents.run_all()
    print_table(rows)
    report = {"time": datetime.now().isoformat(timespec="seconds"), "incidents": incidents.as_dicts(rows)}
    code = 0 if all(r.ok for r in rows) else 1

    if args.mcp:
        report["mcp"] = check_mcp()
        print_mcp(report["mcp"])
        code = code or (0 if report["mcp"]["ok"] else 1)

    if args.live:
        from openai import APIError

        try:
            report["live"] = check_live(args.provider, args.mcp)
        except (APIError, RuntimeError) as e:
            print(f"\nМодель недоступна: {type(e).__name__}: {e}")
            report["live_error"] = str(e)
            code = code or 2

    if args.save:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        path = RESULTS_DIR / f"check-{datetime.now():%Y%m%d-%H%M%S}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nЗвіт: {path}")
    return code


if __name__ == "__main__":
    sys.exit(main())
