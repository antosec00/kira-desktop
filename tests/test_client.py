"""Cross-process transport failure and XDG boundary behavior."""

import asyncio
import json
import os

import pytest

from kira import __version__
from kira.client import Client
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths


@pytest.fixture
def paths(tmp_path):
    value = Paths(*(tmp_path / p for p in ("config", "data", "state", "run")))
    value.ensure()
    return value


async def test_response_correlation_and_event_delivery(paths):
    async def handler(reader, writer):
        hello = json.loads(await reader.readline())
        writer.write(json.dumps({"version": 1, "id": hello["id"],
            "result": {"version": 1, "app_version": __version__}}).encode() + b"\n")
        await writer.drain()
        requests = [json.loads(await reader.readline()) for _ in range(2)]
        writer.write(json.dumps({"version": 1, "event": {"run_id": "a", "seq": 1}}).encode() + b"\n")
        writer.write(json.dumps({"version": 1, "team_event": {
            "team_id": "t", "seq": 1, "type": "team.message",
            "payload": {"content": "Shared finding"}}}).encode() + b"\n")
        for request in reversed(requests):
            writer.write(json.dumps({"version": 1, "id": request["id"],
                                    "result": {"method": request["method"]}}).encode() + b"\n")
        await writer.drain()
        await reader.read()
        writer.close()

    server = await asyncio.start_unix_server(handler, str(paths.socket))
    async with server, Client(paths) as client:
        one, two = await asyncio.gather(client.request("one"), client.request("two"))
        assert one == {"method": "one"} and two == {"method": "two"}
        assert await client.events.get() == {"run_id": "a", "seq": 1}
        assert await client.team_events.get() == {
            "team_id": "t", "seq": 1, "type": "team.message",
            "payload": {"content": "Shared finding"}}
        assert client.events.empty() and client.team_events.empty()


async def test_disconnect_fails_pending_mutation_instead_of_claiming_success(paths):
    async def handler(reader, writer):
        hello = json.loads(await reader.readline())
        writer.write(json.dumps({"version": 1, "id": hello["id"],
            "result": {"version": 1, "app_version": __version__}}).encode() + b"\n")
        await writer.drain()
        await reader.readline()
        writer.close()

    server = await asyncio.start_unix_server(handler, str(paths.socket))
    async with server, Client(paths) as client:
        with pytest.raises(ConnectionError, match="disconnected"):
            await client.request("run.start", {"request_id": "retained-by-caller"})
        assert not client.pending


async def test_version_mismatch_before_commands(paths):
    after_hello = asyncio.get_running_loop().create_future()

    async def handler(reader, writer):
        request = json.loads(await reader.readline())
        writer.write(json.dumps({"version": 1, "id": request["id"],
                                "result": {"version": 1, "app_version": "99.0.0"}}).encode() + b"\n")
        await writer.drain()
        # An assertion inside a server callback is only logged, so hand the bytes to the test.
        after_hello.set_result(await reader.read())
        writer.close()

    server = await asyncio.start_unix_server(handler, str(paths.socket))
    async with server:
        with pytest.raises(KiraError, match="old service"):
            await Client(paths).connect()
        # The client closed its side without sending any command after the hello.
        assert await asyncio.wait_for(after_hello, 10) == b""


def test_private_directories_and_no_symlink_store(paths, tmp_path):
    assert all(p.stat().st_mode & 0o777 == 0o700
               for p in (paths.config, paths.data, paths.state, paths.runtime, paths.artifacts))
    linked = tmp_path / "link"
    linked.symlink_to(paths.data)
    bad = Paths(paths.config, linked, paths.state, paths.runtime)
    with pytest.raises(ValueError, match="symlink"):
        bad.ensure()


def test_override_does_not_repurpose_home(monkeypatch, tmp_path):
    original_home = os.environ.get("HOME")
    monkeypatch.setenv("KIRA_HOME", str(tmp_path))
    paths = Paths.from_env()
    assert paths.data == tmp_path / "data"
    assert os.environ.get("HOME") == original_home


def test_detached_service_keeps_pythonpath_with_the_platform_separator(tmp_path, monkeypatch):
    """On Windows the separator is ';': a ':' would break a PYTHONPATH that names a drive."""
    from pathlib import Path

    import kira.client as client_module

    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PYTHONPATH", r"C:\prova\src")
    monkeypatch.setattr(os, "pathsep", ";")
    monkeypatch.setattr(client_module, "START_POLLS", 0)
    monkeypatch.setattr(client_module, "running_installed_package", lambda: False)

    async def refuse(self, *args, **kwargs):
        raise ConnectionError("no service")

    monkeypatch.setattr(client_module.Client, "connect", refuse)
    started = {}
    monkeypatch.setattr(client_module.subprocess, "Popen",
                        lambda command, **kwargs: started.update(env=kwargs["env"]))
    with pytest.raises(ConnectionError):
        asyncio.run(client_module.ensure_service(Paths.from_env()))
    source = str(Path(client_module.__file__).resolve().parents[1])
    assert started["env"]["PYTHONPATH"] == source + r";C:\prova\src"


def test_detached_service_gets_relative_pythonpath_entries_made_absolute(tmp_path, monkeypatch):
    """The service starts in its own folder: a developer's relative entries still name the same folders."""
    from pathlib import Path

    import kira.client as client_module

    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(["", "src", str(tmp_path / "lib"), "../extra"]))
    monkeypatch.setattr(client_module, "START_POLLS", 0)
    monkeypatch.setattr(client_module, "running_installed_package", lambda: False)

    async def refuse(self, *args, **kwargs):
        raise ConnectionError("no service")

    monkeypatch.setattr(client_module.Client, "connect", refuse)
    started = {}
    monkeypatch.setattr(client_module.subprocess, "Popen",
                        lambda command, **kwargs: started.update(env=kwargs["env"], cwd=kwargs["cwd"]))
    with pytest.raises(ConnectionError):
        asyncio.run(client_module.ensure_service(Paths.from_env()))
    source = str(Path(client_module.__file__).resolve().parents[1])
    assert started["cwd"] == str(Paths.from_env().state)
    assert started["env"]["PYTHONPATH"].split(os.pathsep) == [
        source, str(tmp_path / "work" / "src"), str(tmp_path / "lib"), str(tmp_path / "extra")]


def test_detached_service_on_windows_inherits_none_of_the_callers_handles(tmp_path, monkeypatch):
    """`kira.cmd rpc … | findstr`: a pipe the service inherited would stay open while it runs."""
    import sys

    import kira.client as client_module

    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(client_module, "START_POLLS", 0)
    monkeypatch.setattr(client_module, "running_installed_package", lambda: False)
    monkeypatch.setattr(sys, "platform", "win32")

    async def refuse(self, *args, **kwargs):
        raise ConnectionError("no service")

    monkeypatch.setattr(client_module.Client, "connect", refuse)
    started = {}
    monkeypatch.setattr(client_module.subprocess, "Popen", lambda command, **kwargs: started.update(kwargs))
    with pytest.raises(ConnectionError):
        asyncio.run(client_module.ensure_service(Paths.from_env()))
    # Only stdin (nothing) and the log: Python passes just those three handles to the service.
    assert started["close_fds"] is True
    assert started["stdin"] == client_module.subprocess.DEVNULL
    assert isinstance(started["stdout"], int) and started["stderr"] == started["stdout"]
    assert started["creationflags"] == getattr(client_module.subprocess, "CREATE_NO_WINDOW", 0x08000000)


def test_a_command_in_a_pipe_ends_while_the_service_it_started_goes_on(tmp_path):
    """`kira rpc … | cat`: the pipe closes when the command ends, not when the service it started does."""
    import subprocess
    import sys
    import time
    from pathlib import Path

    source = str(Path(__file__).resolve().parents[1] / "src")
    env = {key: value for key, value in os.environ.items() if not key.startswith(("KIRA_", "PYTHON"))}
    env.update({"KIRA_HOME": str(tmp_path / "home"), "PYTHONPATH": source, "XDG_RUNTIME_DIR": str(tmp_path / "run")})
    (tmp_path / "run").mkdir(mode=0o700)
    try:
        services = []
        for _service in ("to start", "already on"):
            started = time.monotonic()
            # A pipe whose reader waits for its end, as `| findstr` or `| cat` do.
            with subprocess.Popen([sys.executable, "-P", "-m", "kira.cli", "rpc", "hello"], cwd=tmp_path, env=env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                output, errors = process.communicate(timeout=90)
            assert process.returncode == 0, errors[-2000:]
            services.append(json.loads(output)["pid"])
            assert time.monotonic() - started < 60
        # The service the first command started is still on, and the second command used it.
        assert services[0] == services[1]
        os.kill(services[0], 0)
    finally:
        subprocess.run([sys.executable, "-P", "-m", "kira.cli", "stop-service"], cwd=tmp_path, env=env,
                       capture_output=True, timeout=60)
