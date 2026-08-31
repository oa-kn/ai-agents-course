"""Visible state and contracts of the bounded Issue-to-Spec agent."""

from dataclasses import dataclass, replace
from typing import Literal


AgentAction = Literal["ask_clarification", "draft_specification", "escalate_to_human"]
AgentStatus = Literal[
    "needs_agent_step",
    "waiting_for_clarification",
    "awaiting_human_approval",
    "approved",
    "human_review",
]


@dataclass(frozen=True)
class SpecificationDraft:
    """Course-sized specification draft; still not an approved requirement."""

    intent: str
    acceptance_criteria: tuple[str, ...]
    negative_case: str
    non_goals: tuple[str, ...]
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class AgentProposal:
    """One structured model proposal for the next bounded action."""

    action: AgentAction
    reason: str
    clarification_question: str | None = None
    draft: SpecificationDraft | None = None


@dataclass(frozen=True)
class AgentState:
    """Application-owned state; the model cannot mutate it directly."""

    issue: str
    status: AgentStatus = "needs_agent_step"
    steps_used: int = 0
    clarification_answer: str | None = None
    draft: SpecificationDraft | None = None
    last_event: str = "issue_received"

    def with_clarification(self, answer: str) -> "AgentState":
        if self.status != "waiting_for_clarification":
            raise ValueError("Уточнення дозволене лише після ask_clarification.")
        if not answer.strip():
            raise ValueError("Відповідь на уточнення не може бути порожньою.")
        return replace(
            self,
            status="needs_agent_step",
            clarification_answer=answer.strip(),
            last_event="clarification_received",
        )
