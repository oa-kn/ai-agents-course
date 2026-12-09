"""Пошук .env: спершу тека застосунку, потім батьківські теки до кореня репозиторію.

Тести створюють тимчасові файли з вигаданими значеннями; справжній .env не читається.
"""

import pytest

from campus_rag.config import find_env_file, load_env


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "AGENTS.md").write_text("корінь", encoding="utf-8")
    app = tmp_path / "topic" / "app"
    app.mkdir(parents=True)
    return tmp_path, app


def test_local_env_wins_over_root(repo):
    root, app = repo
    (root / ".env").write_text("DEMO_ENV_SOURCE=root\n", encoding="utf-8")
    (app / ".env").write_text("DEMO_ENV_SOURCE=local\n", encoding="utf-8")
    assert find_env_file(app) == (app / ".env").resolve()


def test_root_env_found_when_no_local(repo):
    root, app = repo
    (root / ".env").write_text("DEMO_ENV_SOURCE=root\n", encoding="utf-8")
    assert find_env_file(app) == (root / ".env").resolve()


def test_nothing_found_is_ok(repo):
    _, app = repo
    assert find_env_file(app) is None
    assert load_env(app) is None


def test_search_stops_at_repo_root(tmp_path):
    (tmp_path / ".env").write_text("DEMO_ENV_SOURCE=outside\n", encoding="utf-8")
    repo_root = tmp_path / "repo"
    (repo_root / ".git").mkdir(parents=True)
    app = repo_root / "app"
    app.mkdir()
    assert find_env_file(app) is None


def test_existing_variables_are_not_overridden(repo, monkeypatch):
    pytest.importorskip("dotenv")
    root, app = repo
    (root / ".env").write_text("DEMO_ENV_SET=from_file\nDEMO_ENV_NEW=from_file\n", encoding="utf-8")
    monkeypatch.setenv("DEMO_ENV_SET", "from_shell")
    monkeypatch.delenv("DEMO_ENV_NEW", raising=False)
    assert load_env(app) == (root / ".env").resolve()
    import os

    assert os.environ["DEMO_ENV_SET"] == "from_shell"
    assert os.environ["DEMO_ENV_NEW"] == "from_file"
