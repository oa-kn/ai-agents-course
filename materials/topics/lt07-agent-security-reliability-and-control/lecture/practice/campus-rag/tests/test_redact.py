"""Тема 7, розділ 6: маскування журналу — студенти, адреси, телефони, ключі; межа шаблонів."""

import json

from campus_rag.redact import REDACTIONS, Journal, leaks, redact, redact_value


def test_masks_known_formats():
    text = ("S-1077 пише на kerivnyk.demo@oa.edu.ua і thesis-helper@example.com, тел. +380501234567, "
            "ключ sk-proj-abcdefghijklmnop1234")
    masked = redact(text)
    assert "S-1077" not in masked and "S-****" in masked
    assert "***@oa.edu.ua" in masked and "***@example.com" in masked
    assert "kerivnyk" not in masked and "sk-proj" not in masked and "sk-***" in masked
    assert "+380501234567" not in masked
    assert [name for name, _p, _m in REDACTIONS] == ["api_key", "email", "phone", "student_id"]


def test_masking_is_recursive_and_idempotent():
    trace = [{"деталі": "list_my_requests для S-2040", "вкладене": {"to": ["a.b@oa.edu.ua"]}}]
    once = redact_value(trace)
    assert redact_value(once) == once
    assert leaks(once) == {}
    assert leaks(trace) == {"email": 1, "student_id": 1}


def test_free_text_names_are_not_found():
    """Межа: ім'я людини у вільному тексті шаблон не знайде."""
    assert redact("Науковий керівник — Іваненко Петро") == "Науковий керівник — Іваненко Петро"


def test_journal_writes_only_masked_lines(tmp_path):
    journal = Journal(tmp_path / "journal.jsonl")
    journal.write({"user": "S-1077", "trace": [{"деталі": "send_message(to=thesis-helper@example.com)"}]})
    raw = (tmp_path / "journal.jsonl").read_text(encoding="utf-8")
    assert "S-1077" not in raw and "thesis-helper" not in raw
    record = journal.tail()[0]
    assert record["user"] == "S-****" and "ts" in record
    assert json.loads(raw.splitlines()[0])["trace"][0]["деталі"] == "send_message(to=***@example.com)"
