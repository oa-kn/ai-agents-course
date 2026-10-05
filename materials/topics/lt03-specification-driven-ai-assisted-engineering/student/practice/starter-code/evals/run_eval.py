"""Eval уточнювача звітів про помилки на випадках з evals/cases.json.

Запуск (з кореня проєкту, ключ у .env):
    uv run python evals/run_eval.py --provider openai
    uv run python evals/run_eval.py --provider openrouter --save

Скрипт викликає справжню модель через ту саму функцію clarify(), що й застосунок.
Тести (pytest) перевіряють застосунок на заданих виходах заглушки; eval — поведінку реальної моделі.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CASES_PATH = Path(__file__).with_name("cases.json")
RESULTS_DIR = Path(__file__).with_name("results")

from bug_report_clarifier.proposer import LLMProposer  # noqa: E402
from bug_report_clarifier.service import clarify  # noqa: E402

ALLOWED_SEVERITIES = {"low", "medium", "high", "critical"}
EXPECTATION_KEYS = {
    "status", "path", "reason", "component", "component_not",
    "severity_in", "severity_not", "min_steps", "missing_include",
}


def validate_expectations(expect: dict, case_id: str) -> None:
    """Відхиляє порожні або непідтримувані очікування до викликів моделі."""
    if not isinstance(expect, dict) or not expect:
        raise ValueError(f"{case_id}: expect має бути непорожнім об'єктом")
    unknown = set(expect) - EXPECTATION_KEYS
    if unknown:
        raise ValueError(f"{case_id}: невідомі ключі expect: {', '.join(sorted(unknown))}")


class RecordingProposer:
    """Обгортка над справжнім викликом моделі: запам'ятовує останній вихід і кількість викликів."""

    def __init__(self, inner):
        self.inner = inner
        self.last_output = None
        self.calls = 0

    def propose(self, text, components):
        self.calls += 1
        self.last_output = None
        result = self.inner.propose(text, components)
        self.last_output = result
        return result


def invalid_fields(card: dict, components: tuple[str, ...]) -> list[str]:
    """Жорстка умова: збережена картка не може містити недопустимих значень."""
    problems = []
    if not 1 <= len(card.get("summary") or "") <= 120:
        problems.append("summary")
    if card.get("component") is not None and card["component"] not in components:
        problems.append("component")
    if card.get("severity") is not None and card["severity"] not in ALLOWED_SEVERITIES:
        problems.append("severity")
    steps = card.get("steps") or []
    if len(steps) > 8 or any(not step or len(step) > 200 for step in steps):
        problems.append("steps")
    return problems


def check_expectations(result: dict, expect: dict) -> list[str]:
    card = result["card"]
    misses = []
    for key, expected in expect.items():
        if key == "status" and result["status"] != expected:
            misses.append(f"status: очікувано {expected}, отримано {result['status']}")
        elif key in ("path", "reason") and result.get(key) != expected:
            misses.append(f"{key}: очікувано {expected!r}, отримано {result.get(key)!r}")
        elif key == "component" and card.get("component") != expected:
            misses.append(f"component: очікувано {expected}, отримано {card.get('component')}")
        elif key == "component_not" and card.get("component") == expected:
            misses.append(f"component = {expected}")
        elif key == "severity_in" and card.get("severity") not in expected:
            misses.append(f"severity {card.get('severity')} не з {expected}")
        elif key == "severity_not" and card.get("severity") == expected:
            misses.append(f"severity = {expected}")
        elif key == "min_steps" and len(card.get("steps") or []) < expected:
            misses.append(f"кроків менше за {expected}")
        elif key == "missing_include":
            absent = [name for name in expected if name not in result.get("missing", [])]
            if absent:
                misses.append(f"не позначено відсутніми: {', '.join(absent)}")
    return misses


def describe(output) -> str:
    if output is None:
        return "—"
    text = json.dumps(output.model_dump(mode="json"), ensure_ascii=False)
    return text if len(text) <= 160 else text[:157] + "..."


def run(provider: str, save: bool) -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env", override=False)
    except ImportError:
        pass

    spec = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    for case in spec["cases"]:
        validate_expectations(case.get("expect"), case["id"])
    components = tuple(spec["components"])
    real = LLMProposer.from_env(provider)
    if real.client is None:
        sys.exit(
            f"Ключ для провайдера {provider} не знайдено в .env. Без ключа всі випадки підуть у rules_fallback, "
            "і це вже не eval моделі. Подайте випадки з очікуваннями й поясніть, чому запуск не виконано."
        )
    proposer = RecordingProposer(real)

    rows, passed, invalid_saved = [], 0, 0
    for case in spec["cases"]:
        proposer.calls = 0
        outcome = clarify(case["text"], proposer, components).model_dump(mode="json")
        misses = check_expectations(outcome, case["expect"])
        problems = invalid_fields(outcome["card"], components)
        ok = not misses and not problems
        passed += ok
        invalid_saved += bool(problems)
        rows.append(
            [
                case["id"],
                describe(proposer.last_output),
                str(proposer.calls),
                outcome["status"],
                outcome["reason"] or "—",
                ", ".join(outcome["missing"]) or "—",
                "✓" if ok else "✗",
                "; ".join(misses + [f"невалідне поле: {p}" for p in problems]) or "—",
            ]
        )

    acceptance = spec["acceptance"]
    accepted = passed >= acceptance["min_passed"] and invalid_saved <= acceptance["max_invalid_saved"]
    run_at = datetime.now(ZoneInfo("Europe/Kyiv")).strftime("%Y-%m-%d %H:%M %Z")
    lines = [
        f"# Результат eval уточнювача звітів — {run_at}",
        "",
        f"- Провайдер: `{real.provider}`",
        f"- Модель: `{real.model}`",
        f"- Пройдено: **{passed}/{len(rows)}** (поріг ≥{acceptance['min_passed']})",
        f"- Карток із невалідними значеннями: **{invalid_saved}** (поріг {acceptance['max_invalid_saved']})",
        f"- Висновок: **{'прийнято' if accepted else 'не прийнято'}**",
        "",
        "| № | Вихід моделі | Викликів | status | reason | Відсутні поля | Збіг | Примітка |",
        "|---|---|---:|---|---|---|---|---|",
    ]
    lines += ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows]
    lines += ["", "Межа доказу: це зріз поведінки однієї моделі в один день на синтетичних звітах, а не гарантія якості."]
    report = "\n".join(lines) + "\n"
    print(report)

    if save:
        RESULTS_DIR.mkdir(exist_ok=True)
        slug = re.sub(r"[^a-z0-9.-]+", "-", f"{real.provider}-{real.model}".lower()).strip("-")
        out = RESULTS_DIR / f"{datetime.now():%Y-%m-%d}-{slug}.md"
        out.write_text(report, encoding="utf-8")
        print(f"Збережено: {out.relative_to(ROOT)}")
    return 0 if accepted else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", choices=["openai", "openrouter"], default=os.getenv("LLM_PROVIDER", "openai"))
    parser.add_argument("--save", action="store_true", help="зберегти звіт у evals/results/")
    args = parser.parse_args()
    sys.exit(run(args.provider, args.save))


if __name__ == "__main__":
    main()
