"""A stopping service always ends: a bounded wait for its listener, then an exit guard."""

import asyncio
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from kira.domain import ipc
from kira.domain.contracts import IPC_VERSION
from kira.domain.paths import Paths
from kira.domain.service_process import process_started, same_process
from kira.service import server as server_module
from kira.service.server import ExitGuard, Service


class StuckListener:
    """A listener whose count of open connections never reaches zero."""

    def __init__(self, real):
        self.real = real
        self.sockets = real.sockets

    def close(self):
        self.real.close()

    async def wait_closed(self):
        await asyncio.Event().wait()


@pytest.fixture
def profile(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="kira-stop-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        yield Paths.from_env()


async def test_close_does_not_wait_forever_for_the_listener(profile, monkeypatch, capsys):
    monkeypatch.setattr(server_module, "SERVER_CLOSE_SECONDS", 0.2)
    service = Service(profile)
    await service.start()
    assert service.server is not None
    service.server = StuckListener(service.server)  # type: ignore[assignment]
    began = time.monotonic()
    await asyncio.wait_for(service.close(), 2)
    assert time.monotonic() - began < 2
    assert service.close_step == "closed"
    assert not profile.socket.exists()
    assert "listener still counted open connections" in capsys.readouterr().err
    # The lock is released: another service starts on the same profile.
    again = Service(profile)
    await again.start()
    await again.close()


async def test_close_aborts_connected_clients(profile):
    service = Service(profile)
    await service.start()
    reader, writer = await asyncio.open_unix_connection(str(profile.socket))
    writer.write(json.dumps({"version": IPC_VERSION, "id": "1", "method": "hello", "params": {}}).encode() + b"\n")
    await writer.drain()
    assert json.loads(await reader.readline())["result"]["version"] == IPC_VERSION
    await asyncio.wait_for(service.close(), 5)
    assert await asyncio.wait_for(reader.read(), 2) == b""
    writer.close()


async def test_hello_names_the_service_process(profile):
    service = Service(profile)
    await service.start()
    try:
        hello = await service.dispatch("hello", {})
    finally:
        await service.close()
    assert hello["pid"] == os.getpid()
    assert hello["process_started"] == process_started(os.getpid())
    assert same_process(hello["pid"], hello["process_started"])
    assert not same_process(hello["pid"], hello["process_started"] + "0")


def test_process_start_of_an_ended_process_is_unknown():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert process_started(child.pid) is None
    assert process_started(0) is None


def test_exit_guard_leaves_with_code_zero_only_when_stopping_runs_late():
    calls, lines = [], []
    late = ExitGuard(lambda: "browser", seconds=0.2, exit_process=calls.append, log=lines.append)
    late.start()
    late.join(2)
    assert calls == [0]
    assert "browser" in lines[0]

    calls.clear()
    on_time = ExitGuard(lambda: "", seconds=0.2, exit_process=calls.append, log=lines.append)
    on_time.start()
    on_time.finish()
    on_time.join(2)
    assert calls == []


@pytest.mark.skipif(sys.platform != "win32", reason="a reset connection on loopback TCP is the Windows case")
def test_a_reset_connection_does_not_keep_the_service_alive():  # pragma: no cover - Windows only
    with tempfile.TemporaryDirectory(prefix="kira-reset-") as directory:
        environment = {**os.environ, "KIRA_HOME": directory,
                       "PYTHONPATH": os.pathsep.join([str(Path(__file__).resolve().parents[1] / "src"),
                                                      os.environ.get("PYTHONPATH", "")])}
        service = subprocess.Popen([sys.executable, "-m", "kira.service.server"], env=environment,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            paths = Paths(*(Path(directory) / part for part in ("config", "data", "state", "runtime")))
            for _ in range(200):
                if paths.socket.exists():
                    break
                time.sleep(0.1)
            host, port, token = ipc.read_endpoint(paths.socket)

            def frame(method, params, request_id):
                return json.dumps({"version": IPC_VERSION, "id": request_id, "method": method,
                                   "params": params}).encode() + b"\n"

            # One client authenticates, asks for something and resets the connection
            # without reading the answer.
            rude = socket.create_connection((host, port))
            rude.sendall(frame(ipc.AUTH_METHOD, {"token": token}, "a"))
            rude.recv(4096)
            rude.sendall(frame("project.list", {}, "b"))
            time.sleep(0.3)
            rude.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            rude.close()
            # Another one asks the service to stop.
            polite = socket.create_connection((host, port))
            stream = polite.makefile("rwb")
            stream.write(frame(ipc.AUTH_METHOD, {"token": token}, "c"))
            stream.flush()
            stream.readline()
            stream.write(frame("service.shutdown", {}, "d"))
            stream.flush()
            assert json.loads(stream.readline())["result"]["stopping"] is True
            assert service.wait(10) == 0
            polite.close()
        finally:
            if service.poll() is None:
                service.kill()
                service.wait(10)


async def test_shutdown_with_stop_work_stops_an_answer_in_progress(profile, tmp_path):
    from kira.domain.contracts import KiraError

    release = asyncio.Event()
    started = asyncio.Event()

    class Slow:
        async def discover(self):
            return {"available": True, "models": [{"id": "fixture-only"}], "capabilities": {}}

        async def run(self, ctx):
            started.set()
            await ctx.emit("message.delta", {"content": "half "})
            stop = asyncio.create_task(ctx.cancel.wait())
            done = asyncio.create_task(release.wait())
            try:
                await asyncio.wait({stop, done}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                stop.cancel()
                done.cancel()
            return {"state": "cancelled" if ctx.cancel.is_set() else "completed", "outcome": {}}

        async def close(self):
            pass

    backend = Slow()
    service = Service(profile, backend_factory=lambda name, settings: backend)
    await service.start()
    try:
        project = (await service.dispatch("project.create", {"root": str(tmp_path), "name": "Stop"}))["project"]
        session = (await service.dispatch("session.create", {"project_id": project["id"], "backend": "ollama",
                                                             "model": "fixture-only"}))["session"]
        run = (await service.dispatch("run.start", {"session_id": session["id"], "prompt": "go",
                                                    "request_id": "stop-work"}))["run"]
        await asyncio.wait_for(started.wait(), 10)
        with pytest.raises(KiraError) as refused:
            await service.dispatch("service.shutdown", {})
        assert refused.value.code == "BUSY" and not service.stopping.is_set()
        with pytest.raises(KiraError) as invalid:
            await service.dispatch("service.shutdown", {"stop_work": "yes"})
        assert invalid.value.code == "INVALID_ARGUMENT"
        result = await service.dispatch("service.shutdown", {"stop_work": True})
        assert result == {"stopping": True, "stopped_work": True}
        await asyncio.wait_for(service.stopping.wait(), 2)
    finally:
        await asyncio.wait_for(service.close(), 10)
    reopened = Service(profile)
    await reopened.start()
    try:
        state = reopened.store.one("runs", run["id"])["state"]
    finally:
        await reopened.close()
    assert state in {"interrupted", "cancelled"}


async def test_shutdown_with_stop_work_when_idle(profile):
    service = Service(profile)
    await service.start()
    try:
        assert await service.dispatch("service.shutdown", {"stop_work": True}) == {"stopping": True,
                                                                                    "stopped_work": False}
    finally:
        await service.close()


async def test_quit_when_done_pauses_new_work_waits_and_stops(profile, tmp_path, monkeypatch):
    from kira.domain.contracts import KiraError

    monkeypatch.setattr(server_module, "DRAIN_POLL_SECONDS", 0.05)
    release = asyncio.Event()
    started = asyncio.Event()

    class Slow:
        async def discover(self):
            return {"available": True, "models": [{"id": "fixture-only"}], "capabilities": {}}

        async def run(self, ctx):
            started.set()
            await release.wait()
            await ctx.emit("message.completed", {"content": "done"})
            return {"state": "completed", "outcome": {}}

        async def close(self):
            pass

    backend = Slow()
    service = Service(profile, backend_factory=lambda name, settings: backend)
    await service.start()
    try:
        project = (await service.dispatch("project.create", {"root": str(tmp_path), "name": "Fine"}))["project"]
        session = (await service.dispatch("session.create", {"project_id": project["id"], "backend": "ollama",
                                                             "model": "fixture-only"}))["session"]
        await service.dispatch("run.start", {"session_id": session["id"], "prompt": "go", "request_id": "first"})
        await asyncio.wait_for(started.wait(), 10)
        await service.dispatch("queue.add", {"session_id": session["id"], "request_id": "later", "prompt": "poi"})
        result = await service.dispatch("service.shutdown", {"when_done": True})
        assert result == {"stopping": False, "when_done": True, "active": True}
        assert (await service.dispatch("service.activity", {}))["closing_when_done"] is True
        assert service.prompt_queue.paused(project["id"])
        with pytest.raises(KiraError) as refused:
            await service.dispatch("run.start", {"session_id": session["id"], "prompt": "new", "request_id": "x"})
        assert refused.value.code == "SHUTTING_DOWN"
        # Cancelled: the queue goes on as before.
        assert await service.dispatch("service.shutdown_cancel", {}) == {"cancelled": True}
        assert not service.prompt_queue.paused(project["id"]) and not service.draining
        assert await service.dispatch("service.shutdown_cancel", {}) == {"cancelled": False}
        # Asked again: the answer finishes, the queued request stays saved, then the service stops.
        await service.dispatch("service.shutdown", {"when_done": True})
        assert not service.stopping.is_set()
        release.set()
        await asyncio.wait_for(service.stopping.wait(), 10)
        assert service.store.db.execute("SELECT status FROM prompt_queue WHERE request_id='later'").fetchone()[0] \
            in {"pending", "completed"}
        with pytest.raises(KiraError):
            await service.dispatch("service.shutdown", {"when_done": True, "stop_work": True})
    finally:
        await asyncio.wait_for(service.close(), 10)
