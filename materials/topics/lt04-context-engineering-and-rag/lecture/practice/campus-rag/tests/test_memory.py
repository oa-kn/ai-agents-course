from campus_rag.memory import build_history, rewrite_query, update_summary


def test_sessions_are_isolated(memory):
    memory.add("A", "user", "Мене звати Оля, питаю про апеляцію")
    memory.add("B", "user", "Привіт")
    assert all("Оля" not in m["content"] for m in memory.recent("B"))


def test_window_keeps_last_messages_in_order(memory):
    for i in range(10):
        memory.add("A", "user", f"повідомлення {i}")
    assert [m["content"] for m in memory.recent("A", n=3)] == [
        "повідомлення 7", "повідомлення 8", "повідомлення 9"]


def test_summary_goes_before_window(memory):
    for i in range(8):
        memory.add("A", "user" if i % 2 == 0 else "assistant", f"репліка {i}")
    update_summary(memory, "A", chat=lambda m: "Користувач оскаржує оцінку з математики.", window=6)
    history = build_history(memory, "A", window=6)
    assert history[0]["role"] == "system" and "математики" in history[0]["content"]
    assert len(history) == 7


def test_short_dialogue_has_no_summary(memory):
    memory.add("A", "user", "Привіт")
    update_summary(memory, "A", chat=lambda m: "не мало викликатися", window=6)
    assert memory.summary("A") is None


def test_first_question_is_not_rewritten(memory):
    memory.add("A", "user", "Скільки днів є на апеляцію?")
    def must_not_be_called(messages):
        raise AssertionError("переписувати перше питання не потрібно")
    assert rewrite_query(memory, "A", "Скільки днів є на апеляцію?", must_not_be_called) == \
        "Скільки днів є на апеляцію?"


def test_follow_up_is_rewritten_with_history(memory):
    memory.add("A", "user", "Скільки днів є на апеляцію?")
    memory.add("A", "assistant", "Три робочі дні.")
    memory.add("A", "user", "А якщо я запізнився на три дні?")
    seen = {}
    def fake(messages):
        seen["prompt"] = messages[0]["content"]
        return "Чи можна подати апеляцію, якщо минуло три робочі дні?"
    query = rewrite_query(memory, "A", "А якщо я запізнився на три дні?", fake)
    assert "апеляцію" in query
    assert "Скільки днів є на апеляцію?" in seen["prompt"]


def test_forget_removes_session(memory):
    memory.add("A", "user", "мій пароль 12345")
    memory.forget("A")
    assert memory.recent("A") == []


def test_rewrite_uses_goal_from_summary_after_it_leaves_window(memory):
    memory.set_summary("A", "Мета: оскаржити оцінку з математики.")
    for i in range(8):
        memory.add("A", "assistant", f"Проміжна відповідь {i}")
    memory.add("A", "user", "А який строк?")
    def chat(messages):
        assert "оскаржити оцінку з математики" in messages[0]["content"]
        assert "Проміжна відповідь 0" not in messages[0]["content"]
        return "Який строк оскарження оцінки з математики?"
    assert "математики" in rewrite_query(memory, "A", "А який строк?", chat, window=4)
