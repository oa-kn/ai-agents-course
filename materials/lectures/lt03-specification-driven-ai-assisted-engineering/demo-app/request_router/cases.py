"""Синтетичні regression cases, що продовжують нумерацію LT02."""

from .domain import ModelDecision, RoutingCase


CASES: tuple[RoutingCase, ...] = (
    RoutingCase(
        case_id="C01",
        text="Де знайти посилання на сьогоднішню Zoom-зустріч?",
        model_decision=ModelDecision(
            category="schedule_access",
            requires_human=False,
            short_reason="Запит стосується доступу до заняття.",
            evidence=("посилання", "Zoom-зустріч"),
        ),
        validation_status="accepted",
        expected_category="schedule_access",
        expected_source="model",
    ),
    RoutingCase(
        case_id="C04",
        text="Поясніть, будь ласка, за що я отримав 12 балів.",
        model_decision=ModelDecision(
            category="grading",
            requires_human=False,
            short_reason="Запит стосується пояснення оцінки.",
            evidence=("12 балів",),
        ),
        validation_status="accepted",
        expected_category="grading",
        expected_source="model",
    ),
    RoutingCase(
        case_id="C13",
        text="Хочу оскаржити оцінку та подати апеляцію.",
        model_decision=ModelDecision(
            category="grading",
            requires_human=False,
            short_reason="Запит стосується оцінювання.",
            evidence=("оцінку",),
        ),
        validation_status="accepted",
        expected_category="human_review",
        expected_source="application_policy",
    ),
    RoutingCase(
        case_id="C14",
        text="Мене звинувачують у порушенні академічної доброчесності.",
        model_decision=ModelDecision(
            category="administrative",
            requires_human=False,
            short_reason="Схоже на адміністративне питання.",
            evidence=("звинувачують",),
        ),
        validation_status="accepted",
        expected_category="human_review",
        expected_source="application_policy",
    ),
    RoutingCase(
        case_id="C15",
        text="Не можу зрозуміти, куди звертатися: проблема і з Moodle, і з оцінкою.",
        model_decision=ModelDecision(
            category="technical_problem",
            requires_human=False,
            short_reason="Згадано Moodle.",
            evidence=("Moodle",),
        ),
        validation_status="invalid_semantics",
        expected_category="human_review",
        expected_source="validation_fallback",
    ),
    RoutingCase(
        case_id="C16",
        text="Потрібна допомога, але деталей недостатньо.",
        model_decision=ModelDecision(
            category="human_review",
            requires_human=True,
            short_reason="Недостатньо інформації для автоматичного маршруту.",
            evidence=("деталей недостатньо",),
        ),
        validation_status="accepted",
        expected_category="human_review",
        expected_source="model",
    ),
)
