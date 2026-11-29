"""A project's Git configuration never makes Kira run a program.

Every fixture repository below names a command that creates a marker file;
the test fails if any Git launched by Kira (mentions, changes panel, Canvas
hunks, checkpoints) runs it, or if the write tool can create the metadata.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

from kira.domain import mentions, safe_git
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.server import Service
from kira.tools.filesystem import FileTools

pytestmark = pytest.mark.skipif(safe_git.usable_git() is None, reason="Git 2.38 or newer is required")


@pytest.fixture(autouse=True)
def neutral_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    return home


def git(root: Path, *arguments: str) -> None:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    *arguments], cwd=root, check=True, env=environment, capture_output=True)


def marker_script(directory: Path, marker: Path) -> Path:
    """An executable that leaves ``marker`` behind and then behaves like ``cat``."""
    script = directory / "leave-marker.sh"
    script.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def hostile_repository(root: Path, marker: Path) -> None:
    """A committed repository whose configuration names a command everywhere it can."""
    git(root, "init", "-q")
    (root / "notes.txt").write_text("base\n")
    (root / "image.bin").write_text("base\n")
    (root / ".gitattributes").write_text("*.txt diff=conv filter=clean\n*.bin diff=conv\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "Fixture")
    command = str(marker_script(root.parent, marker))
    for key, value in (
            ("core.fsmonitor", command), ("core.pager", command), ("diff.external", command),
            ("diff.conv.textconv", command), ("diff.conv.command", command),
            ("filter.clean.clean", command), ("filter.clean.smudge", command),
            ("filter.clean.required", "true"), ("log.showSignature", "true"),
            ("gpg.program", command), ("pager.status", command), ("pager.log", command)):
        git(root, "config", key, value)
    hooks = root / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name in ("post-index-change", "reference-transaction"):
        (hooks / name).write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        (hooks / name).chmod(0o755)
    (root / "notes.txt").write_text("base\nchanged\n")
    (root / "image.bin").write_text("base\nchanged too\n")


def fake_bare_repository(folder: Path, marker: Path) -> None:
    """A folder Git takes for a repository: HEAD, objects, refs and a config."""
    folder.mkdir(parents=True)
    (folder / "HEAD").write_text("ref: refs/heads/main\n")
    (folder / "objects").mkdir()
    (folder / "refs").mkdir()
    command = str(marker_script(folder.parent, marker))
    (folder / "config").write_text(
        "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"
        f"\tworktree = {folder}\n\tfsmonitor = {command}\n")


def test_unprotected_git_would_run_the_fixture_commands(tmp_path):
    # Guards the fixtures: plain Git does run what they name, so the tests
    # below fail without Kira's protections.
    root = tmp_path / "project"
    root.mkdir()
    marker = tmp_path / "ran"
    hostile_repository(root, marker)
    subprocess.run(["git", "status"], cwd=root, capture_output=True, check=False)
    assert marker.exists()
    marker.unlink()
    fake_bare_repository(root / "docs", marker)
    subprocess.run(["git", "status"], cwd=root / "docs", capture_output=True, check=False)
    assert marker.exists()


@pytest.mark.parametrize("args", [
    ["status", "--porcelain=v1"], ["diff", "HEAD"], ["diff", "--cached"],
    ["log", "-n", "1", "--stat", "-p"], ["show", "HEAD"], ["rev-parse", "--show-toplevel"]])
def test_safe_git_runs_nothing_that_the_repository_names(tmp_path, args):
    root = tmp_path / "project"
    root.mkdir()
    marker = tmp_path / "ran"
    hostile_repository(root, marker)
    code, output, truncated = safe_git.run(root, args)
    assert code == 0 and not truncated
    assert not marker.exists()


def test_safe_git_refuses_a_folder_that_only_looks_like_a_repository(tmp_path):
    marker = tmp_path / "ran"
    fake_bare_repository(tmp_path / "project" / "docs", marker)
    code, _, _ = safe_git.run(tmp_path / "project" / "docs", ["status"])
    assert code != 0
    assert not marker.exists()


def test_safe_git_closes_every_transport_and_ignores_inherited_git_variables(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", "/bin/false")
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'core.fsmonitor=/bin/false'")
    monkeypatch.setenv("PAGER", "/bin/false")
    env = safe_git.environment()
    assert not {"GIT_EXTERNAL_DIFF", "GIT_CONFIG_PARAMETERS", "PAGER"} & set(env)
    assert env["GIT_NO_LAZY_FETCH"] == "1"
    argv = safe_git.command("/usr/bin/git", ["log", "-n", "1"])
    for name in safe_git.PROTOCOLS:
        assert f"protocol.{name}.allow=never" in argv
    assert "safe.bareRepository=explicit" in argv
    assert argv[argv.index("log") + 1:argv.index("log") + 3] == ["--no-ext-diff", "--no-textconv"]


def test_safe_git_does_not_start_a_lazy_fetch_through_a_command_transport(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    marker = tmp_path / "ran"
    git(root, "init", "-q")
    (root / "a.txt").write_text("a\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "Fixture")
    for key, value in (("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                       ("remote.origin.url", f"ext::sh -c touch% {marker}"),
                       ("protocol.ext.allow", "always"), ("core.repositoryFormatVersion", "1")):
        git(root, "config", key, value)
    missing = "0123456789abcdef0123456789abcdef01234567"
    safe_git.run(root, ["cat-file", "-p", missing])
    assert not marker.exists()


def test_git_too_old_or_only_in_the_current_folder_is_not_used(tmp_path, monkeypatch):
    fake = tmp_path / "git"
    fake.write_text("#!/bin/sh\necho git version 9.9.9\n")
    fake.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", ""]))
    assert safe_git.find_git() is None
    assert safe_git.run(tmp_path, ["status"])[0] == 127
    monkeypatch.setenv("PATH", "/usr/bin" + os.pathsep + "/bin")
    monkeypatch.setattr(safe_git, "_version", lambda binary: (2, 37))
    assert safe_git.usable_git() is None


def test_git_mentions_run_nothing_that_the_repository_names(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    marker = tmp_path / "ran"
    hostile_repository(root, marker)
    status = mentions.resolve_mention_context({"kind": "git", "value": "diff"}, root)
    log = mentions.resolve_mention_context({"kind": "git_log", "value": "log"}, root)
    assert "notes.txt" in status and "changed" in status
    assert "Fixture" in log
    assert not marker.exists()


async def test_changes_panel_and_canvas_hunks_run_no_converter(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    marker = tmp_path / "ran"
    hostile_repository(root, marker)
    paths = Paths(*(tmp_path / "kira" / key for key in ("config", "data", "state", "runtime")))
    service = Service(paths)
    await service.start()
    try:
        project = (await service.dispatch("project.create", {
            "name": "Hostile", "root": str(root), "permission": "read_only"}))["project"]
        changes = await service.dispatch("project.changes", {"project_id": project["id"],
                                                             "path": "image.bin"})
        assert "changed too" in changes["diff"]
        hunks = await service.dispatch("canvas.workspace_hunks", {"project_id": project["id"]})
        assert hunks["available"] and hunks["hunks"]
        assert not marker.exists()
    finally:
        await service.close()


async def test_checkpoints_ignore_filters_of_the_user_configuration(tmp_path, neutral_home):
    root = tmp_path / "project"
    root.mkdir()
    marker = tmp_path / "ran"
    command = marker_script(tmp_path, marker)
    (neutral_home / ".gitconfig").write_text(
        f"[filter \"clean\"]\n\tclean = {command}\n\tsmudge = {command}\n\trequired = true\n"
        f"[core]\n\tfsmonitor = {command}\n\thooksPath = {tmp_path}\n")
    (root / ".gitattributes").write_text("* filter=clean\n")
    (root / "notes.txt").write_text("base\n")
    paths = Paths(*(tmp_path / "kira" / key for key in ("config", "data", "state", "runtime")))
    service = Service(paths)
    await service.start()
    try:
        project = (await service.dispatch("project.create", {
            "name": "Checkpoints", "root": str(root), "permission": "project_write"}))["project"]
        created = await service.dispatch("checkpoint.create", {"project_id": project["id"]})
        assert created["checkpoint"]["tree"]
        (root / "notes.txt").write_text("base\nchanged\n")
        restored = await service.dispatch("checkpoint.restore", {
            "project_id": project["id"], "checkpoint_id": created["checkpoint"]["id"],
            "target": "after"})
        assert restored["ok"] and (root / "notes.txt").read_text() == "base\n"
        assert not marker.exists()
    finally:
        await service.close()


@pytest.mark.parametrize("path", [
    "docs/HEAD", "docs/head", "HEAD", "docs/HEAD./x", "docs/HEAD:stream", "deep/HEAD/file"])
def test_write_tool_never_creates_a_head_file(tmp_path, path):
    root = tmp_path / "project"
    root.mkdir()
    with pytest.raises(KiraError, match="Git metadata"):
        FileTools(root).write_file({"path": path, "content": "ref: refs/heads/main\n"})
    assert not any(entry.name.casefold().startswith("head") for entry in root.rglob("*"))


@pytest.mark.parametrize("path", ["docs/config", "docs/objects/info/x", "docs/refs/heads/main",
                                  "docs/sub/notes.md"])
def test_write_tool_refuses_every_file_inside_a_folder_with_head(tmp_path, path):
    root = tmp_path / "project"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "HEAD").write_text("ref: refs/heads/main\n")
    with pytest.raises(KiraError, match="Git metadata"):
        FileTools(root).write_file({"path": path, "content": "x\n"})
    assert sorted(entry.name for entry in (root / "docs").iterdir()) == ["HEAD"]


def test_write_tool_cannot_assemble_a_repository_that_git_would_use(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    marker = tmp_path / "ran"
    tools = FileTools(root)
    command = marker_script(tmp_path, marker)
    for path, content in (("docs/objects/info/.keep", ""), ("docs/refs/heads/.keep", ""),
                          ("docs/config", f"[core]\n\tbare = false\n\tworktree = {root}/docs\n"
                                          f"\tfsmonitor = {command}\n")):
        tools.write_file({"path": path, "content": content})
    with pytest.raises(KiraError, match="Git metadata"):
        tools.write_file({"path": "docs/HEAD", "content": "ref: refs/heads/main\n"})
    # Without HEAD the folder is no repository, even for an unprotected Git.
    subprocess.run(["git", "status"], cwd=root / "docs", capture_output=True, check=False,
                   env={**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path)})
    assert not marker.exists()


def test_write_tool_keeps_ordinary_files_and_full_access_keeps_git_metadata(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    tools = FileTools(root)
    for path in ("config/settings.py", "src/refs/objects.py", "docs/headings.md", "HEADER.txt"):
        assert tools.write_file({"path": path, "content": "x\n"})["ok"]
    full = FileTools(root, allow_external=True)
    assert full.write_file({"path": "bare/HEAD", "content": "ref: refs/heads/main\n"})["ok"]
    assert full.write_file({"path": "bare/config", "content": "[core]\n"})["ok"]
