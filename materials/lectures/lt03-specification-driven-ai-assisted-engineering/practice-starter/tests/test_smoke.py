import unittest

from issue_to_spec.domain import Proposal, Session
from issue_to_spec.policy import MAX_AGENT_STEPS


class StarterSmokeTest(unittest.TestCase):
    def test_public_contract_is_ready_for_student_implementation(self) -> None:
        session = Session(issue="Кнопка збереження не має доступної назви")
        proposal = Proposal(action="ask_clarification", question="Який екран і стан?")

        self.assertEqual("needs_agent_step", session.status)
        self.assertEqual("ask_clarification", proposal.action)
        self.assertEqual(2, MAX_AGENT_STEPS)


if __name__ == "__main__":
    unittest.main()
