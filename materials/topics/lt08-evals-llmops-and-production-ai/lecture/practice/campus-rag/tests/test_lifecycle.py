"""Розділ 3.12: життєвий цикл індексу. Документ змінили або видалили — застарілі фрагменти
не повертаються ні у векторному, ні в ключовому, ні в гібридному пошуку."""

import dataclasses
import re

import pytest

from campus_rag.config import DOCS_DIR
from campus_rag.corpus import load_chunks, parse_document, split_by_headings
from campus_rag.embeddings import HashEmbedder
from campus_rag.index import CampusIndex, check_index_model, content_hash, point_id

from conftest import TODAY

RECORDS_QUERY = "Куди заносять тему й оцінку роботи?"


@pytest.fixture
def fresh_index():
    """Власний індекс для кожного тесту: тести змінюють документи й не мають впливати на інші."""
    idx = CampusIndex(load_chunks("headings"), HashEmbedder(), path=None)
    yield idx
    idx.close()


@pytest.fixture
def reg_v2():
    return parse_document(DOCS_DIR / "thesis-regulation-v2.md")       # копія в пам'яті, файл не змінюємо


def without_section(doc, anchor: str):
    """Копія документа без розділу з адресою {#anchor}."""
    body = re.sub(rf"^## [^\n]*\{{#{anchor}\}}\s*\n.*?(?=^## |\Z)", "", doc.body,
                  flags=re.M | re.S)
    return dataclasses.replace(doc, body=body)


def all_searches(index):
    return (index.vector_search, index.bm25_search_filtered, index.hybrid_search)


def test_point_id_is_stable_and_valid_uuid():
    assert point_id("thesis-regulation-v2#submission") == point_id("thesis-regulation-v2#submission")
    assert point_id("thesis-regulation-v2#submission") != point_id("thesis-regulation-v1#submission")
    assert len(point_id("thesis-regulation-v2#submission")) == 36


def test_reload_same_document_creates_no_duplicates(fresh_index, reg_v2):
    before = fresh_index.count()
    report = fresh_index.sync_document("thesis-regulation-v2", split_by_headings(reg_v2))
    assert fresh_index.count() == before
    assert report.changed == [] and report.removed == []          # нічого не перераховано


def test_removed_section_never_returns(fresh_index, reg_v2):
    edited = without_section(reg_v2, "records")
    assert "#records" not in edited.body
    report = fresh_index.sync_document("thesis-regulation-v2", split_by_headings(edited))
    assert report.removed == ["thesis-regulation-v2#records"]
    for search in all_searches(fresh_index):
        ids = [cid for cid, _ in search(RECORDS_QUERY, "student", TODAY, k=20)]
        assert "thesis-regulation-v2#records" not in ids, search.__name__


def test_updated_section_returns_new_text(fresh_index, reg_v2):
    body = reg_v2.body.replace("## Остаточне подання на кафедру {#submission}\n",
                               "## Остаточне подання на кафедру {#submission}\n\nПримірник можна подати й через електронний кабінет.\n")
    report = fresh_index.sync_document("thesis-regulation-v2",
                                       split_by_headings(dataclasses.replace(reg_v2, body=body)))
    assert report.changed == ["thesis-regulation-v2#submission"]
    assert "електронний кабінет" in fresh_index.chunk_by_id["thesis-regulation-v2#submission"].text
    hits = fresh_index.client.retrieve(fresh_index.collection, [point_id("thesis-regulation-v2#submission")])
    assert "електронний кабінет" in hits[0].payload["text"]


def test_metadata_change_updates_payload(fresh_index, reg_v2):
    """Текст той самий, доступ змінився: без метаданих у відбитку студент і далі бачив би документ."""
    staff_only = dataclasses.replace(reg_v2, access="staff")
    chunks = split_by_headings(staff_only)
    assert content_hash(chunks[0]) != content_hash(split_by_headings(reg_v2)[0])
    report = fresh_index.sync_document("thesis-regulation-v2", chunks)
    assert len(report.changed) == len(chunks)
    for search in all_searches(fresh_index):
        ids = [cid for cid, _ in search("подання роботи на кафедру", "student", TODAY, k=20)]
        assert not any(cid.startswith("thesis-regulation-v2#") for cid in ids), search.__name__


def test_delete_document_removes_everything(fresh_index):
    before = fresh_index.count()
    n = sum(c.doc_id == "thesis-regulation-v2" for c in fresh_index.chunks)
    fresh_index.delete_document("thesis-regulation-v2")
    assert fresh_index.count() == before - n
    assert not any(c.doc_id == "thesis-regulation-v2" for c in fresh_index.chunks)
    assert fresh_index.P.shape[0] == len(fresh_index.chunks)


def test_qdrant_only_update_leaks_through_bm25(fresh_index):
    """Запланований збій: прибрали фрагмент лише з Qdrant — BM25 і гібрид його далі знаходять."""
    fresh_index.client.delete(fresh_index.collection,
                              points_selector=[point_id("thesis-regulation-v2#records")])
    vec = [cid for cid, _ in fresh_index.vector_search(RECORDS_QUERY, "student", TODAY, k=20)]
    bm = [cid for cid, _ in fresh_index.bm25_search_filtered(RECORDS_QUERY, "student", TODAY, k=20)]
    assert "thesis-regulation-v2#records" not in vec
    assert "thesis-regulation-v2#records" in bm


def test_reopen_with_other_model_requires_reindex(tmp_path, chunks):
    idx = CampusIndex(chunks, HashEmbedder(), path=tmp_path / "qdrant")
    idx.close()

    class OtherModel(HashEmbedder):
        name = "other-model-same-dim"

    with pytest.raises(RuntimeError, match="переіндексація"):
        check_index_model(tmp_path / "qdrant" / "campus_meta.json", OtherModel())
    with pytest.raises(RuntimeError, match="переіндексація"):
        CampusIndex(chunks, OtherModel(), path=tmp_path / "qdrant", rebuild=False)
    reopened = CampusIndex(chunks, HashEmbedder(), path=tmp_path / "qdrant", rebuild=False)
    assert reopened.count() == len(chunks)
    assert reopened.vector_search("подання роботи", "student", TODAY, k=3)
    reopened.close()


def test_parent_child_returns_sections_without_duplicates():
    from campus_rag.search import parent_child_search

    children = load_chunks("paragraphs")
    sections = {c.chunk_id for c in load_chunks("headings")}
    assert all(c.parent_id in sections for c in children)
    idx = CampusIndex(children, HashEmbedder(), path=None)
    parents = [pid for pid, _ in parent_child_search(idx, "Коли подати остаточний примірник роботи на кафедру?",
                                                     "student", TODAY, top=3)]
    idx.close()
    assert len(parents) == len(set(parents))
    assert all(p in sections for p in parents)
    assert not any(p.startswith("staff-") for p in parents)


def test_fixed_enriched_differs_only_by_enrichment():
    plain = load_chunks("fixed")
    enriched = load_chunks("fixed-enriched")
    assert [c.chunk_id for c in plain] == [c.chunk_id for c in enriched]     # ті самі межі
    for a, b in zip(plain, enriched):
        assert b.text.endswith(a.text) and b.text.startswith(a.title)
