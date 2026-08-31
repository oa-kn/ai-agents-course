"""Bounded Issue-to-Spec agent for the LT03 lecturer demonstration."""

from .agent import apply_proposal, approve_specification
from .domain import AgentProposal, AgentState, SpecificationDraft

__all__ = [
    "AgentProposal",
    "AgentState",
    "SpecificationDraft",
    "apply_proposal",
    "approve_specification",
]
