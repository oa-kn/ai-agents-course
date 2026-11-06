"""Діагностика має знаходити модель у налаштованому кеші Sentence Transformers."""

from campus_rag import check


def test_model_cache_respects_sentence_transformers_home(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "DATA_DIR", tmp_path / "data")
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    cache = tmp_path / "sentence-transformers"
    monkeypatch.setenv("SENTENCE_TRANSFORMERS_HOME", str(cache))
    model = cache / "models--intfloat--multilingual-e5-small"
    (model / "snapshots" / "test-revision").mkdir(parents=True)
    assert check._cached("intfloat/multilingual-e5-small") == model
