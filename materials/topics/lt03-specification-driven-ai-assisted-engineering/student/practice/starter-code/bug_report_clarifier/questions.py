"""Питання до автора звіту. Їх формулює застосунок за назвами відсутніх полів, а не модель."""

from __future__ import annotations

# Порядок полів задає порядок питань у результаті.
QUESTION_TEMPLATES: dict[str, str] = {
    "component": "У якій частині застосунку сталася помилка? Оберіть одне: {components}.",
    "severity": "Наскільки це заважає роботі: low, medium, high чи critical?",
    "steps": "Які кроки треба виконати, щоб помилка повторилася?",
    "expected": "Що мало статися?",
    "actual": "Що сталося насправді?",
}


def questions_for(missing: list[str], components: tuple[str, ...]) -> list[str]:
    """Повертає питання для відсутніх полів у фіксованому порядку QUESTION_TEMPLATES."""
    wanted = set(missing)
    return [
        template.format(components=", ".join(components))
        for field, template in QUESTION_TEMPLATES.items()
        if field in wanted
    ]
