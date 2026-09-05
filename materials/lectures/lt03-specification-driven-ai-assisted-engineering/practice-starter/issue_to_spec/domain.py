from dataclasses import dataclass, field
from typing import Literal


Action = Literal["ask_clarification", "draft_specification", "escalate_to_human"]
Status = Literal[
    "needs_agent_step",
    "waiting_for_clarification",
    "awaiting_human_approval",
    "human_review",
    "approved",
]


@dataclass(frozen=True)
class Proposal:
    action: Action
    question: str = ""
    goal: str = ""
    acceptance_criteria: tuple[str, ...] = ()
    negative_case: str = ""
    non_goal: str = ""
    evidence_mapping: tuple[str, ...] = ()


@dataclass
class Session:
    issue: str
    status: Status = "needs_agent_step"
    steps_used: int = 0
    events: list[str] = field(default_factory=lambda: ["issue_received"])
