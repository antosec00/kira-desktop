"""Project file selection and cache invalidation for the semantic index."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from kira.domain.contracts import KiraError
from kira.service import code_index
from kira.service.redaction import Redactor
from kira.tools.filesystem import MOUNT_POINT_TAG, FileTools


@pytest.fixture
def local_index(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    service = SimpleNamespace(paths=SimpleNamespace(data=data), store=None, redactor=Redactor(values=()))
    return code_index.CodeIndex(service), {"id": "sample", "root": str(root)}


async def test_index_removes_entries_below_a_reparse_directory(local_index, monkeypatch):
    index, project = local_index
    directory = Path(project["root"]) / "notes"
    directory.mkdir()
    (directory / "sample.py").write_text("def example():\n    return 1\n", encoding="utf-8")
    assert (await index.status(project))["files"] == 1

    original_stat = os.stat

    def tagged_stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if path == "notes" and kwargs.get("dir_fd") is not None and not kwargs.get("follow_symlinks", True):
            return SimpleNamespace(st_mode=info.st_mode, st_reparse_tag=MOUNT_POINT_TAG)
        return info

    monkeypatch.setattr(os, "stat", tagged_stat)
    status = await index.status(project)
    assert status["files"] == status["symbols"] == 0
    assert status["removed_files"] == 1
    assert (await index.search(project, query="example"))["results"] == []


async def test_index_drops_a_cached_file_when_its_read_is_denied(local_index, monkeypatch):
    index, project = local_index
    source = Path(project["root"]) / "sample.py"
    source.write_text("def example():\n    return 1\n", encoding="utf-8")
    assert (await index.status(project))["files"] == 1
    source.write_text("def example():\n    return 123\n", encoding="utf-8")

    def denied(self, path):
        assert path == "sample.py"
        raise KiraError("PATH_DENIED", "Read unavailable")

    monkeypatch.setattr(FileTools, "read_bytes", denied)
    assert (await index.status(project))["removed_files"] == 1
    assert (await index.search(project, query="example"))["results"] == []


async def test_index_refreshes_cached_rows_created_before_file_identity_checks(local_index):
    index, project = local_index
    source = Path(project["root"]) / "sample.py"
    source.write_text("def example():\n    return 1\n", encoding="utf-8")
    assert (await index.status(project))["files"] == 1
    with closing(sqlite3.connect(index._db_path(project["id"]))) as conn, conn:
        conn.execute("ALTER TABLE indexed_files DROP COLUMN file_identity")
        conn.execute("UPDATE code_symbols SET excerpt='old cached text'")

    results = (await index.search(project, query="example"))["results"]
    assert len(results) == 1
    assert "return 1" in results[0]["excerpt"]
    assert (await index.status(project))["updated_files"] == 0


async def test_index_clears_its_cache_when_the_project_root_is_unavailable(local_index):
    index, project = local_index
    root = Path(project["root"])
    (root / "sample.py").write_text("def example():\n    return 1\n", encoding="utf-8")
    assert (await index.status(project))["files"] == 1
    root.rename(root.with_name("moved-project"))
    with pytest.raises(KiraError) as caught:
        await index.search(project, query="example")
    assert caught.value.code == "UNSAFE_PATH"
    conn, has_fts = index._open_db(index._db_path(project["id"]))
    with closing(conn):
        assert conn.execute("SELECT COUNT(*) FROM code_symbols").fetchone()[0] == 0
        if has_fts:
            assert conn.execute("SELECT COUNT(*) FROM code_symbols_fts").fetchone()[0] == 0


@pytest.mark.parametrize(("file_limit", "entry_limit"), [(2, 10), (10, 2)])
async def test_index_enforces_scan_budgets_within_one_directory(local_index, monkeypatch, file_limit, entry_limit):
    index, project = local_index
    for number in range(4):
        (Path(project["root"]) / f"part{number}.py").write_text("sample = 1\n", encoding="utf-8")
    monkeypatch.setattr(code_index, "MAX_INDEX_FILES", file_limit)
    monkeypatch.setattr(code_index, "MAX_INDEX_ENTRIES", entry_limit)
    assert (await index.status(project))["files"] == 2
