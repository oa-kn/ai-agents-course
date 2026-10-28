import numpy as np
import pytest

from campus_rag.text import bag_of_words, cosine, words


def test_words_split_error_code():
    assert words("Помилка E-1042") == ["помилка", "e", "1042"]


def test_bag_of_words_misses_paraphrase():
    a, b = bag_of_words(["Як скинути пароль?", "Не можу увійти в Moodle"])
    assert cosine(a, b) == 0


def test_bag_of_words_ignores_negation():
    a, b = bag_of_words(["Перескладання дозволено", "Перескладання не дозволено"])
    assert cosine(a, b) == pytest.approx(2 / np.sqrt(6))     # ≈ 0,82, як у розділі 2.2


def test_cosine_hand_example():
    a, b, c = np.array([1, 2, 2]), np.array([2, 1, 2]), np.array([2, -1, -2])
    assert cosine(a, b) == pytest.approx(8 / 9)
    assert cosine(a, c) == pytest.approx(-4 / 9)
