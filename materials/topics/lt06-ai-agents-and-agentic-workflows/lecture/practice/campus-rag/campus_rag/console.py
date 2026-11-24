"""Вивід лекційної практики в терміналі: таблиці з вирівняними стовпцями й заголовки кроків."""

from __future__ import annotations


def show(rows: list[dict], digits: int = 3) -> None:
    """Друкує список словників як таблицю з вирівняними стовпцями."""
    if not rows:
        print("(порожньо)")
        return
    columns = list(rows[0])

    def fmt(value) -> str:
        if isinstance(value, float):
            return f"{value:.{digits}f}"
        return str(value).replace("\n", " ")

    cells = [[fmt(r.get(c, "")) for c in columns] for r in rows]
    widths = [min(max(len(c), *(len(row[i]) for row in cells)), 70) for i, c in enumerate(columns)]
    print("  ".join(c.ljust(w) for c, w in zip(columns, widths)))
    print("  ".join("-" * w for w in widths))
    for row in cells:
        print("  ".join(v[:w].ljust(w) for v, w in zip(row, widths)))


def heading(text: str) -> None:
    print(f"\n=== {text} ===")
