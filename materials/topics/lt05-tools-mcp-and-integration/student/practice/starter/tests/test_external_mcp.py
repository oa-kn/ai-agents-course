from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from lapka_tools import external_mcp as m


def result(value):
    return SimpleNamespace(structured_content={"content": json.dumps(value)}, content=[], is_error=False)


def doc(values, version="old"):
    return {"document_id": "example", "version": version, "values": values}


def test_changes_and_sources():
    actual = m.compare_documents(doc({"days": 5, "same": 60}), doc({"days": 3, "same": 60}, "new"))
    assert actual["changes"] == [{"field": "days", "before": 5, "after": 3, "kind": "changed", "sources": [{"file": "previous.json", "pointer": "/values/days"}, {"file": "current.json", "pointer": "/values/days"}]}]


def test_added_removed_and_pointer():
    actual = m.compare_documents(doc({"gone": 1}), doc({"a/b~": 2}, "new"))
    assert {row["kind"] for row in actual["changes"]} == {"added", "removed"}
    assert actual["changes"][0]["sources"][0]["pointer"] == "/values/a~1b~0"


def test_unchanged():
    assert m.compare_documents(doc({"days": 3}), doc({"days": 3}, "new"))["changes"] == []


@pytest.mark.parametrize("change", [{"document_id": "other"}, {"version": "old"}])
def test_wrong_pair(change):
    current = doc({"days": 3}, "new") | change
    with pytest.raises(m.FilesystemFailure, match="incompatible_versions"):
        m.compare_documents(doc({"days": 5}), current)


@pytest.mark.parametrize("payload", [{}, [], doc({"nested": {"x": 1}}), doc({"nan": float("nan")})])
def test_invalid_document(payload):
    with pytest.raises(m.FilesystemFailure, match="invalid_document"):
        m.parse_document(result(payload))


def test_text_document():
    value = doc({"days": 4})
    block = SimpleNamespace(type="text", text=json.dumps(value))
    assert m.parse_document(SimpleNamespace(structured_content=None, content=[block])) == value


@pytest.mark.parametrize("filename", ["../secret.json", "current.json/..", "unknown.json"])
def test_path_blocked(tmp_path, filename):
    with pytest.raises(m.FilesystemFailure, match="file_not_allowed"):
        m.checked_path(tmp_path, filename)


def test_oversized_file(tmp_path):
    (tmp_path / "current.json").write_text("x" * 32769)
    with pytest.raises(m.FilesystemFailure, match="file_too_large"):
        m.checked_path(tmp_path, "current.json")


def test_write_blocked_before_call():
    import asyncio
    class Client:
        async def call_tool(self, *args):
            pytest.fail("write reached server")
    with pytest.raises(m.FilesystemFailure, match="tool_not_allowed"):
        asyncio.run(m.safe_call(Client(), "write_file", {"path": "current.json", "content": "wrong"}))


def test_tool_error():
    import asyncio
    class Client:
        async def call_tool(self, *args):
            return SimpleNamespace(is_error=True)
    with pytest.raises(m.FilesystemFailure, match="tool_error"):
        asyncio.run(m.safe_call(Client(), "read_text_file", {"path": "current.json"}))


def test_installed_documents():
    previous, current = [json.loads((m.DOCUMENTS / name).read_text(encoding="utf-8")) for name in m.FILES]
    assert m.parse_document(result(previous)) == previous
    assert m.parse_document(result(current)) == current
    assert m.compare_documents(previous, current)["changes"]


def test_catalog_match():
    assert m.compare_catalog({"a": 10}, {"a": 10}) == {"matches": True, "mismatches": []}


def test_catalog_mismatch_and_missing():
    actual = m.compare_catalog({"a": 10, "missing": 5}, {"a": 11, "extra": 7})
    assert actual["matches"] is False
    assert {row["service_id"] for row in actual["mismatches"]} == {"a", "missing", "extra"}
