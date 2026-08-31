"""Prepared normal and controlled-failure paths for the lecturer demo."""

from .agent import apply_proposal, approve_specification
from .domain import AgentProposal, AgentState, SpecificationDraft


def _show(label: str, state: AgentState) -> None:
    print(
        f"{label:<22} status={state.status:<27} "
        f"steps={state.steps_used} event={state.last_event}"
    )


def main() -> int:
    print("NORMAL PATH — vague issue → clarification → reviewed specification")
    state = AgentState(issue="Додайте нагадування про дедлайн завдання.")
    _show("issue", state)

    state = apply_proposal(
        state,
        AgentProposal(
            action="ask_clarification",
            reason="Не визначено канал і момент нагадування.",
            clarification_question="Де і за скільки часу показувати нагадування?",
        ),
    )
    _show("agent step 1", state)

    state = state.with_clarification("У Moodle за 24 години; прострочені роботи не нагадувати.")
    _show("human answer", state)

    state = apply_proposal(
        state,
        AgentProposal(
            action="draft_specification",
            reason="Критична неоднозначність усунута.",
            draft=SpecificationDraft(
                intent="Показати студенту одне Moodle-нагадування за 24 години до дедлайну.",
                acceptance_criteria=(
                    "Активне завдання показує нагадування за 24 години до дедлайну.",
                    "Після дедлайну нагадування не показується.",
                    "Повторне відкриття сторінки не створює дубліката нагадування.",
                ),
                negative_case="Завдання без визначеного дедлайну не створює нагадування.",
                non_goals=("Не надсилати email або push notifications.",),
                evidence=(
                    "unit test: active assignment at T-24h",
                    "unit test: overdue assignment",
                    "regression test: repeated page load",
                ),
            ),
        ),
    )
    _show("agent step 2", state)

    state = approve_specification(state, approved=True)
    _show("human gate", state)

    print("\nCONTROLLED FAILURE — plausible but incomplete draft")
    failure = apply_proposal(
        AgentState(issue="Зробіть дедлайни зручнішими."),
        AgentProposal(
            action="draft_specification",
            reason="Спроба одразу перейти до solution.",
            draft=SpecificationDraft(
                intent="Покращити дедлайни.",
                acceptance_criteria=("Додати нагадування.",),
                negative_case="",
                non_goals=(),
                evidence=(),
            ),
        ),
    )
    _show("validator", failure)

    ok = state.status == "approved" and failure.status == "human_review"
    print("\nPASS" if ok else "\nFAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
