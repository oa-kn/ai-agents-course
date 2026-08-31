"""Application-owned execution policy for a maximum two-step spec agent."""

from dataclasses import replace

from .domain import AgentProposal, AgentState, SpecificationDraft


MAX_AGENT_STEPS = 2


def _draft_errors(draft: SpecificationDraft | None) -> tuple[str, ...]:
    if draft is None:
        return ("missing_draft",)

    errors: list[str] = []
    if not draft.intent.strip():
        errors.append("missing_intent")
    if len(draft.acceptance_criteria) < 3:
        errors.append("too_few_acceptance_criteria")
    if not draft.negative_case.strip():
        errors.append("missing_negative_case")
    if not draft.non_goals:
        errors.append("missing_non_goal")
    if len(draft.evidence) < len(draft.acceptance_criteria):
        errors.append("insufficient_evidence_mapping")
    return tuple(errors)


def apply_proposal(state: AgentState, proposal: AgentProposal) -> AgentState:
    """Validate one proposal and let the application choose the resulting state."""

    if state.status != "needs_agent_step":
        raise ValueError(f"Agent step заборонений зі стану {state.status!r}.")
    if state.steps_used >= MAX_AGENT_STEPS:
        return replace(state, status="human_review", last_event="step_budget_exhausted")

    next_steps = state.steps_used + 1

    if proposal.action == "escalate_to_human":
        return replace(
            state,
            status="human_review",
            steps_used=next_steps,
            last_event="agent_requested_human_review",
        )

    if proposal.action == "ask_clarification":
        if not (proposal.clarification_question or "").strip():
            return replace(
                state,
                status="human_review",
                steps_used=next_steps,
                last_event="invalid_clarification_proposal",
            )
        if next_steps >= MAX_AGENT_STEPS:
            return replace(
                state,
                status="human_review",
                steps_used=next_steps,
                last_event="no_budget_for_clarification_answer",
            )
        return replace(
            state,
            status="waiting_for_clarification",
            steps_used=next_steps,
            last_event=f"question:{proposal.clarification_question.strip()}",
        )

    errors = _draft_errors(proposal.draft)
    if errors:
        return replace(
            state,
            status="human_review",
            steps_used=next_steps,
            last_event="invalid_draft:" + ",".join(errors),
        )

    return replace(
        state,
        status="awaiting_human_approval",
        steps_used=next_steps,
        draft=proposal.draft,
        last_event="draft_ready_for_human_review",
    )


def approve_specification(state: AgentState, *, approved: bool) -> AgentState:
    """Human gate: only a reviewed draft can become the accepted oracle."""

    if state.status != "awaiting_human_approval":
        raise ValueError("Погодити можна лише draft, який очікує human approval.")
    return replace(
        state,
        status="approved" if approved else "human_review",
        last_event="human_approved" if approved else "human_rejected",
    )
