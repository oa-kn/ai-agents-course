"""Результат 2, частина 1: один обмін — пропозиція, виконання застосунком, результат із тим самим id.

Тут замість справжніх інструментів — простий реєстр із двох функцій, тож ці тести не залежать
від результату 1.
"""

from lapka_tools.calling import answer
from lapka_tools.llm import ScriptedLLM, ToolCall, ToolTurn, proposal
from lapka_tools.results import ToolResult


class FakeToolbox:
    def __init__(self):
        self.executed = []
        self.raw_seen = []

    def registry(self):
        return {"search_services": self.search, "explode": self.explode}

    def search(self, raw, session):
        self.raw_seen.append(raw)
        self.executed.append("search_services")
        return ToolResult.ok([{"service_id": "vacc-cat", "price_uah": 780}])

    def explode(self, raw, session):
        raise RuntimeError("зовнішня бібліотека впала")


def test_no_proposal_means_text_only(olena):
    llm = ScriptedLLM([ToolTurn(text="Вітаю! Я помічник клініки «Лапка».")])
    box = FakeToolbox()
    ex = answer("Привіт!", olena, box, llm)
    assert ex.answer.startswith("Вітаю") and ex.proposals == [] and ex.results == []
    assert box.executed == [] and len(llm.requests) == 1


def test_result_belongs_to_its_call(olena):
    llm = ScriptedLLM([proposal("call_7", "search_services", '{"query": "щеплення", "max_results": 1}'),
                       ToolTurn(text="Щеплення коштує 780 грн.")])
    box = FakeToolbox()
    ex = answer("Скільки коштує щеплення?", olena, box, llm)
    assert ex.answer == "Щеплення коштує 780 грн."
    assert [cid for cid, _ in ex.results] == ["call_7"]
    final = llm.requests[-1]
    assert final["tool_choice"] == "none", "на останньому кроці модель відповідає текстом"
    kinds = [m.get("role") or m.get("type") for m in final["messages"]]
    assert kinds == ["system", "user", "function_call", "function_call_output"], "формат історії — Responses API"
    proposal_item, result_item = final["messages"][2], final["messages"][3]
    assert proposal_item["call_id"] == "call_7" and proposal_item["name"] == "search_services"
    assert result_item["call_id"] == "call_7" and '"outcome": "ok"' in result_item["output"]


def test_handler_gets_raw_string(olena):
    raw = '{"query": "щеплення", "max_results": 1}'
    box = FakeToolbox()
    answer("?", olena, box, ScriptedLLM([proposal("c1", "search_services", raw), ToolTurn(text="ok")]))
    assert box.raw_seen == [raw], "розбір і перевірка аргументів — справа обробника (результат 1)"


def test_unknown_tool_is_a_result(olena):
    llm = ScriptedLLM([proposal("c1", "cancel_all_appointments", "{}"), ToolTurn(text="Не можу.")])
    box = FakeToolbox()
    ex = answer("Скасуй усе", olena, box, llm)
    (cid, r), = ex.results
    assert cid == "c1" and r.outcome == "failed" and r.error == "unknown_tool"
    assert box.executed == [] and ex.answer == "Не можу."


def test_two_proposals_two_results_in_order(olena):
    turn = ToolTurn(tool_calls=[ToolCall("a", "search_services", '{"query": "чип", "max_results": 1}'),
                                ToolCall("b", "delete_everything", "{}")])
    ex = answer("?", olena, FakeToolbox(), ScriptedLLM([turn, ToolTurn(text="готово")]))
    assert [(cid, r.outcome) for cid, r in ex.results] == [("a", "ok"), ("b", "failed")]


def test_handler_crash_does_not_stop_conversation(olena):
    llm = ScriptedLLM([proposal("c1", "explode", "{}"), ToolTurn(text="Сталася помилка, спробуйте пізніше.")])
    ex = answer("?", olena, FakeToolbox(), llm)
    (_, r), = ex.results
    assert r.outcome == "failed" and r.error == "internal_error"
    assert "зовнішня бібліотека" not in r.for_model(), "внутрішні подробиці моделі не потрібні"
    assert ex.answer.startswith("Сталася")


def test_model_sees_all_four_tools(olena):
    llm = ScriptedLLM([ToolTurn(text="—")])
    answer("?", olena, FakeToolbox(), llm)
    names = [t["name"] for t in llm.requests[0]["tools"]]
    assert sorted(names) == ["book_appointment", "find_free_slots", "get_appointment", "search_services"]
    assert llm.requests[0]["tool_choice"] == "auto"
