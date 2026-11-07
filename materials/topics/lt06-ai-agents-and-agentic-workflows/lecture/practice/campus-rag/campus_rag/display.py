"""Невеликі помічники для зошитів: таблиці в Markdown без додаткових бібліотек."""

from __future__ import annotations


def table(rows: list[dict], columns: list[str] | None = None, digits: int = 3):
    """Показує список словників як таблицю Markdown у Jupyter (або повертає текст поза ним)."""
    columns = columns or list(rows[0]) if rows else []

    def fmt(value):
        if isinstance(value, float):
            return f"{value:.{digits}f}"
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(fmt(r.get(c, "")) for c in columns) + " |" for r in rows]
    text = "\n".join(lines)
    try:
        from IPython.display import Markdown, display
    except ImportError:
        return text
    display(Markdown(text))
