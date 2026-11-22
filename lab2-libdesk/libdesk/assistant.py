"""Помічник: ОДИН обмін з інструментами (не цикл агента).

1) модель отримує описи function tool і пропонує function_call з call_id;
2) host шукає назву лише в реєстрі, перевіряє й виконує;
3) host повертає моделі пропозицію і function_call_output з тим самим call_id;
4) модель формулює відповідь з tool_choice="none" — нових викликів уже не буде.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ValidationError

from .rag import Citation, extract_json, normalize
from .tools import ExchangeContext, Session, ToolHost, short_args

HISTORY_TURNS = 8

SYSTEM_ASSISTANT = (
    "Ти — помічник бібліотекаря абонементу «Абонемент». Відповідай українською, коротко.\n"
    "Інструменти: search_rules — чинні правила бібліотеки; list_loans — наявні видачі; propose_loan — "
    "ПІДГОТУВАТИ видачу (її підтверджує людина в інтерфейсі; ніколи не кажи, що видачу оформлено); "
    "compare_editions — що змінилося між редакціями правил видачі; search_catalog — зовнішній каталог "
    "Open Library.\n"
    "Якщо просять оформити або видати книгу і названо читача R-XXXX та назву книги, ОДРАЗУ виклич "
    "propose_loan у цій самій відповіді (категорію визнач зі слів: художня → fiction, наукова → scientific, "
    "навчальна/підручник → textbook, дефіцитна/мало примірників → high_demand). Не шукай перед цим правила "
    "й не переглядай видачі: строк, ліміт і заборгованість перевіряє сервіс.\n"
    "Якщо інструмент повернув outcome \"failed\", чесно скажи, що це джерело недоступне або дію відхилено, "
    "і назви причину. Якщо в правилах немає відповіді — скажи, що в довідці цього немає.\n"
    "Дані Open Library позначай як «зовнішнє джерело Open Library» з посиланням; це не цитати з довідки.\n"
    "Фінальну відповідь поверни ЛИШЕ JSON: "
    '{"answer": "...", "citations": [{"chunk_id": "...", "quote": "дослівний уривок з фрагмента search_rules"}]}'
)

DEGRADED_TEXT = ("Помічник тимчасово недоступний: модель не відповідає. Нічого не виконано. "
                 "Оформіть видачу вручну у формі «Нова видача» (POST /loans).")


class FinalAnswer(BaseModel):
    answer: str
    citations: list[Citation] = []


def as_item(item: Any) -> dict:
    """Елемент output моделі → словник для наступного запиту (повертаємо відповідь повністю)."""
    if isinstance(item, dict):
        return item
    return item.model_dump(exclude_none=True)


class Assistant:
    def __init__(self, llm, host: ToolHost, store):
        self.llm = llm
        self.host = host
        self.store = store

    def run(self, message: str, session: Session) -> dict:
        ctx = ExchangeContext()
        history = self.store.recent_messages(session.user, HISTORY_TURNS)
        tools = self.host.descriptions(session.role)
        conversation = [{"role": "system", "content": SYSTEM_ASSISTANT}, *history,
                        {"role": "user", "content": message}]
        self.store.add_message(session.user, "user", message)

        first = self.llm.create(input=conversation, tools=tools, tool_choice="auto")
        ctx.trace.append({"layer": "llm", "request": 1, "ok": first.ok, "error": first.error,
                          "attempts": first.attempts})
        if not first.ok:
            self.store.add_message(session.user, "assistant", DEGRADED_TEXT)
            return {"status": "degraded", "answer": DEGRADED_TEXT, "reason": "model_unavailable",
                    "proposals": [], "results": [], "pending": [], "executed": [], "citations": [],
                    "trace": ctx.trace}

        output = list(first.response.output or [])
        calls = [i for i in output if getattr(i, "type", None) == "function_call"
                 or (isinstance(i, dict) and i.get("type") == "function_call")]
        proposals, results = [], []
        second_input = list(conversation)

        if calls:
            second_input += [as_item(i) for i in output]          # пропозиції (і reasoning) у вихідному порядку
            for call in calls:
                c = as_item(call)
                proposals.append({"name": c["name"], "arguments": c["arguments"], "call_id": c["call_id"]})
                result = self.host.execute(c["name"], c["arguments"], session, ctx)
                public = result.to_dict()
                if isinstance(public.get("data"), dict):
                    public["data"] = {k: v for k, v in public["data"].items() if k != "fingerprint"}
                results.append({"call_id": c["call_id"], "name": c["name"], **public})
                second_input.append({"type": "function_call_output", "call_id": c["call_id"],
                                     "output": result.for_model()})
            final = self.llm.create(input=second_input, tools=tools, tool_choice="none")
            ctx.trace.append({"layer": "llm", "request": 2, "ok": final.ok, "error": final.error,
                              "attempts": final.attempts, "tool_choice": "none"})
            raw = final.response.output_text if final.ok else None
        else:
            raw = first.response.output_text

        answer, citations, note = self._final(raw, ctx)
        self.store.add_message(session.user, "assistant", answer)
        pending = [{k: a[k] for k in ("action_id", "fingerprint", "expires_at", "state", "record")}
                   for a in ctx.pending]
        return {"status": "ok", "answer": answer, "citations": citations, "citation_check": note,
                "proposals": proposals, "results": results, "pending": pending, "executed": [],
                "trace": ctx.trace}

    def _final(self, raw: str | None, ctx: ExchangeContext) -> tuple[str, list[dict], str]:
        """Цитати з відповіді помічника приймаються лише якщо дослівно є у фрагментах search_rules."""
        if raw is None:
            return ("Модель не сформулювала відповідь, але інструменти виконано; результати нижче. "
                    "Очікувані дії ще треба підтвердити.", [], "model_unavailable_second_request")
        try:
            parsed = FinalAnswer.model_validate_json(extract_json(raw))
        except (ValueError, ValidationError):
            return raw.strip(), [], "no_json"
        verified, rejected = [], 0
        for c in parsed.citations:
            text = ctx.fragments.get(c.chunk_id)
            if text and normalize(c.quote) and normalize(c.quote) in normalize(text):
                verified.append({"doc_id": c.chunk_id.split("#")[0], "chunk_id": c.chunk_id, "quote": c.quote})
            else:
                rejected += 1
        note = "verified" if not rejected else f"rejected_{rejected}"
        return parsed.answer, verified, note


def describe_proposals(proposals: list[dict]) -> str:
    return json.dumps([{**p, "arguments": short_args(p["arguments"])} for p in proposals], ensure_ascii=False)
