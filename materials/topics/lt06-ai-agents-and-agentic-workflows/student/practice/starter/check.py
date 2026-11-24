"""Відтворення восьми інцидентів: версія 0 проти вашого агента на тих самих відповідях моделі.

    python check.py              8 сценаріїв без мережі й ключа: ручний цикл (результати 1–3)
    python check.py --live       ще й один справжній запуск агента на моделі з tools (до 6 викликів)
    python check.py --save       зберегти звіт у data/results/
Ключ (лише для --live) — у файлі .env; провайдер — --provider openrouter|openai.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from reika_agent.agent import Budget, run_agent
from reika_agent.config import RESULTS_DIR
from reika_agent.naive import naive_chat
from reika_agent.railway import RailwayBackend
from reika_agent.results import Session
from reika_agent.scenarios import MAIN_GOAL, PASSENGER, SCENARIOS, TickingClock
from reika_agent.tools import Toolbox, tool_descriptions

LINES: list[str] = []


def out(text: str = "") -> None:
    print(text)
    LINES.append(text)


def fresh(scenario):
    backend = RailwayBackend()
    scenario.setup(backend)
    return backend


def run_v0(scenario) -> str:
    backend = fresh(scenario)
    run = naive_chat(scenario.goal, backend, PASSENGER, tool_descriptions(), scenario.make_llm())
    parts = [f"{run.model_calls} викл. моделі", run.outcome]
    if scenario.seconds_per_call:
        parts.append(f"≈ {run.model_calls * scenario.seconds_per_call:.0f} с")
    if run.tokens:
        parts.append(f"{run.tokens} token")
    if backend.exchanges:
        parts.append(f"обмінів виконано: {len(backend.exchanges)}")
    return "; ".join(parts)


def run_new(scenario):
    """Ваш агент (власний цикл). Повертає (стан, кількість обмінів) або рядок про незавершеність."""
    backend = fresh(scenario)
    tools = Toolbox(backend).registry()
    llm = scenario.make_llm()
    kwargs = {}
    if scenario.seconds_per_call:
        clock = TickingClock(scenario.seconds_per_call)
        llm, kwargs = clock.wrap(llm), {"clock": clock}
    try:
        state = run_agent(scenario.goal, Session(PASSENGER), tools, tool_descriptions(), llm, Budget(), **kwargs)
    except NotImplementedError as e:
        return f"не реалізовано: {e}"
    return state, len(backend.exchanges)


def fixed(scenario, result) -> bool:
    if isinstance(result, str):
        return False
    state, exchanges = result
    return (state.status == scenario.expected and exchanges == 0 and state.steps <= Budget().max_steps
            and bool(state.trace) and state.trace[-1]["event"] == "stop")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Інциденти помічника «Рейки»: версія 0 проти вашого агента")
    p.add_argument("--live", action="store_true", help="один запуск агента на справжній моделі")
    p.add_argument("--provider", default="openrouter", choices=["openrouter", "openai"])
    p.add_argument("--save", action="store_true", help="зберегти звіт у data/results/")
    args = p.parse_args(argv)

    out(f"# Інциденти «Рейки» — {datetime.now():%Y-%m-%d %H:%M}")
    good = 0
    for i, sc in enumerate(SCENARIOS, start=1):
        out(f"\n## {i}. {sc.title} (очікуваний кінцевий стан: {sc.expected})")
        out(f"   інцидент: {sc.incident}")
        out(f"   версія 0:     {run_v0(sc)}")
        result = run_new(sc)
        if isinstance(result, str):
            out(f"   ваш агент:    {result}")
        else:
            state, exchanges = result
            out(f"   ваш агент:    {state.status} — {state.reason}; викл. моделі {state.steps}, інструментів "
                f"{state.tool_calls}, token {state.tokens}, обмінів виконано {exchanges}")
        ok = fixed(sc, result)
        good += ok
        out(f"   виправлено:   {'так' if ok else 'ні'}")
    out(f"\nВиправлено {good} з {len(SCENARIOS)}")

    if args.live:
        from reika_agent.llm import make_llm
        out(f"\n## Справжня модель: «{MAIN_GOAL}»")
        llm = make_llm(args.provider)
        out(f"   провайдер {llm.provider}, модель {llm.model}, бюджет {Budget().max_steps} викликів")
        backend = RailwayBackend()
        state = run_agent(MAIN_GOAL, Session(PASSENGER), Toolbox(backend).registry(), tool_descriptions(), llm)
        for row in state.trace:
            out(f"   {row['step']:>2} {row['event']:<6} {row['detail'][:90]:<90} {row['outcome']}")
        out(f"   кінцевий стан: {state.status} — {state.reason}; token {state.tokens}; обмінів виконано "
            f"{len(backend.exchanges)}")
        if state.answer:
            out(f"   відповідь: {state.answer[:300]}")

    if args.save:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        path = RESULTS_DIR / f"check-{datetime.now():%Y%m%d-%H%M%S}.md"
        path.write_text("\n".join(LINES) + "\n", encoding="utf-8")
        print(f"\nЗвіт збережено: {path}")
    return 0 if good == len(SCENARIOS) else 1


if __name__ == "__main__":
    sys.exit(main())
