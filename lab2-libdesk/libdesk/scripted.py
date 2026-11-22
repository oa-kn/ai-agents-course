"""Режим «підготовлені відповіді» (--llm scripted): детермінована заміна моделі без мережі.

Це НЕ мовна модель: прості правила за ключовими словами. Потрібна, щоб показати шлях обміну,
перевірки й MCP без ключа провайдера. Результати цього режиму у звіті позначаються як mock.
"""

from __future__ import annotations

import json
import re
import uuid
from types import SimpleNamespace

from .llm import LLMResult
from .retrieval import words

CATEGORY_WORDS = {"художн": "fiction", "наук": "scientific", "дефіцит": "high_demand", "попит": "high_demand",
                  "навчальн": "textbook", "підручник": "textbook"}


def _last_user(items: list) -> str:
    for item in reversed(items):
        if isinstance(item, dict) and item.get("role") == "user":
            return str(item.get("content", ""))
    return ""


def _first_sentence(text: str) -> str:
    body = text.partition("\n")[2].strip() or text
    m = re.match(r"(.+?[.!?])(\s|$)", body, flags=re.S)
    return (m.group(1) if m else body).strip()


def _stems(text: str) -> set[str]:
    return {w[:5] for w in words(text) if len(w) >= 5}


def _reply(text: str = "", calls: list[dict] | None = None) -> LLMResult:
    output = [{"type": "function_call", "call_id": f"call_{uuid.uuid4().hex[:8]}", "name": c["name"],
               "arguments": json.dumps(c["args"], ensure_ascii=False)} for c in (calls or [])]
    if text:
        output.append({"type": "message", "role": "assistant",
                       "content": [{"type": "output_text", "text": text}]})
    return LLMResult(True, SimpleNamespace(output_text=text, output=output), attempts=1)


class ScriptedLLM:
    label = "scripted (підготовлені відповіді, mock)"

    def create(self, input: list, tools: list | None = None, tool_choice: str | None = None, **_) -> LLMResult:
        if tools is None:
            return self._ask(input)
        if tool_choice == "none":
            return self._final(input)
        return self._propose(_last_user(input), {t["name"] for t in tools})

    # /ask: цитує перше речення першого фрагмента, якщо в ньому є слова питання
    def _ask(self, items: list) -> LLMResult:
        user = _last_user(items)
        question = user.rpartition("Питання:")[2]
        blocks = re.findall(r"^\[([^\]]+)\] \(джерело: [^)]*\)\n(.+?)(?=\n\n\[|\n</фрагменти>)", user, re.M | re.S)
        for chunk_id, text in blocks:
            if _stems(question) & _stems(text.partition("\n")[2]):
                quote = _first_sentence(text)
                return _reply(json.dumps({"status": "answered", "answer": quote,
                                          "citations": [{"chunk_id": chunk_id, "quote": quote}]}, ensure_ascii=False))
        return _reply(json.dumps({"status": "no_answer", "answer": "", "citations": []}))

    # перший запит помічника: вибір інструментів за ключовими словами
    def _propose(self, msg: str, available: set[str]) -> LLMResult:
        low = msg.lower()
        calls = []
        if "propose_loan" in available and re.search(r"оформ|видай|підготуй.*видач", low):
            reader = re.search(r"R-\d{4}", msg)
            title = re.search(r"«([^»]+)»", msg)
            category = next((c for w, c in CATEGORY_WORDS.items() if w in low), "fiction")
            calls.append({"name": "propose_loan", "args": {"reader_id": reader.group(0) if reader else "",
                                                           "title": title.group(1) if title else "",
                                                           "category": category}})
        elif re.search(r"видач|записи", low) and re.search(r"переглянь|покажи|які|список", low):
            reader = re.search(r"R-\d{4}", msg)
            calls.append({"name": "list_loans", "args": {"reader_id": reader.group(0) if reader else ""}})
        else:
            if re.search(r"змінил|редакц", low):
                calls.append({"name": "compare_editions", "args": {}})
            if re.search(r"open library|каталог", low):
                title = re.search(r"«([^»]+)»", msg)
                calls.append({"name": "search_catalog", "args": {"query": title.group(1) if title else msg[:100]}})
            if not calls or re.search(r"скільки|строк|правил|можна|чи ", low):
                calls.append({"name": "search_rules", "args": {"query": msg[:300]}})
        return _reply(calls=[c for c in calls if c["name"] in available])

    # другий запит: відповідь лише з результатів інструментів
    def _final(self, items: list) -> LLMResult:
        names = {i["call_id"]: i["name"] for i in items if isinstance(i, dict) and i.get("type") == "function_call"}
        parts, citations = [], []
        for item in items:
            if not (isinstance(item, dict) and item.get("type") == "function_call_output"):
                continue
            name, res = names.get(item["call_id"]), json.loads(item["output"])
            data = res.get("data") or {}
            if res["outcome"] == "failed":
                parts.append(f"{name}: джерело недоступне або дію відхилено ({res.get('error')}).")
            elif name == "search_rules":
                frags = data.get("fragments", [])
                if frags:
                    quote = _first_sentence(frags[0]["text"])
                    parts.append(quote)
                    citations.append({"chunk_id": frags[0]["chunk_id"], "quote": quote})
                else:
                    parts.append("У довідці немає відповіді на це питання.")
            elif name == "propose_loan":
                r = data.get("record", {})
                parts.append(f"Підготовлено видачу «{r.get('title')}» читачу {r.get('reader_id')} "
                             f"({data.get('action_id')}). Підтвердьте її в інтерфейсі.")
            elif name == "list_loans":
                parts.append(f"Видач знайдено: {len(data.get('loans', []))}.")
            elif name == "compare_editions":
                ch = "; ".join(f"{c['field']}: {c.get('old', '—')} → {c.get('new', '—')}" for c in data.get("changes", []))
                same = ", ".join(u["field"] for u in data.get("unchanged", []))
                parts.append(f"Зміни {data.get('from_version')}→{data.get('to_version')}: {ch}. Без змін: {same}.")
            elif name == "search_catalog":
                found = "; ".join(f"{i['title']} ({i.get('year')}) — {i['source']}" for i in data.get("items", [])[:3])
                parts.append(f"Зовнішнє джерело Open Library: {found or 'нічого не знайдено'}.")
        return _reply(json.dumps({"answer": " ".join(parts), "citations": citations}, ensure_ascii=False))
