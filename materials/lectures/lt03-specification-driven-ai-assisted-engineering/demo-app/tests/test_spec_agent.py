import unittest

from spec_agent.agent import apply_proposal, approve_specification
from spec_agent.domain import AgentProposal, AgentState, SpecificationDraft


def valid_draft() -> SpecificationDraft:
    return SpecificationDraft(
        intent="Показати одне нагадування за 24 години до дедлайну.",
        acceptance_criteria=("T-24h", "no overdue", "no duplicate"),
        negative_case="No deadline means no reminder.",
        non_goals=("No email.",),
        evidence=("test 1", "test 2", "test 3"),
    )


class IssueToSpecAgentTests(unittest.TestCase):
    def test_agent_can_ask_once_then_prepare_a_draft(self) -> None:
        state = AgentState(issue="Додайте нагадування.")
        state = apply_proposal(
            state,
            AgentProposal("ask_clarification", "Missing timing.", "Коли нагадувати?"),
        )
        self.assertEqual(state.status, "waiting_for_clarification")
        state = state.with_clarification("За 24 години.")
        state = apply_proposal(
            state,
            AgentProposal("draft_specification", "Ready.", draft=valid_draft()),
        )
        self.assertEqual(state.status, "awaiting_human_approval")
        self.assertEqual(state.steps_used, 2)

    def test_incomplete_draft_is_escalated(self) -> None:
        draft = SpecificationDraft("Vague", ("one",), "", (), ())
        state = apply_proposal(
            AgentState(issue="Покращіть дедлайни."),
            AgentProposal("draft_specification", "Too early.", draft=draft),
        )
        self.assertEqual(state.status, "human_review")
        self.assertIn("invalid_draft", state.last_event)

    def test_empty_clarification_question_is_rejected(self) -> None:
        state = apply_proposal(
            AgentState(issue="Покращіть дедлайни."),
            AgentProposal("ask_clarification", "Missing detail.", "  "),
        )
        self.assertEqual(state.status, "human_review")

    def test_second_clarification_is_not_allowed_by_budget(self) -> None:
        state = AgentState(
            issue="Покращіть дедлайни.",
            steps_used=1,
            status="needs_agent_step",
        )
        state = apply_proposal(
            state,
            AgentProposal("ask_clarification", "Still vague.", "Що саме?"),
        )
        self.assertEqual(state.status, "human_review")
        self.assertEqual(state.last_event, "no_budget_for_clarification_answer")

    def test_model_cannot_approve_its_own_draft(self) -> None:
        state = apply_proposal(
            AgentState(issue="Додайте нагадування."),
            AgentProposal("draft_specification", "Ready.", draft=valid_draft()),
        )
        self.assertEqual(state.status, "awaiting_human_approval")
        approved = approve_specification(state, approved=True)
        self.assertEqual(approved.status, "approved")
        self.assertEqual(approved.last_event, "human_approved")

    def test_agent_step_cannot_run_after_approval(self) -> None:
        state = apply_proposal(
            AgentState(issue="Додайте нагадування."),
            AgentProposal("draft_specification", "Ready.", draft=valid_draft()),
        )
        state = approve_specification(state, approved=True)
        with self.assertRaises(ValueError):
            apply_proposal(state, AgentProposal("escalate_to_human", "Unexpected."))


if __name__ == "__main__":
    unittest.main()
