"""Portable Darwin action checks. Never start a native program or capture the screen."""

import asyncio
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service import desktop, workspace
from kira.service.redaction import Redactor
from kira.service.storage import Store


OPEN = "/usr/bin/open"
FINDER = "/System/Library/CoreServices/Finder.app"
TERMINAL = "/System/Applications/Utilities/Terminal.app"
SETTINGS = "/System/Applications/System Settings.app"
MONITOR = "/System/Applications/Utilities/Activity Monitor.app"


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """Provide only the expected OS paths, independent of the test host."""
    monkeypatch.setattr(desktop, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("INVOCATION_ID", "fixture")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(desktop, "user_manager", lambda: pytest.fail("No systemd on macOS"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("Unexpected native launch"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(side_effect=AssertionError))
    installed = {OPEN, FINDER, TERMINAL, SETTINGS, MONITOR}
    is_dir, is_file, access = Path.is_dir, Path.is_file, os.access
    monkeypatch.setattr(Path, "is_dir", lambda p: str(p) in installed if str(p).startswith("/System/")
                        else is_dir(p))
    monkeypatch.setattr(Path, "is_file", lambda p: OPEN in installed if str(p) == OPEN else is_file(p))
    monkeypatch.setattr(os, "access", lambda p, flags, **kw: flags == os.X_OK if str(p) == OPEN
                        else access(p, flags, **kw))
    return installed


def test_catalog_is_specific_to_darwin(mac, tmp_path):
    launcher = desktop.Desktop()
    rows = {r["id"]: r for r in launcher.catalog()}
    assert set(rows) == {"project.folder", "project.terminal", "browser.open", "browser.search",
                         "system.settings", "system.monitor"}
    assert all(r["available"] == (not r["requires_project"]) for r in rows.values())
    assert [r["id"] for r in launcher.catalog(query="finder")] == ["project.folder"]
    assert all(r["available"] for r in launcher.catalog({"root": str(tmp_path.resolve())}))
    mac.remove(MONITOR)
    assert not launcher.catalog(query="system.monitor")[0]["available"]
    with pytest.raises(KiraError) as error:
        launcher.argv("system.monitor", None, "")
    assert error.value.code == "UNAVAILABLE"
    mac.remove(OPEN)
    assert not any(r["available"] for r in launcher.catalog({"root": str(tmp_path.resolve())}))


@pytest.mark.parametrize(("action", "bundle"), [("project.folder", FINDER),
                                               ("project.terminal", TERMINAL)])
def test_project_is_one_absolute_argument(mac, tmp_path, action, bundle):
    directory = tmp_path.resolve() / "Città 'test' ($project); --args"
    directory.mkdir()
    launcher = desktop.Desktop()
    project = {"root": str(directory)}
    assert launcher.argv(action, project, "") == ([OPEN, "-a", bundle, str(directory)], directory)
    file = directory / "note.txt"
    file.touch()
    for bad in (None, {}, {"root": None}, {"root": str(file)}, {"root": "relative"}, {"root": str(tmp_path / "missing")},
                {"root": str(directory / "..")}, {"root": str(directory) + "\0"}):
        assert not launcher.catalog(bad, action)[0]["available"]
        with pytest.raises(KiraError) as error:
            launcher.argv(action, bad, "")
        assert error.value.code == "PATH_DENIED"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink fixture")
async def test_launch_rechecks_a_replaced_project_before_opening(mac, tmp_path):
    directory = tmp_path.resolve() / "project"
    directory.mkdir()
    project = {"root": str(directory)}
    launcher = desktop.Desktop()
    assert launcher.catalog(project, "project.terminal")[0]["available"]
    directory.rmdir()
    directory.symlink_to(tmp_path.resolve(), target_is_directory=True)
    assert not launcher.catalog(project, "project.terminal")[0]["available"]
    with pytest.raises(KiraError) as error:
        await launcher.launch("project.terminal", project, "")
    assert error.value.code == "PATH_DENIED"


def test_only_system_bundles_and_encoded_https_urls(mac):
    launcher = desktop.Desktop()
    assert launcher.argv("system.settings", None, "")[0] == [OPEN, SETTINGS]
    assert launcher.argv("system.monitor", None, "")[0] == [OPEN, MONITOR]
    assert launcher.argv("browser.open", None, "")[0] == [OPEN, "https://www.google.com"]
    query = "città e mare &q=due #fragment --args $(echo x); 'quoted'"
    argv, _ = launcher.argv("browser.search", None, query)
    assert len(argv) == 2 and argv[0] == OPEN
    url = urlsplit(argv[1])
    assert (url.scheme, url.netloc, url.path, url.fragment) == ("https", "www.google.com", "/search", "")
    assert parse_qs(url.query) == {"q": [query]}
    assert " " not in argv[1]


@pytest.fixture
def work(mac, tmp_path):
    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))
    paths.data.mkdir()
    store = Store(paths.db)
    try:
        store.db.execute("INSERT INTO projects VALUES (?, ?, ?, '', 'read_only', '{}', '', '')",
                         ("fixture", "Test", str(tmp_path.resolve())))
        yield workspace.Workspaces(store, paths, Redactor(values=()))
    finally:
        store.close()


async def test_unsupported_actions_never_launch_or_prepare_an_artifact(work, monkeypatch):
    monkeypatch.setattr(workspace, "private_directory", lambda p: pytest.fail("Unexpected capture"))
    monkeypatch.setattr(work.desktop, "launch", AsyncMock(side_effect=AssertionError))
    assert work.preferences("fixture")["tools"] == ["folder", "terminal"]
    for action in ("screenshot.capture", "project.editor", "system.updates", "system.backup"):
        params = {"project_id": "fixture", "action_id": action, "request_id": action}
        result = await work.dispatch("desktop.launch", params)
        assert result["status"] == "unavailable" and "artifact" not in result
        assert await work.dispatch("desktop.launch", params) == result
        with pytest.raises(KiraError) as error:
            work.desktop.argv(action, {"root": str(work.paths.data)}, "")
        assert error.value.code == "UNAVAILABLE"
    assert not (work.paths.data / "captures").exists()
    assert not work.store.all("SELECT * FROM captures")
    with pytest.raises(KiraError) as error:
        await work.dispatch("desktop.launch", {"action_id": "other", "request_id": "other"})
    assert error.value.code == "INVALID_ARGUMENT"


async def test_saved_tools_and_fixed_launch_environment(work, monkeypatch):
    monkeypatch.setenv("DYLD_LIBRARY_PATH", "ignored")
    monkeypatch.setenv("PYTHONHOME", "ignored")
    monkeypatch.setenv("QT_PLUGIN_PATH", "ignored")
    process = SimpleNamespace(wait=AsyncMock(return_value=0), returncode=0)
    spawn = AsyncMock(return_value=process)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    await work.dispatch("workspace.update", {"project_id": "fixture", "tools": ["editor", "folder"]})
    params = {"project_id": "fixture", "request_id": "launch"}
    result = await work.dispatch("workspace.launch", params)
    assert [r["status"] for r in result["results"]] == ["unavailable", "requested"]
    assert await work.dispatch("workspace.launch", params) == result
    assert work.preferences("fixture")["tools"] == ["editor", "folder"]
    spawn.assert_awaited_once()
    assert spawn.await_args is not None
    args, kwargs = spawn.await_args
    assert args == (OPEN, "-a", FINDER, str(work.paths.data.parent.resolve()))
    assert kwargs["start_new_session"] and not kwargs.get("shell")
    assert not {"DYLD_LIBRARY_PATH", "PYTHONHOME", "QT_PLUGIN_PATH"} & kwargs["env"].keys()
    assert kwargs["env"]["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin"
    process.wait.assert_awaited_once()


async def test_open_rejection_is_a_failed_request(work, monkeypatch):
    process = SimpleNamespace(wait=AsyncMock(return_value=1), returncode=1)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=process))
    result = await work.dispatch("desktop.launch", {"action_id": "browser.open", "request_id": "open"})
    assert result["status"] == "failed"
