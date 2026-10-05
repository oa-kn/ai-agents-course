"""Тест нормалізації кроків відтворення.

Завдання практичної: з'ясуйте, що саме доводить цей тест і чи може він упасти,
якщо normalize_steps зламається. Перепишіть його так, щоб очікування бралося
зі специфікації, а не з коду, який тест перевіряє.
"""

from bug_report_clarifier.policy import normalize_steps

RAW_STEPS = ["1. Відкрити  кошик", "   ", "2) Натиснути «Оплатити»", "- Дочекатися відповіді"]


def test_steps_are_normalized_consistently():
    expected = [step for step in (normalize_steps([raw]) for raw in RAW_STEPS) for step in step]
    assert normalize_steps(RAW_STEPS) == expected
