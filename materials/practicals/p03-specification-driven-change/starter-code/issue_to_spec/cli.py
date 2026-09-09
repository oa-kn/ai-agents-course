from .domain import Session


def main() -> int:
    session = Session(issue="Обраний студентом bounded issue")
    print(f"status={session.status}; steps={session.steps_used}; event={session.events[-1]}")
    print("Наступний крок: сформуйте proposal і пропустіть його через application policy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
