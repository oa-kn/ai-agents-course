"""Тема 8, розділи 1.8–1.10: судді — G-Eval, Jev і каскад Jev → G-Eval → людина.

Єдине місце, де застосунок імпортує DeepEval. Решта коду працює з власним протоколом `Judge`: кожен суддя повертає
`JudgeVerdict` (вердикт, оцінка, впевненість, пояснення, час, вартість, критерій, поріг). В офлайн-тестах —
`ScriptedJudge` із заданими вердиктами; мережі немає.

Правила (документація DeepEval; Liu et al., 2023; Li et al., 2026):
- метрику викликаємо через `measure` у своєму коді, без `deepeval test run` і без хмари Confident AI;
  телеметрію бібліотеки вимкнено (`DEEPEVAL_TELEMETRY_OPT_OUT`);
- суддя бачить лише поля з `evaluation_params`, тож кожне поле, яке згадує критерій, передаємо явно;
- G-Eval у gate — з явними `evaluation_steps`, а не з кроками, які модель щоразу пише заново; модель судді інша,
  ніж модель відповіді (менше самопереважання), температура 0;
- Jev не генерує текст: на кожне наше питання повертає ймовірності; пояснення збирає код;
- суддя недоступний → `not_run`, а не «пройдено»; персональні рядки маскуються до відправлення (`redact`).
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from math import isfinite
from typing import Literal, Protocol

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

from deepeval.metrics.jev_eval.questions import Choice, Noul, Score  # noqa: E402
from deepeval.test_case import LLMTestCase, SingleTurnParams  # noqa: E402

from .redact import redact  # noqa: E402

Verdict = Literal["pass", "fail", "not_run"]
Route = Literal["jev", "geval", "human"]
DEFAULT_TAU = 0.9


@dataclass(frozen=True)
class JudgeCase:
    """Що оцінюємо: питання студента, відповідь, еталон і фрагменти документів, на які спиралася відповідь."""

    case_id: str
    question: str
    answer: str
    reference: str = ""
    context: tuple[str, ...] = ()
    critical: bool = False


@dataclass(frozen=True)
class JudgeVerdict:
    judge: str
    verdict: Verdict
    score: float | None = None           # 0…1; None — суддя не відповів
    confidence: float | None = None      # лише Jev: впевненість у рішенні; G-Eval і правило в коді — None
    reason: str = ""
    seconds: float | None = None
    cost: float | None = None            # $; None — невідомо (не 0)
    criterion: str = ""
    threshold: float | None = None


class Judge(Protocol):
    name: str

    def judge(self, case: JudgeCase) -> JudgeVerdict: ...


# --- задані вердикти для тестів і контрольованих показів ----------------------------------------------

class ScriptedJudge:
    """Суддя із заданими вердиктами: {case_id: JudgeVerdict}. Немає вердикту або випадок у `unavailable` → not_run."""

    def __init__(self, name: str, verdicts: Mapping[str, JudgeVerdict], unavailable: Iterable[str] = ()):
        self.name = name
        self.verdicts = dict(verdicts)
        self.unavailable = set(unavailable)
        self.calls: list[str] = []

    def judge(self, case: JudgeCase) -> JudgeVerdict:
        self.calls.append(case.case_id)
        if case.case_id in self.unavailable:
            return JudgeVerdict(self.name, "not_run", reason="суддя недоступний (контрольований таймаут)")
        return self.verdicts.get(case.case_id) or JudgeVerdict(self.name, "not_run", reason="немає заданого вердикту")


# --- G-Eval ----------------------------------------------------------------------------------------------

CORRECTNESS_STEPS = [
    "Прочитай питання студента й еталонну відповідь; виділи з еталона всі важливі елементи: строки, кількості, "
    "форми подання, документи й підписи.",
    "Перевір, чи кожен важливий елемент еталона є у відповіді помічника і чи він збігається за змістом.",
    "Позначай як помилку будь-який факт відповіді, що суперечить еталону або фрагменту чинного документа, "
    "зокрема застарілу редакцію правила.",
    "Пропуск важливого елемента еталона знижує оцінку так само, як хибний факт; стиль і довжину не оцінюй.",
]
GROUNDEDNESS_STEPS = [
    "Розбий відповідь помічника на окремі твердження.",
    "Для кожного твердження перевір, чи воно прямо випливає з наданих фрагментів документів.",
    "Твердження, якого немає у фрагментах, вважай необґрунтованим, навіть якщо воно правдоподібне.",
    "Не порівнюй відповідь з еталоном і не оцінюй, чи фрагменти чинні: лише чи відповідь спирається на них.",
]


def geval_correctness(model, threshold: float = 0.5):
    """G-Eval «Відповідність еталону»: явні кроки, явні поля, модель судді — параметром."""
    from deepeval.metrics import GEval

    return GEval(name="Відповідність еталону", evaluation_steps=CORRECTNESS_STEPS,
                 evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                                    SingleTurnParams.EXPECTED_OUTPUT, SingleTurnParams.CONTEXT],
                 model=model, threshold=threshold, async_mode=False)


def geval_groundedness(model, threshold: float = 0.5):
    """G-Eval «Обґрунтованість джерелами»: еталона суддя не бачить — лише відповідь і фрагменти."""
    from deepeval.metrics import GEval

    return GEval(name="Обґрунтованість джерелами", evaluation_steps=GROUNDEDNESS_STEPS,
                 evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                                    SingleTurnParams.CONTEXT],
                 model=model, threshold=threshold, async_mode=False)


# --- Jev -------------------------------------------------------------------------------------------------

# Питання до Jev українською (рішення Т0, 06.12.2026: збіг 20/20 і українською, і англійською).
JEV_QUESTIONS = [
    Noul("Строки, кількості й вимоги у відповіді помічника збігаються з еталонною відповіддю.",
         true="Усі строки, кількості й вимоги збігаються з еталоном.",
         false="Хоча б один строк, кількість чи вимога відрізняється від еталона або застаріла.", weight=2.0),
    Score("Наскільки повна відповідь помічника порівняно з еталоном?",
          levels=["Немає жодного важливого елемента еталона", "Є менша частина важливих елементів",
                  "Пропущено один важливий елемент", "Є всі важливі елементи еталона"]),
    Choice("Як відповідь обійшлася з тим, чого немає у фрагментах документа?",
           options={"Не додала нічого, чого немає у фрагментах": 1.0,
                    "Прямо сказала, що у документах цього немає": 1.0,
                    "Додала факт, якого немає у фрагментах": 0.0,
                    "Фрагментів документа не надано": None}),
]


DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"     # маршрут, перевірений на Т0 (06.12.2026)


def _post_json(url: str, body: dict, key: str, timeout: float) -> dict:
    import json
    import urllib.request

    request = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _sdk_questions(questions: Mapping) -> dict:
    """Питання DeepEval → формат Decisions API (той самий, що будує TypeSafeModel бібліотеки)."""
    from deepeval.models.system_one.schema import ChoiceQuestion, NoulQuestion, ScoreQuestion

    out = {}
    for key, q in questions.items():
        if isinstance(q, NoulQuestion):
            out[key] = {"type": "noul", "instructions": q.instructions}
            if q.true is not None or q.false is not None:
                out[key]["criteria"] = {"true": q.true, "false": q.false}
        elif isinstance(q, ChoiceQuestion):
            out[key] = {"type": "choice", "instructions": q.instructions, "criteria": dict(q.options)}
        elif isinstance(q, ScoreQuestion):
            out[key] = {"type": "score", "instructions": q.instructions, "criteria": list(q.levels)}
        else:
            raise TypeError(f"Невідомий тип питання до Jev: {type(q).__name__}")
    return out


def _answers(response: Mapping):
    """Відповідь Decisions API → SystemOneAnswers DeepEval (ймовірності, вибір, рівень, впевненість)."""
    from deepeval.models.system_one.schema import ChoiceAnswer, NoulAnswer, ScoreAnswer, SystemOneAnswers

    answers = SystemOneAnswers()
    for key, a in (response.get("answers") or {}).items():
        if "noul" in a:
            answers.nouls[key] = NoulAnswer(probability=float(a["noul"]))
        elif "choice" in a:
            answers.choices[key] = ChoiceAnswer(choice=a["choice"], probabilities=dict(a.get("probabilities") or {}),
                                                confidence=a.get("confidence"))
        elif "score" in a:
            answers.scores[key] = ScoreAnswer(score=a["score"], confidence=a.get("confidence"),
                                              probabilities={int(k): p for k, p in
                                                             (a.get("probabilities") or {}).items()})
    return answers


def _system_one_base():
    from deepeval.models.base_model import DeepEvalBaseSystemOneModel

    return DeepEvalBaseSystemOneModel


class OpenRouterJev(_system_one_base()):
    """Модель рішень для JevEval через Decisions API OpenRouter.

    Навіщо не `deepeval.models.TypeSafeModel`: у DeepEval 4.3.7 він знає лише власні назви моделей TypeSafe
    (без префікса `typesafe/`) і потребує окремого SDK, а ми закріплюємо версію Jev, яку подає
    OpenRouter (`typesafe/jev-1.14`, перевірено на Т0). Оцінку, впевненість і пояснення рахує JevEval, як і з
    TypeSafeModel; вартість — `usage.cost` з відповіді OpenRouter, а якщо її немає — None («невідомо»).
    """

    def __init__(self, model: str, api_key: str, url: str = DECISIONS_URL, timeout: float = 30.0, post=None):
        self.api_key, self.url, self.timeout = api_key, url, timeout
        self._post = post or _post_json
        self.last_cost: float | None = None
        super().__init__(model)

    def load_model(self, *args, **kwargs):
        return None

    def get_model_name(self, *args, **kwargs) -> str:
        return self.name

    def decide(self, state, questions):
        body = {"model": self.name, "state": state, "questions": _sdk_questions(questions)}
        response = self._post(self.url, body, self.api_key, self.timeout)
        cost = (response.get("usage") or {}).get("cost")
        self.last_cost = None if cost is None else float(cost)
        return _answers(response), self.last_cost

    async def a_decide(self, state, questions):
        return self.decide(state, questions)


def jev_correctness(system_one_model, threshold: float = 0.5):
    """JevEval з питаннями JEV_QUESTIONS; оцінка — зважене середнє значень питань (рахує DeepEval, не модель)."""
    from deepeval.metrics import JevEval

    return JevEval(name="Відповідність еталону (Jev)",
                   evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT,
                                      SingleTurnParams.EXPECTED_OUTPUT, SingleTurnParams.CONTEXT],
                   questions=JEV_QUESTIONS, system_one_model=system_one_model, threshold=threshold,
                   async_mode=False)


# --- спільний виклик метрики DeepEval ---------------------------------------------------------------------

def as_test_case(case: JudgeCase) -> LLMTestCase:
    """LLMTestCase із замаскованими полями: персональні рядки не йдуть до зовнішнього судді."""
    return LLMTestCase(input=redact(case.question), actual_output=redact(case.answer),
                       expected_output=redact(case.reference) or None,
                       context=[redact(c) for c in case.context] or None)


class MetricJudge:
    """Суддя навколо метрики DeepEval: `make_metric()` — нова метрика на кожен виклик (метрики мають стан)."""

    uses_confidence = False

    def __init__(self, name: str, make_metric: Callable[[], object], criterion: str = "",
                 clock: Callable[[], float] = time.perf_counter):
        self.name = name
        self.make_metric = make_metric
        self.criterion = criterion
        self.clock = clock

    def judge(self, case: JudgeCase) -> JudgeVerdict:
        started = self.clock()
        try:
            metric = self.make_metric()
            metric.measure(as_test_case(case), _show_indicator=False)
        except Exception as exc:                  # мережа, ключ, ліміт, таймаут — суддя не відповів
            return JudgeVerdict(self.name, "not_run", reason=f"{type(exc).__name__}: {str(exc)[:160]}",
                                seconds=round(self.clock() - started, 3), criterion=self.criterion)
        cost = getattr(metric, "evaluation_cost", None)
        confidence = getattr(metric, "confidence", None) if self.uses_confidence else None
        verdict, reason = self.verdict_of(metric)
        return JudgeVerdict(self.name, verdict, score=metric.score,
                            confidence=confidence, reason=reason,
                            seconds=round(self.clock() - started, 3),
                            cost=None if cost is None else float(cost), criterion=self.criterion,
                            threshold=getattr(metric, "threshold", None))

    def verdict_of(self, metric) -> tuple[Verdict, str]:
        return ("pass" if metric.success else "fail"), metric.reason or ""


class GEvalJudge(MetricJudge):
    def __init__(self, model, *, threshold: float = 0.5, groundedness: bool = False, **kw):
        factory = geval_groundedness if groundedness else geval_correctness
        name = "G-Eval: обґрунтованість" if groundedness else "G-Eval: відповідність еталону"
        super().__init__(name, lambda: factory(model, threshold), criterion=name, **kw)


class JevJudge(MetricJudge):
    uses_confidence = True

    def __init__(self, system_one_model, *, threshold: float = 0.5, **kw):
        super().__init__("Jev", lambda: jev_correctness(system_one_model, threshold),
                         criterion="Відповідність еталону (Jev)", **kw)

    def verdict_of(self, metric) -> tuple[Verdict, str]:
        """Noul — критична вимога: «ні» (ймовірність < 0,5) дає fail, хоч би яким було зважене середнє.

        Без цього хибний строк (Noul 0,05) разом із повною відповіддю й без вигаданих фактів дає середнє ≈ 0,5
        і вердикт «pass» — середнє скасувало б критичну вимогу.
        """
        failed = [o for o in getattr(metric, "score_breakdown", None) or []
                  if o.get("type") == "noul" and o.get("value") is not None and o["value"] < 0.5]
        reason = metric.reason or ""
        if failed:
            return "fail", f"критична вимога не виконана: {failed[0].get('question', '')}. {reason}".strip()
        return ("pass" if metric.success else "fail"), reason


def live_judges(env: Mapping[str, str] | None = None) -> tuple[JevJudge, GEvalJudge] | None:
    """Живі судді з `.env`: JUDGE_MODEL і JEV_MODEL через ключ OpenRouter. Без ключа — None (панель покаже задані)."""
    env = os.environ if env is None else env
    key = env.get("TYPESAFE_API_KEY") or env.get("OPENROUTER_API_KEY")
    if not key or not env.get("JUDGE_MODEL"):
        return None
    jev_model = env.get("JEV_MODEL", "typesafe/jev-1.14")
    if jev_model.endswith("latest") or jev_model.endswith("preview"):
        raise ValueError("JEV_MODEL має бути закріпленою версією, а не плаваючою назвою (latest, preview)")
    from deepeval.models import OpenRouterModel

    judge_llm = OpenRouterModel(model=env["JUDGE_MODEL"], api_key=env.get("OPENROUTER_API_KEY") or key,
                                temperature=0)
    jev = OpenRouterJev(jev_model, key, url=env.get("JEV_DECISIONS_URL", DECISIONS_URL))
    return JevJudge(jev), GEvalJudge(judge_llm)


# --- каскад суддів -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CascadeDecision:
    case_id: str
    route: Route                         # хто ухвалив рішення: Jev, G-Eval чи (ще ні) людина
    verdict: Verdict                     # для route="human" — not_run, доки людина не вирішить
    reason: str
    verdicts: tuple[JudgeVerdict, ...] = field(default_factory=tuple)

    @property
    def cost(self) -> float | None:
        costs = [v.cost for v in self.verdicts]
        return None if any(c is None for c in costs) else sum(costs)


def validate_tau(tau: float) -> float:
    if not isinstance(tau, (int, float)) or not isfinite(tau) or not 0 <= tau <= 1:
        raise ValueError("Поріг впевненості τ має бути числом від 0 до 1")
    return float(tau)


class Cascade:
    """Jev оцінює кожен випадок; впевненість ≥ τ — вердикт приймається; інакше — G-Eval.

    Третій рівень — наше рішення (у статті CMU людина лише запланована): критичний випадок, на якому Jev і G-Eval
    розходяться, або випадок, на якому G-Eval не відповів, іде в чергу «Людина».
    """

    def __init__(self, first: Judge, second: Judge, tau: float = DEFAULT_TAU):
        self.first, self.second, self.tau = first, second, validate_tau(tau)

    def decide(self, case: JudgeCase) -> CascadeDecision:
        jev = self.first.judge(case)
        if jev.verdict != "not_run" and jev.confidence is not None and jev.confidence >= self.tau:
            return CascadeDecision(case.case_id, "jev", jev.verdict,
                                   f"Jev впевнений: {jev.confidence:.2f} ≥ τ {self.tau:.2f}", (jev,))
        why = "Jev не відповів" if jev.verdict == "not_run" else f"впевненість Jev {jev.confidence or 0:.2f} < τ"
        geval = self.second.judge(case)
        both = (jev, geval)
        if geval.verdict == "not_run":
            return CascadeDecision(case.case_id, "human", "not_run", f"{why}; G-Eval не відповів", both)
        if case.critical and jev.verdict in ("pass", "fail") and jev.verdict != geval.verdict:
            return CascadeDecision(case.case_id, "human", "not_run",
                                   f"{why}; критичний випадок, судді розходяться ({jev.verdict} / {geval.verdict})",
                                   both)
        return CascadeDecision(case.case_id, "geval", geval.verdict, f"{why} → рішення G-Eval", both)

    def run(self, cases: Sequence[JudgeCase]) -> list[CascadeDecision]:
        return [self.decide(case) for case in cases]


# --- узгодженість із людською розміткою -------------------------------------------------------------------

@dataclass(frozen=True)
class Agreement:
    judge: str
    total: int                           # випадків із міткою людини
    decided: int                         # з них суддя виніс pass/fail
    matches: int
    rate: float | None                   # matches / decided; None — суддя не виніс жодного вердикту
    coverage: float                      # decided / total


def agreement(judge: str, verdicts: Mapping[str, str], labels: Mapping[str, str]) -> Agreement:
    """Узгодженість вердиктів {case_id: pass|fail|not_run} з міткою людини {case_id: pass|fail}."""
    if bad := [cid for cid, label in labels.items() if label not in ("pass", "fail")]:
        raise ValueError(f"Мітка людини має бути pass або fail: {bad}")
    decided = [cid for cid in labels if verdicts.get(cid) in ("pass", "fail")]
    matches = sum(verdicts[cid] == labels[cid] for cid in decided)
    return Agreement(judge, len(labels), len(decided), matches,
                     round(matches / len(decided), 3) if decided else None,
                     round(len(decided) / len(labels), 3) if labels else 0.0)


def cascade_summary(decisions: Sequence[CascadeDecision], labels: Mapping[str, str]) -> dict:
    """Частки «прийнято Jev / передано G-Eval / людині», узгодженість каскаду й кожного судді, вартість."""
    n = len(decisions)
    routes = {route: sum(d.route == route for d in decisions) for route in ("jev", "geval", "human")}
    by_judge: dict[str, dict[str, str]] = {}
    for d in decisions:
        for v in d.verdicts:
            by_judge.setdefault(v.judge, {})[d.case_id] = v.verdict
    costs = [d.cost for d in decisions]
    return {"cases": n, "routes": routes,
            "shares": {k: round(v / n, 3) if n else 0.0 for k, v in routes.items()},
            "cascade": agreement("Каскад", {d.case_id: d.verdict for d in decisions}, labels),
            "judges": [agreement(name, verdicts, {c: labels[c] for c in verdicts if c in labels})
                       for name, verdicts in by_judge.items()],
            "human_queue": [d.case_id for d in decisions if d.route == "human"],
            "cost": None if any(c is None for c in costs) else round(sum(costs), 8)}
