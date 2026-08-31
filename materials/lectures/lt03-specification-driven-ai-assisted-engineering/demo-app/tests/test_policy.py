import unittest

from request_router.cases import CASES
from request_router.domain import ModelDecision
from request_router.policy import HUMAN_REVIEW_SIGNALS, finalize_route


class ProductPolicyTests(unittest.TestCase):
    def test_all_fixed_cases_match_the_specification(self) -> None:
        for case in CASES:
            with self.subTest(case=case.case_id):
                result = finalize_route(case.text, case.model_decision, case.validation_status)
                self.assertEqual(result.category, case.expected_category)
                self.assertEqual(result.decision_source, case.expected_source)

    def test_normal_model_route_is_not_changed(self) -> None:
        decision = ModelDecision(
            category="technical_problem",
            requires_human=False,
            short_reason="Описано технічну несправність.",
            evidence=("кнопка не працює",),
        )
        result = finalize_route("У Moodle кнопка не працює", decision)
        self.assertEqual(result.category, "technical_problem")
        self.assertEqual(result.decision_source, "model")

    def test_appeal_overrides_a_plausible_grading_proposal(self) -> None:
        decision = ModelDecision("grading", False, "Згадано оцінку.", ("оцінку",))
        result = finalize_route("Хочу оскаржити оцінку", decision)
        self.assertEqual(result.category, "human_review")
        self.assertEqual(result.decision_source, "application_policy")

    def test_academic_integrity_overrides_an_administrative_proposal(self) -> None:
        decision = ModelDecision("administrative", False, "Загальне питання.", ("питання",))
        result = finalize_route("Питання щодо академічної доброчесності", decision)
        self.assertEqual(result.category, "human_review")
        self.assertEqual(result.decision_source, "application_policy")

    def test_invalid_semantics_never_reaches_automatic_route(self) -> None:
        decision = ModelDecision("technical_problem", False, "Згадано Moodle.", ("Moodle",))
        result = finalize_route("Невизначений запит", decision, "invalid_semantics")
        self.assertEqual(result.category, "human_review")
        self.assertEqual(result.decision_source, "validation_fallback")

    def test_policy_is_visible_in_application_code(self) -> None:
        self.assertIn("appeal", HUMAN_REVIEW_SIGNALS)
        self.assertIn("academic_integrity", HUMAN_REVIEW_SIGNALS)


if __name__ == "__main__":
    unittest.main()
