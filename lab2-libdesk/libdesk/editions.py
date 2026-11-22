"""Порівняння двох редакцій правил видачі. Читає файли готовий Filesystem MCP; алгоритм — тут, у host."""

from __future__ import annotations

from pathlib import Path
from typing import Union

from pydantic import BaseModel, ConfigDict, ValidationError

from . import config
from .results import ToolResult

# Яку пару читати, знає host (конфігурація), а не модель: інструмент не приймає шляхів.
EDITION_PAIR = ("loan-policy-2025.json", "loan-policy-2026.json")
MAX_BYTES = 64 * 1024

Value = Union[bool, int, float, str]


class Edition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    version: str
    valid_from: str
    values: dict[str, Value]


def safe_path(folder: Path, name: str) -> Path:
    """Нормалізований шлях усередині виділеної папки (без .., без виходу за межі)."""
    root = folder.resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("path_outside_folder")
    return path


def diff(old: Edition, new: Edition, old_file: str, new_file: str) -> dict:
    changes, unchanged = [], []
    for key in sorted(set(old.values) | set(new.values)):
        a, b = old.values.get(key), new.values.get(key)
        src = {"old": f"{old_file}#values.{key}", "new": f"{new_file}#values.{key}"}
        if key not in new.values:
            changes.append({"field": key, "kind": "removed", "old": a, "source": src["old"]})
        elif key not in old.values:
            changes.append({"field": key, "kind": "added", "new": b, "source": src["new"]})
        elif a != b:
            changes.append({"field": key, "kind": "changed", "old": a, "new": b, "sources": [src["old"], src["new"]]})
        else:
            unchanged.append({"field": key, "value": a, "sources": [src["old"], src["new"]]})
    return {"document_id": old.document_id, "from_version": old.version, "to_version": new.version,
            "changes": changes, "unchanged": unchanged}


def compare_editions(fs, folder: Path = config.EDITIONS_DIR, pair: tuple[str, str] = EDITION_PAIR,
                     trace: list | None = None) -> ToolResult:
    """fs — клієнт Filesystem MCP із методом call(tool, args, trace) -> ToolResult."""
    loaded: list[Edition] = []
    for name in pair:
        try:
            path = safe_path(folder, name)
        except ValueError:
            return ToolResult.failed("path_outside_folder", name)
        read = fs.call("read_text_file", {"path": str(path)}, trace)
        if read.outcome != "ok":   # помилка читання — відмова, а не «змін немає»
            code = read.error if read.error in ("fs_unavailable", "fs_timeout", "tool_not_allowed") else "fs_read_failed"
            return ToolResult.failed(code, f"Не вдалося прочитати {name}: {read.message or read.error}")
        if isinstance(read.data, str) and len(read.data.encode()) > MAX_BYTES:
            return ToolResult.failed("fs_too_large", name)
        try:
            loaded.append(Edition.model_validate(read.data))
        except ValidationError:
            return ToolResult.failed("fs_bad_format", f"{name}: не відповідає схемі редакції")
    old, new = loaded
    if old.document_id != new.document_id or old.version == new.version:
        return ToolResult.failed("editions_mismatch", "Це не дві різні редакції одного документа")
    return ToolResult.ok(diff(old, new, *pair))
