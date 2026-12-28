"""Selection of write confinement and the directories given to it."""

import asyncio
import os
import stat
import subprocess
import sys

import pytest

from kira.domain.contracts import KiraError
from kira.tools import sandbox
from kira.tools.runner import CommandRunner


@pytest.mark.parametrize("abi", [1, 2])
def test_legacy_landlock_uses_the_available_fallback(tmp_path, monkeypatch, abi):
    monkeypatch.setattr(sandbox, "landlock_abi_version", lambda: abi)
    monkeypatch.setattr(sandbox, "landlock_usable", sandbox.landlock_usable.__wrapped__)
    monkeypatch.setattr(sandbox, "_libc", lambda: None)
    monkeypatch.setattr(sandbox, "bwrap_usable", lambda: True)
    assert sandbox.probe_sandbox()["backend"] == "bwrap"
    assert sandbox.confinement("workspace_write", wrapper=False) == "none"
    assert not sandbox.apply_landlock_sandbox(tmp_path, "workspace_write")
    monkeypatch.setattr(sandbox, "bwrap_usable", lambda: False)
    assert sandbox.confinement("workspace_write") == "none"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Landlock temporary directories")
@pytest.mark.parametrize("invalid", ["owner", "permissions"])
def test_a_preexisting_temp_directory_must_be_private(tmp_path, monkeypatch, invalid):
    monkeypatch.setattr(sandbox, "SYSTEM_TMPDIR", tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    if invalid == "owner":
        uid = os.getuid() + 1
        monkeypatch.setattr(os, "getuid", lambda: uid)
    directory = tmp_path / f"kira-sandbox-{os.getuid()}"
    directory.mkdir(mode=0o700)
    if invalid == "permissions":
        directory.chmod(0o750)
    monkeypatch.setattr(sandbox, "landlock_usable", lambda: True)
    with pytest.raises(KiraError) as caught:
        sandbox.sandbox_preexec(project, "workspace_write")
    assert caught.value.code == "SANDBOX_FAILED"
    assert sandbox.sandbox_preexec(project, "unrestricted") is None


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Landlock directory grants")
def test_landlock_grants_the_open_project_and_private_temp_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "SYSTEM_TMPDIR", tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    temporary = sandbox.sandbox_tmpdir(project)
    assert stat.S_IMODE(temporary.stat().st_mode) == 0o700
    expected = [temporary.stat(), project.stat()]
    granted = []

    class Ruleset:
        def prctl(self, *args):
            return 0

        def syscall(self, call, *args):
            if call.value == sandbox.SYS_LANDLOCK_CREATE_RULESET:
                return os.open(os.devnull, os.O_RDONLY)
            assert call.value == sandbox.SYS_LANDLOCK_RESTRICT_SELF
            return 0

    def grant(libc, ruleset, fd, rights):
        granted.append(os.fstat(fd))
        return True

    monkeypatch.setattr(sandbox, "landlock_abi_version", lambda: 3)
    monkeypatch.setattr(sandbox, "_libc", Ruleset)
    monkeypatch.setattr(sandbox, "_add_fd_rule", grant)
    monkeypatch.setattr(sandbox, "_add_path_rule", lambda *args: True)
    monkeypatch.chdir(project)
    assert sandbox.apply_landlock_sandbox(project, "workspace_write")
    assert len(granted) == len(expected)
    assert all(os.path.samestat(actual, wanted) for actual, wanted in zip(granted, expected, strict=True))
    monkeypatch.chdir(tmp_path)
    assert not sandbox.apply_landlock_sandbox(project, "workspace_write")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Bubblewrap directory grants")
async def test_bubblewrap_gets_only_the_open_project_descriptor(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "landlock_usable", lambda: False)
    monkeypatch.setattr(sandbox, "bwrap_usable", lambda: True)
    monkeypatch.setattr(sandbox, "_bwrap_binary", lambda: "/usr/bin/bwrap")
    observed = []

    async def inspect_spawn(factory, *argv, **options):
        fd, = options["pass_fds"]
        observed.append(fd)
        assert os.path.samestat(os.fstat(fd), tmp_path.stat())
        assert os.path.samefile(options["cwd"], tmp_path)
        mount = argv.index("--bind-fd")
        assert argv[mount + 1:mount + 3] == (str(fd), str(tmp_path))
        raise subprocess.SubprocessError("mock launch stopped here")

    monkeypatch.setattr(asyncio.get_running_loop(), "subprocess_exec", inspect_spawn)
    with pytest.raises(KiraError) as caught:
        await CommandRunner().run(tmp_path, {"argv": ["example"]}, asyncio.Event(), sandbox_mode="workspace_write")
    assert caught.value.code == "SANDBOX_FAILED"
    with pytest.raises(OSError):
        os.fstat(observed[0])
