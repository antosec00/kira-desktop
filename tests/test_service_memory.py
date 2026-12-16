"""A command that runs the computer out of memory never stops Kira's service.

The systemd unit keeps the service when the kernel ends one of its processes
(``OOMPolicy=continue``), the commands are the kernel's first choice
(``oom_score_adj`` above the service's), a command ended for lack of memory says
so in its result, and a restart that systemd made on its own is told to the chat.
"""

import asyncio
import json
import os
import signal
import stat
import sys
import tempfile
import time
from pathlib import Path

import pytest

from kira.cli import main as cli_main
from kira.domain import oom, service_stop
from kira.domain.paths import Paths
from kira.service import server as server_module
from kira.service.server import Service, shutdown_origin
from kira.service.storage import new_id, now
from kira.tools import runner as runner_module
from kira.tools.runner import CommandRunner, command_preexec, out_of_memory_record

ROOT = Path(__file__).resolve().parents[1]
LINUX = sys.platform.startswith("linux")


def unit_lines() -> list[str]:
    return (ROOT / "packaging/kira-desktop.service").read_text().splitlines()


def test_the_unit_keeps_the_service_when_a_command_runs_out_of_memory():
    lines = unit_lines()
    assert "OOMPolicy=continue" in lines
    # The rest of the stop behaviour is unchanged: the whole group still ends with the service.
    assert "KillMode=control-group" in lines and "Restart=on-failure" in lines
    # One unit for both editions: the launcher of the installed edition's own root.
    stopped = "ExecStopPost=-/usr/bin/python3 -I -B @ROOT@/launcher.py service-stopped"
    assert stopped in lines and lines.index(stopped) > lines.index("[Service]")
    assert "ExecStart=/usr/bin/python3 -I -B @ROOT@/launcher.py service" in lines


# ---------------------------------------------------------------- the kernel's first choice

@pytest.mark.skipif(not LINUX or oom.own_score() is None, reason="Linux /proc only")
async def test_commands_and_what_they_start_score_higher_than_the_service(tmp_path):
    service_score = oom.own_score()
    assert service_score is not None
    expected = min(oom.MAX_SCORE, service_score + oom.COMMAND_SCORE_STEP)
    result = await CommandRunner().run(tmp_path, {"argv": [
        "/bin/sh", "-c", "cat /proc/self/oom_score_adj; sh -c 'cat /proc/self/oom_score_adj'"]}, asyncio.Event())
    assert result["ok"], result
    assert [int(line) for line in result["stdout"].split()] == [expected, expected]
    # The service itself keeps its score.
    assert oom.own_score() == service_score


@pytest.mark.skipif(not LINUX, reason="Linux only")
async def test_the_higher_score_also_applies_under_write_confinement(tmp_path):
    result = await CommandRunner().run(tmp_path, {"argv": ["/bin/cat", "/proc/self/oom_score_adj"]},
                                       asyncio.Event(), sandbox_mode="workspace_write")
    assert result["ok"], result
    service_score = oom.own_score() or 0
    assert int(result["stdout"]) == min(oom.MAX_SCORE, service_score + oom.COMMAND_SCORE_STEP)


def test_the_child_setup_runs_the_confinement_after_the_score(monkeypatch):
    order = []
    monkeypatch.setattr(oom, "raise_own_score", lambda: order.append("score"))
    setup = command_preexec(lambda: order.append("confine"))
    assert setup is not None
    setup()
    assert order == (["score", "confine"] if LINUX else ["confine"])
    if not LINUX:
        assert command_preexec(None) is None


def test_raising_the_score_never_fails(monkeypatch):
    monkeypatch.setattr(oom, "_SCORE_FILE", b"/nonexistent/oom_score_adj")
    oom.raise_own_score()


def test_the_score_never_passes_the_kernel_maximum(tmp_path, monkeypatch):
    score = tmp_path / "oom_score_adj"
    score.write_text("900\n")
    monkeypatch.setattr(oom, "_SCORE_FILE", str(score).encode())
    oom.raise_own_score()
    assert score.read_text().strip() == "1000"


# ---------------------------------------------------------------- counting what the kernel ended

def test_the_cgroup_counter_is_read_from_memory_events(tmp_path):
    group = tmp_path / "sys/fs/cgroup/user.slice/app.slice/kira-desktop.service"
    group.mkdir(parents=True)
    (group / "memory.events").write_text("low 0\nhigh 0\nmax 4\noom 2\noom_kill 1\noom_group_kill 0\n")
    proc = tmp_path / "cgroup"
    proc.write_text("0::/user.slice/app.slice/kira-desktop.service\n")
    directory = oom.cgroup_directory(proc, tmp_path / "sys/fs/cgroup")
    assert directory == group
    assert oom.cgroup_oom_kills(directory) == 1
    proc.write_text("0::/elsewhere\n")
    assert oom.cgroup_directory(proc, tmp_path / "sys/fs/cgroup") is None


@pytest.mark.parametrize("before,after,code,by_kira,expected", [
    (0, 1, -signal.SIGKILL, False, True),
    (0, 1, 128 + signal.SIGKILL, False, True),   # a shell whose program the kernel ended
    (0, 0, -signal.SIGKILL, False, False),       # killed, but not for lack of memory
    (0, 1, 1, False, False),                     # a failure of its own
    (0, 1, -signal.SIGKILL, True, False),        # Kira ended it (Stop, time limit)
    (None, 1, -signal.SIGKILL, False, False),    # no counter on this system
])
def test_out_of_memory_is_reported_only_when_the_kernel_ended_the_command(before, after, code, by_kira,
                                                                          expected):
    record = out_of_memory_record(before, after, code, stopped_by_kira=by_kira)
    assert (record is not None) is expected
    if record:
        assert record["code"] == "command_out_of_memory"


@pytest.mark.skipif(not LINUX, reason="POSIX signals")
async def test_a_command_the_kernel_ends_says_so_in_its_result(tmp_path, monkeypatch):
    counts = iter([3, 4])
    monkeypatch.setattr(runner_module.oom, "oom_kill_count", lambda: next(counts))
    result = await CommandRunner().run(tmp_path, {"argv": [
        sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]}, asyncio.Event())
    assert not result["ok"] and result["signal"] == signal.SIGKILL
    assert result["out_of_memory"]["code"] == "command_out_of_memory"


@pytest.mark.skipif(not LINUX, reason="POSIX signals")
async def test_a_command_kira_stops_is_not_reported_as_out_of_memory(tmp_path, monkeypatch):
    counts = iter([3, 4])
    monkeypatch.setattr(runner_module.oom, "oom_kill_count", lambda: next(counts))
    result = await CommandRunner(timeout=0.3).run(tmp_path, {"argv": [
        sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "time.sleep(30)"]}, asyncio.Event())
    assert result["timeout"] and "out_of_memory" not in result


# ---------------------------------------------------------------- why the previous service stopped

def test_the_stop_record_keeps_only_systemd_words():
    record = service_stop.stop_record({"SERVICE_RESULT": "oom-kill", "EXIT_CODE": "killed",
                                       "EXIT_STATUS": "KILL"}, 2, 10.0)
    assert record == {"result": "oom-kill", "exit_code": "killed", "exit_status": "KILL", "oom_kills": 2, "at": 10.0}
    assert service_stop.stop_record({}, 0, 1.0) is None
    assert service_stop.stop_record({"SERVICE_RESULT": "/etc/passwd"}, 0, 1.0) is None
    odd = service_stop.stop_record({"SERVICE_RESULT": "signal", "EXIT_STATUS": "a b"}, None, 1.0)
    assert odd is not None and odd["exit_status"] == ""


def test_the_record_is_private_and_read_once(tmp_path):
    state = tmp_path / "state"
    assert service_stop.save_stop_record(state, {"SERVICE_RESULT": "oom-kill", "EXIT_CODE": "killed",
                                                 "EXIT_STATUS": "TERM"})
    path = state / service_stop.RECORD_NAME
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    record = service_stop.take_stop_record(state)
    assert record is not None and record["result"] == "oom-kill"
    assert service_stop.take_stop_record(state) is None and not path.exists()
    assert not service_stop.save_stop_record(state, {})


def test_the_cli_records_the_stop_for_the_unit(tmp_path, monkeypatch):
    monkeypatch.setenv("KIRA_HOME", str(tmp_path))
    monkeypatch.setenv("SERVICE_RESULT", "signal")
    monkeypatch.setenv("EXIT_CODE", "killed")
    monkeypatch.setenv("EXIT_STATUS", "KILL")
    assert cli_main(["service-stopped"]) == 0
    record = json.loads((Paths.from_env().state / service_stop.RECORD_NAME).read_text())
    assert record["result"] == "signal" and record["exit_status"] == "KILL"


@pytest.mark.parametrize("record,restarts,reason", [
    ({"result": "oom-kill"}, 1, service_stop.OUT_OF_MEMORY),
    # OOMPolicy=continue: the kernel ended the service itself.
    ({"result": "signal", "exit_status": "KILL", "oom_kills": 1}, 1, service_stop.OUT_OF_MEMORY),
    ({"result": "signal", "exit_status": "KILL", "oom_kills": 0}, 1, service_stop.UNEXPECTED),
    ({"result": "core-dump", "exit_status": "SEGV"}, 2, service_stop.UNEXPECTED),
    ({"result": "oom-kill"}, 0, None),          # started on request, not by systemd
    ({"result": "oom-kill"}, None, None),       # not under the unit
    ({"result": "success"}, 1, None),
])
def test_why_this_start_is_an_automatic_restart(record, restarts, reason):
    assert service_stop.restart_reason({**record, "at": 100.0}, restarts, 110.0) == reason


def test_an_old_record_is_not_about_this_start():
    assert service_stop.restart_reason({"result": "oom-kill", "at": 0.0}, 1, service_stop.RECORD_MAX_AGE + 1) is None


def test_restarts_are_asked_only_inside_the_unit(monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    assert service_stop.automatic_restarts() is None


# ---------------------------------------------------------------- the restart in the chat

@pytest.fixture
def profile(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="kira-memory-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        (Path(directory) / "project").mkdir()
        yield Paths.from_env(), Path(directory) / "project"


async def open_runs(service, root):
    project = (await service.dispatch("project.create", {"name": "Synthetic memory", "root": str(root)}))["project"]
    session_id = new_id()
    service.store.db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)",
                             (session_id, project["id"], "ollama", "synthetic-model", "{}", None, now()))
    running, _ = service.store.create_run(session_id, "open-request", "Synthetic long work")
    stopped, _ = service.store.create_run(session_id, "stopped-request", "Synthetic earlier work")
    return running, stopped


async def test_an_automatic_restart_after_running_out_of_memory_is_told(profile, monkeypatch):
    paths, root = profile
    service = Service(paths)
    await service.start()
    running, stopped = await open_runs(service, root)
    # The stopping service marked this one itself (SIGTERM from systemd, OOMPolicy=stop).
    service.store.event(stopped["id"], "run.state", {"state": "interrupted", "error": "Run stopped"})
    await service.close()
    service_stop.save_stop_record(paths.state, {"SERVICE_RESULT": "oom-kill", "EXIT_CODE": "killed",
                                                "EXIT_STATUS": "KILL"})
    monkeypatch.setattr(service_stop, "automatic_restarts", lambda: 1)
    restarted = Service(paths)
    await restarted.start()
    try:
        recovered = restarted.store.one("runs", running["id"])
        assert recovered["state"] == "interrupted"
        assert recovered["outcome"]["service_stop"] == "out_of_memory"
        hello = await restarted.dispatch("hello", {})
        notice = hello["restart_notice"]
        assert notice["reason"] == "out_of_memory"
        assert set(notice["run_ids"]) == {running["id"], stopped["id"]}
    finally:
        await restarted.close()


async def test_a_start_on_request_tells_nothing_and_forgets_the_record(profile, monkeypatch):
    paths, root = profile
    service = Service(paths)
    await service.start()
    running, _ = await open_runs(service, root)
    await service.close()
    service_stop.save_stop_record(paths.state, {"SERVICE_RESULT": "oom-kill"})
    monkeypatch.setattr(service_stop, "automatic_restarts", lambda: 0)
    restarted = Service(paths)
    await restarted.start()
    try:
        assert "service_stop" not in restarted.store.one("runs", running["id"])["outcome"]
        assert "restart_notice" not in await restarted.dispatch("hello", {})
        assert not (paths.state / service_stop.RECORD_NAME).exists()
    finally:
        await restarted.close()


# ---------------------------------------------------------------- who asked to stop, in the log

async def test_every_stop_request_is_logged_with_who_asked(profile, capsys):
    paths, _root = profile
    service = Service(paths)
    await service.start()
    try:
        await service.dispatch("service.shutdown", {"when_done": True, "origin": "shortcut"})
        await service.dispatch("service.shutdown_cancel", {"origin": "tray"})
        log = capsys.readouterr().err
        assert "stop requested (when the work is done) by the window (Ctrl+Q)" in log
        assert "closing when the work is done cancelled (the window (icon next to the clock))" in log
        await service.dispatch("service.shutdown", {"origin": "Relazione segreta"})
        assert "stop requested (if idle) by another program" in capsys.readouterr().err
    finally:
        await service.close()


def test_origins_are_a_fixed_list():
    assert shutdown_origin("installer") == "the installer, through the window"
    assert shutdown_origin(None) == shutdown_origin(7) == shutdown_origin("anything") == "another program"


async def test_a_signal_is_logged_once(profile, capsys, monkeypatch):
    """`systemctl stop` (or systemd's OOMPolicy=stop) sends SIGTERM: the log says so."""
    paths, _root = profile
    monkeypatch.setattr(server_module, "Service", lambda: Service(paths))
    # serve() arms the exit guard for the rest of the process: here it must never end pytest.
    guard = server_module.ExitGuard
    monkeypatch.setattr(server_module, "ExitGuard", lambda step: guard(step, exit_process=lambda _code: None))

    async def stop_soon():
        await asyncio.sleep(0.5)
        os.kill(os.getpid(), signal.SIGTERM)

    if not LINUX:
        pytest.skip("POSIX signals")
    stopper = asyncio.create_task(stop_soon())
    await asyncio.wait_for(server_module.serve(), 30)
    await stopper
    assert capsys.readouterr().err.count("stop requested by signal SIGTERM") == 1


def test_the_record_command_needs_no_interface():
    """ExecStopPost runs it after every stop: it must not import Qt or start a service."""
    started = time.monotonic()
    code = ("import sys; from kira.cli import main; main(['service-stopped']); "
            "assert not any(name.startswith('PySide6') for name in sys.modules)")
    import subprocess
    with tempfile.TemporaryDirectory() as home:
        completed = subprocess.run([sys.executable, "-c", code], env={**os.environ, "KIRA_HOME": home},
                                   capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr
    assert time.monotonic() - started < 30
