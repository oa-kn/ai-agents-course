from .domain import Proposal, Session


MAX_AGENT_STEPS = 2


def apply_proposal(session: Session, proposal: Proposal) -> Session:
    """Apply only an application-approved transition.

    TODO(student): implement the three-action policy, two-step budget and
    semantic validation described in README.md. Never accept a model-supplied
    approval and never write files from this function.
    """
    raise NotImplementedError("TODO: implement application-owned action policy")


def approve_by_human(session: Session) -> Session:
    if session.status != "awaiting_human_approval":
        raise ValueError("Only a reviewed specification can be approved")
    session.status = "approved"
    session.events.append("human_approved")
    return session
