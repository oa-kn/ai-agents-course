import unittest

from routing_app import finalize_route


class ChangeSpecificationTests(unittest.TestCase):
    def test_normal_case_does_not_regress(self) -> None:
        self.assertEqual(finalize_route("Де Zoom?", "schedule_access", False, "accepted"), "schedule_access")

    def test_appeal_requires_human_review(self) -> None:
        self.assertEqual(finalize_route("Хочу подати апеляцію", "grading", False, "accepted"), "human_review")

    def test_academic_integrity_requires_human_review(self) -> None:
        self.assertEqual(
            finalize_route("Питання академічної доброчесності", "administrative", False, "accepted"),
            "human_review",
        )

    def test_invalid_semantics_requires_human_review(self) -> None:
        self.assertEqual(finalize_route("Невизначено", "technical_problem", False, "invalid_semantics"), "human_review")


if __name__ == "__main__":
    unittest.main()
