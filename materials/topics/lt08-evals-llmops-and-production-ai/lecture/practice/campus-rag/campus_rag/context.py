"""Розділ 1: контекст одного виклику — три версії і підрахунок token."""

from __future__ import annotations

from .corpus import Document, load_documents

SYSTEM = (
    "Ти довідка навчального сервісу «Кампус». "
    "Відповідай українською, коротко. Якщо в наданих документах немає відповіді, так і скажи."
)


def build_messages(question: str, documents: list[str] | None = None) -> list[dict]:
    """Складає контекст одного виклику: інструкція, дані (якщо є) і запит."""
    data = "\n\n---\n\n".join(documents) if documents else "(документів не надано)"
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Документи:\n{data}\n\nПитання: {question}"},
    ]


def count_tokens(messages: list[dict]) -> int:
    """Оцінка кількості token словником o200k_base (сучасні моделі OpenAI).

    Для інших моделей число буде іншим; точну кількість повертає поле usage відповіді API.
    """
    import tiktoken

    enc = tiktoken.get_encoding("o200k_base")
    return sum(len(enc.encode(m["content"])) for m in messages)


def as_text(doc: Document) -> str:
    return f"# {doc.title}\n{doc.plain_text()}"


def context_versions(question: str) -> dict[str, list[dict]]:
    """v0 — без даних, v1 — увесь корпус, v2 — вручну вибране чинне правило."""
    docs = load_documents()
    by_id = {d.doc_id: d for d in docs}
    return {
        "v0_no_context": build_messages(question),
        "v1_stuff_all": build_messages(question, [as_text(d) for d in docs]),
        "v2_selected": build_messages(question, [as_text(by_id["thesis-regulation-v2"])]),
    }


NEEDLE = "Здобувач здає на кафедру паперовий та електронний примірники роботи не пізніше ніж за 8 календарних днів до засідання екзаменаційної комісії."


def haystack(position: str, filler_docs: list[Document] | None = None) -> list[str]:
    """«Голка в копиці»: рядок із чинним строком на початку, у середині або в кінці.

    Копиця — інші документи корпусу без положень про кваліфікаційну роботу, хронології захисту й дайджесту чату,
    щоб голка була єдиним джерелом строку.
    """
    skip = ("thesis-regulation-v1", "thesis-regulation-v2", "student-chat-digest", "defense-procedure")
    docs = filler_docs or [d for d in load_documents() if d.doc_id not in skip]
    texts = [as_text(d) for d in docs] * 3            # повторюємо, щоб контекст став довшим
    where = {"start": 0, "middle": len(texts) // 2, "end": len(texts)}[position]
    return texts[:where] + [NEEDLE] + texts[where:]
