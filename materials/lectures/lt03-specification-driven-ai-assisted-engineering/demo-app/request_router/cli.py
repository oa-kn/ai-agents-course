"""CLI-демонстрація одного bounded application workflow."""

from .cases import CASES
from .policy import finalize_route


def main() -> int:
    print("case | model proposal       | application result   | source                | check")
    print("-----+----------------------+----------------------+-----------------------+------")
    failures = 0
    for case in CASES:
        result = finalize_route(case.text, case.model_decision, case.validation_status)
        ok = result.category == case.expected_category and result.decision_source == case.expected_source
        failures += int(not ok)
        print(
            f"{case.case_id:<4} | {case.model_decision.category:<20} | "
            f"{result.category:<20} | {result.decision_source:<21} | {'PASS' if ok else 'FAIL'}"
        )

    print()
    if failures:
        print(f"FAIL: {failures} case(s) не відповідають специфікації.")
        return 1
    print("PASS: усі fixed cases відповідають поточній специфікації.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
