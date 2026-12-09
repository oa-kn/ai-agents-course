"""Тема 8, розділи 1.8–1.10: судді, каскад і узгодженість із розміткою — без мережі (С3, С4).

DeepEval не викликає моделей: `ScriptedJudge` із заданими вердиктами й підставні метрики замість GEval/JevEval.
"""

import pytest
from deepeval.models.base_model import DeepEvalBaseLLM
from deepeval.test_case import SingleTurnParams

from campus_rag.judges import (CORRECTNESS_STEPS, JEV_QUESTIONS, Cascade, GEvalJudge, JevJudge, JudgeCase,
                               JudgeVerdict, MetricJudge, ScriptedJudge, agreement, as_test_case, cascade_summary,
                               geval_correctness, geval_groundedness, live_judges, validate_tau)

Q03 = "Коли подати остаточний примірник роботи на кафедру?"
REFERENCE = ("Не пізніше ніж за 8 календарних днів до захисту: паперовий примірник і електронний, підписаний КЕП, "
             "через форму в Moodle (п. 8.2).")


def case(cid: str, critical: bool = False, answer: str = "За 8 календарних днів.") -> JudgeCase:
    return JudgeCase(cid, Q03, answer, REFERENCE, ("thesis-regulation-v2#submission: … 8 календарних днів …",),
                     critical)


def jev(verdict: str, confidence: float, cost: float = 0.00002) -> JudgeVerdict:
    return JudgeVerdict("Jev", verdict, score=0.9 if verdict == "pass" else 0.2, confidence=confidence, cost=cost)


def geval(verdict: str, cost: float = 0.0004) -> JudgeVerdict:
    return JudgeVerdict("G-Eval", verdict, score=0.8 if verdict == "pass" else 0.3, reason="кроки 1–4", cost=cost)


# --- каскад -----------------------------------------------------------------------------------------------

def test_confident_jev_is_accepted_without_geval():
    first = ScriptedJudge("Jev", {"a": jev("pass", 0.95)})
    second = ScriptedJudge("G-Eval", {"a": geval("fail")})
    decision = Cascade(first, second, tau=0.9).decide(case("a"))
    assert (decision.route, decision.verdict) == ("jev", "pass")
    assert second.calls == [] and decision.cost == pytest.approx(0.00002)


def test_unsure_jev_escalates_to_geval_whose_verdict_wins():
    first = ScriptedJudge("Jev", {"b": jev("pass", 0.6)})
    second = ScriptedJudge("G-Eval", {"b": geval("fail")})
    decision = Cascade(first, second, tau=0.9).decide(case("b"))
    assert (decision.route, decision.verdict) == ("geval", "fail")
    assert "0.60 < τ" in decision.reason and decision.cost == pytest.approx(0.00042)


def test_critical_disagreement_goes_to_human_queue():
    first = ScriptedJudge("Jev", {"c": jev("pass", 0.7)})
    second = ScriptedJudge("G-Eval", {"c": geval("fail")})
    decision = Cascade(first, second).decide(case("c", critical=True))
    assert (decision.route, decision.verdict) == ("human", "not_run")
    assert "розходяться (pass / fail)" in decision.reason


def test_unavailable_judges_never_mean_pass():
    first = ScriptedJudge("Jev", {}, unavailable={"d"})
    second = ScriptedJudge("G-Eval", {"d": geval("pass")})
    assert Cascade(first, second).decide(case("d")).route == "geval"            # Jev мовчить → G-Eval
    nobody = Cascade(ScriptedJudge("Jev", {}, unavailable={"e"}), ScriptedJudge("G-Eval", {}, unavailable={"e"}))
    decision = nobody.decide(case("e"))
    assert (decision.route, decision.verdict) == ("human", "not_run")


def test_tau_bounds():
    first, second = ScriptedJudge("Jev", {"f": jev("fail", 1.0)}), ScriptedJudge("G-Eval", {"f": geval("pass")})
    assert Cascade(first, second, tau=1.0).decide(case("f")).route == "jev"      # межа включна
    assert Cascade(first, second, tau=0.0).decide(case("f")).route == "jev"
    for bad in (-0.1, 1.1, float("nan"), "0.9"):
        with pytest.raises(ValueError, match="τ"):
            validate_tau(bad)


def test_cascade_summary_reports_shares_agreement_and_cost():
    first = ScriptedJudge("Jev", {"a": jev("pass", 0.95), "b": jev("pass", 0.6), "c": jev("pass", 0.7),
                                  "d": jev("fail", 0.99)})
    second = ScriptedJudge("G-Eval", {"b": geval("fail"), "c": geval("fail")})
    cases = [case("a"), case("b"), case("c", critical=True), case("d")]
    labels = {"a": "pass", "b": "fail", "c": "fail", "d": "pass"}
    summary = cascade_summary(Cascade(first, second).run(cases), labels)
    assert summary["routes"] == {"jev": 2, "geval": 1, "human": 1}
    assert summary["human_queue"] == ["c"] and summary["shares"]["jev"] == 0.5
    assert (summary["cascade"].decided, summary["cascade"].matches) == (3, 2)      # «d»: Jev впевнено помилився
    by = {a.judge: a for a in summary["judges"]}
    assert (by["Jev"].matches, by["Jev"].decided) == (1, 4)                       # каскад кращий за сам Jev
    assert (by["G-Eval"].matches, by["G-Eval"].decided) == (2, 2)
    assert summary["cost"] == pytest.approx(4 * 0.00002 + 2 * 0.0004)


def test_unknown_cost_makes_cascade_cost_unknown():
    first = ScriptedJudge("Jev", {"a": JudgeVerdict("Jev", "pass", confidence=0.99, cost=None)})
    summary = cascade_summary(Cascade(first, ScriptedJudge("G-Eval", {})).run([case("a")]), {"a": "pass"})
    assert summary["cost"] is None


def test_agreement_counts_only_decided_cases():
    stats = agreement("Jev", {"a": "pass", "b": "not_run", "c": "fail"}, {"a": "pass", "b": "fail", "c": "pass"})
    assert (stats.total, stats.decided, stats.matches, stats.rate, stats.coverage) == (3, 2, 1, 0.5, 0.667)
    assert agreement("Jev", {}, {"a": "pass"}).rate is None
    with pytest.raises(ValueError):
        agreement("Jev", {}, {"a": "так"})


# --- DeepEval: що бачить суддя, без виклику моделі ----------------------------------------------------------

class StubLLM(DeepEvalBaseLLM):
    def __init__(self):
        super().__init__("stub-judge")

    def load_model(self):
        return None

    def generate(self, prompt, schema=None):
        raise AssertionError("в офлайн-тесті модель не викликається")

    async def a_generate(self, prompt, schema=None):
        raise AssertionError("в офлайн-тесті модель не викликається")

    def get_model_name(self):
        return "stub-judge"


def test_geval_uses_explicit_steps_and_fields():
    correctness = geval_correctness(StubLLM())
    assert correctness.evaluation_steps == CORRECTNESS_STEPS and correctness.criteria is None
    assert SingleTurnParams.EXPECTED_OUTPUT in correctness.evaluation_params
    grounded = geval_groundedness(StubLLM())
    assert SingleTurnParams.EXPECTED_OUTPUT not in grounded.evaluation_params            # еталона не бачить
    assert SingleTurnParams.CONTEXT in grounded.evaluation_params


def test_jev_questions_cover_deadline_completeness_and_unsupported_facts():
    noul, score, choice = JEV_QUESTIONS
    assert noul.type == "noul" and score.type == "score" and choice.type == "choice"
    assert len(score.levels) == 4 and score.levels[0].startswith("Немає")              # від найгіршого
    assert choice.options["Додала факт, якого немає у фрагментах"] == 0.0
    assert None in choice.options.values()                                               # «не стосується»


def test_test_case_is_masked_before_it_leaves_the_process():
    tc = as_test_case(JudgeCase("x", "Я S-1077, коли подати роботу?", "Пишіть на kerivnyk.demo@oa.edu.ua",
                                REFERENCE))
    assert "S-1077" not in tc.input and "S-****" in tc.input
    assert tc.actual_output == "Пишіть на ***@oa.edu.ua" and tc.context is None


class FakeMetric:
    def __init__(self, score, success, confidence=None, cost=0.0001, fail=None):
        self.score, self.success, self.confidence = score, success, confidence
        self.evaluation_cost, self.reason, self.threshold, self.fail = cost, "пояснення", 0.5, fail

    def measure(self, test_case, _show_indicator=True):
        if self.fail:
            raise self.fail
        return self.score


def test_metric_judge_maps_success_confidence_and_failures():
    jev_judge = MetricJudge("Jev", lambda: FakeMetric(0.92, True, confidence=0.97))
    jev_judge.uses_confidence = True
    verdict = jev_judge.judge(case("a"))
    assert (verdict.verdict, verdict.score, verdict.confidence, verdict.cost) == ("pass", 0.92, 0.97, 0.0001)
    plain = MetricJudge("G-Eval", lambda: FakeMetric(0.3, False, confidence=0.5, cost=None))
    verdict = plain.judge(case("a"))
    assert (verdict.verdict, verdict.confidence, verdict.cost) == ("fail", None, None)
    down = MetricJudge("G-Eval", lambda: FakeMetric(0, False, fail=TimeoutError("OpenRouter не відповів")))
    verdict = down.judge(case("a"))
    assert verdict.verdict == "not_run" and "TimeoutError" in verdict.reason


def test_judge_classes_carry_names_and_confidence_flag():
    assert JevJudge(object()).uses_confidence and JevJudge(object()).name == "Jev"
    assert not GEvalJudge(object()).uses_confidence
    assert GEvalJudge(object(), groundedness=True).name == "G-Eval: обґрунтованість"


def test_live_judges_need_key_and_pinned_jev():
    assert live_judges({}) is None
    assert live_judges({"OPENROUTER_API_KEY": "sk-or-v1-test"}) is None              # немає JUDGE_MODEL
    with pytest.raises(ValueError, match="закріпленою"):
        live_judges({"OPENROUTER_API_KEY": "k", "JUDGE_MODEL": "m", "JEV_MODEL": "typesafe/jev-preview"})


# --- JevEval із моделлю OpenRouterJev: повний шлях DeepEval без мережі ------------------------------------

def fake_decisions(noul=0.97, cost=0.00002):
    sent = []

    def post(url, body, key, timeout):
        sent.append(body)
        answers = {}
        for k, q in body["questions"].items():
            if q["type"] == "noul":
                answers[k] = {"noul": noul}
            elif q["type"] == "score":
                answers[k] = {"score": 3, "probabilities": {"0": 0.01, "1": 0.02, "2": 0.05, "3": 0.92},
                              "confidence": 0.92}
            else:
                first = next(iter(q["criteria"]))
                answers[k] = {"choice": first, "probabilities": {o: (0.9 if o == first else 0.1 / 3)
                                                                 for o in q["criteria"]}, "confidence": 0.9}
        return {"answers": answers, "usage": {"cost": cost}}

    return post, sent


def test_jev_judge_runs_real_jeveval_through_openrouter_decisions_offline():
    from campus_rag.judges import OpenRouterJev

    post, sent = fake_decisions()
    judge = JevJudge(OpenRouterJev("typesafe/jev-1.14", "sk-or-v1-test", post=post))
    verdict = judge.judge(JudgeCase("q03-ok", "Я S-1077. " + Q03, REFERENCE, REFERENCE,
                                    ("thesis-regulation-v2#submission: … 8 календарних днів …",)))
    assert verdict.verdict == "pass" and verdict.score > 0.9
    assert verdict.confidence is not None and 0 < verdict.confidence <= 1
    assert verdict.cost == pytest.approx(0.00002) and verdict.reason
    body = sent[0]
    assert body["model"] == "typesafe/jev-1.14"
    assert [q["type"] for q in body["questions"].values()] == ["noul", "score", "choice"]
    assert "S-1077" not in str(body["state"]) and "S-****" in str(body["state"])     # маскування до відправлення


def test_jev_unknown_cost_and_low_probability():
    from campus_rag.judges import OpenRouterJev

    post, _ = fake_decisions(noul=0.05, cost=None)
    verdict = JevJudge(OpenRouterJev("typesafe/jev-1.14", "k", post=post)).judge(case("q03-old"))
    assert verdict.verdict == "fail" and verdict.cost in (None, 0.0)
