"""Command line and service bootstrap boundaries, using only synthetic local services."""

import asyncio
import fcntl
import json
import os
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from kira import __version__
from kira import client as client_module
from kira.cli import main
from kira.client import Client, ensure_service
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.provider_routing import BACKENDS as ROUTED_BACKENDS

PACKAGED_UNIT = "/usr/lib/systemd/user/kira-desktop.service"
# The service's own list: doctor must cover every provider it routes, in the same order.
PROVIDERS = tuple(ROUTED_BACKENDS)


@pytest.fixture
def cli(monkeypatch):
    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["kira-desktop", *argv])
        return main()

    return run


class FakeService:
    """A line-oriented stand-in for the service socket, served from a thread."""

    def __init__(self, path: Path, *, app_version: str = __version__, protocol: int = 1,
                 answers: dict | None = None, hello: dict | None = None):
        self.app_version, self.protocol, self.answers = app_version, protocol, answers or {}
        self.hello = hello or {}
        self.requests: list[dict] = []
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(path))
        self.listener.listen()
        self.listener.settimeout(0.1)
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        while not self.stopped.is_set():
            try:
                connection, _ = self.listener.accept()
            except (TimeoutError, OSError):
                continue
            with connection, connection.makefile("rwb") as stream:
                for line in stream:
                    request = json.loads(line)
                    self.requests.append(request)
                    if request["method"] == "hello":
                        answer = {"result": {"version": self.protocol, "app_version": self.app_version,
                                             "capabilities": {}, **self.hello}}
                    else:
                        answer = self.answers.get(request["method"], {"result": {}})
                        if callable(answer):
                            answer = answer(request["params"])
                    if answer is None:  # ends without answering
                        break
                    stream.write(json.dumps({"version": 1, "id": request["id"], **answer}).encode() + b"\n")
                    stream.flush()

    def methods(self):
        return [request["method"] for request in self.requests]

    def close(self):
        self.stopped.set()
        self.thread.join(5)
        self.listener.close()


@pytest.fixture
def profile(tmp_path, monkeypatch):
    home = tmp_path / "p"
    monkeypatch.setenv("KIRA_HOME", str(home))
    return home


@pytest.fixture
def service(profile):
    Paths.from_env().ensure()
    services = []

    def start(**options):
        services.append(FakeService(Paths.from_env().socket, **options))
        return services[-1]

    yield start
    for item in services:
        item.close()


@pytest.fixture
def no_bootstrap(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("The command must not start a service")

    monkeypatch.setattr(client_module, "ensure_service", refuse)


@pytest.fixture
def bootstrap_noop(monkeypatch):
    async def ready(*args, **kwargs):
        return None

    monkeypatch.setattr(client_module, "ensure_service", ready)


def output(capsys):
    captured = capsys.readouterr()
    return (json.loads(captured.out) if captured.out.strip() else None,
            json.loads(captured.err) if captured.err.strip() else None)


# TL-8: stop-service works across versions and never starts a service.
def test_stop_service_without_a_running_service_starts_nothing(profile, no_bootstrap, capsys, cli):
    assert cli("stop-service") == 0
    out, err = output(capsys)
    assert out == {"stopping": False, "running": False, "message": "Kira service is not running"}
    assert err is None and not profile.exists()


def test_stop_service_stops_a_service_of_another_version(service, no_bootstrap, capsys, cli):
    fake = service(app_version="0.0.1", answers={"service.shutdown": {"result": {"stopping": True}}})
    assert cli("stop-service") == 0
    out, err = output(capsys)
    assert out == {"stopping": True, "service_version": "0.0.1"} and err is None
    assert fake.methods() == ["hello", "service.shutdown"]
    # An older service may not know the field that names who asks: it is never sent to it.
    assert fake.requests[-1]["params"] == {}


def test_stop_service_names_itself_to_a_service_of_this_version(service, no_bootstrap, capsys, cli):
    fake = service(answers={"service.shutdown": {"result": {"stopping": True}}})
    assert cli("stop-service") == 0
    assert fake.requests[-1]["params"] == {"origin": "stop_service"}


def test_stop_service_reports_a_busy_service_as_an_error(service, no_bootstrap, capsys, cli):
    service(answers={"service.shutdown": {"error": {"code": "BUSY", "message": "Active runs remain"}}})
    assert cli("stop-service") == 1
    out, err = output(capsys)
    assert out is None and err == {"error": {"code": "BUSY", "message": "Active runs remain"}}


# The installation command stops Kira as kira update does: never under an open window.
def test_stop_service_for_an_update_asks_as_kira_update(service, no_bootstrap, capsys, cli):
    fake = service(answers={"service.shutdown": {"result": {"stopping": True}}})
    assert cli("stop-service", "--update") == 0
    assert fake.requests[-1]["params"] == {"origin": "update"}


def test_stop_service_for_an_update_reports_an_open_window(service, no_bootstrap, capsys, cli):
    service(answers={"service.shutdown": {"error": {"code": "WINDOW_OPEN", "message": "Kira Desktop is open"}}})
    assert cli("stop-service", "--update") == 1
    out, err = output(capsys)
    assert out is None and err["error"]["code"] == "WINDOW_OPEN"


def test_stop_service_for_an_update_asks_another_version_for_its_windows(service, no_bootstrap, capsys, cli):
    fake = service(app_version="0.0.1", answers={"service.clients": {"result": {"clients": {"window": 1}}}})
    assert cli("stop-service", "--update") == 1
    _, err = output(capsys)
    assert err["error"]["code"] == "WINDOW_OPEN"
    assert fake.methods() == ["hello", "service.clients"]  # nothing stopped


def test_stop_service_for_an_update_stops_another_version_without_windows(service, no_bootstrap, capsys, cli):
    fake = service(app_version="0.0.1", answers={"service.clients": {"result": {"clients": {"terminal": 1}}},
                                                 "service.shutdown": {"result": {"stopping": True}}})
    assert cli("stop-service", "--update") == 0
    assert fake.methods() == ["hello", "service.clients", "service.shutdown"]
    assert fake.requests[-1]["params"] == {}


def test_stop_service_for_an_update_without_a_service_starts_nothing(profile, no_bootstrap, capsys, cli):
    assert cli("stop-service", "--update") == 0
    out, _ = output(capsys)
    assert out["running"] is False and not profile.exists()


def test_other_commands_still_refuse_another_version(service, bootstrap_noop, capsys, cli):
    fake = service(app_version="0.0.1")
    assert cli("rpc", "project.list") == 1
    _, err = output(capsys)
    assert err["error"]["code"] == "VERSION_MISMATCH" and "stop-service" in err["error"]["message"]
    assert fake.methods() == ["hello"]


# TL-18: arguments are validated first; errors are structured, on stderr, with a nonzero exit.
@pytest.mark.parametrize("argv", [["rpc", "project.list", "{not json"], ["rpc", "project.list", "[1, 2]"],
                                  ["workspace", "project-id", "--request-id", "fixed-id"]])
def test_invalid_arguments_are_rejected_before_any_service_starts(profile, no_bootstrap, capsys, cli,
                                                                   argv):
    with pytest.raises(SystemExit) as exit_status:
        cli(*argv)
    assert exit_status.value.code == 2
    assert capsys.readouterr().out == "" and not profile.exists()


def test_service_errors_and_timeouts_are_structured_on_stderr(service, bootstrap_noop, capsys, monkeypatch,
                                                            cli):
    service(answers={"project.snapshot": {"error": {"code": "NOT_FOUND", "message": "Unknown project"}}})
    assert cli("rpc", "project.snapshot", '{"project_id": "missing"}') == 1
    out, err = output(capsys)
    assert out is None and err == {"error": {"code": "NOT_FOUND", "message": "Unknown project"}}
    original = Client.request

    async def slow(self, method, params=None, timeout=45):
        if method == "project.list":
            raise TimeoutError()
        return await original(self, method, params, timeout)

    monkeypatch.setattr(Client, "request", slow)
    assert cli("rpc", "project.list") == 1
    out, err = output(capsys)
    assert out is None and err["error"]["code"] == "TIMEOUT" and err["error"]["message"]


def test_browser_install_errors_are_reported_without_traceback(profile, capsys, monkeypatch, cli):
    def download(*args, **kwargs):
        raise AssertionError("No engine is downloaded by this test")

    monkeypatch.setattr("kira.tools.browser_install.subprocess.run", download)
    engine = Paths.from_env().data / "browser-engine"
    engine.mkdir(parents=True)
    lock = os.open(engine / ".install.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert cli("browser-install") == 1
    finally:
        os.close(lock)
    out, err = output(capsys)
    assert out is None and err["error"]["code"] == "BUSY"
    monkeypatch.setattr("kira.tools.browser_install.importlib.util.find_spec", lambda name: None)
    assert cli("browser-install") == 1
    _, err = output(capsys)
    assert "Playwright" in err["error"]["message"]


# TL-20: doctor reports every provider, even when one of them fails.
def test_doctor_reports_every_provider_even_when_one_fails(service, bootstrap_noop, capsys, cli):
    from kira.cli import DOCTOR_BACKENDS

    assert DOCTOR_BACKENDS == PROVIDERS and len(PROVIDERS) == 13
    # OpenRouter (with your own key) is never listed next to Kira Cloud: last, as everywhere else.
    from kira.domain.providers import PROVIDERS as LISTED

    assert DOCTOR_BACKENDS == LISTED and DOCTOR_BACKENDS[-1] == "openrouter"
    assert {"google_cloud", "openrouter", "kira_cloud", "openai_compatible", "kira_local",
            "claude_api", "openai_api"} <= set(DOCTOR_BACKENDS)
    def discover(params):
        if params["backend"] == "codex":
            return {"error": {"code": "UNAVAILABLE", "message": "Codex executable not found"}}
        return {"result": {"available": True, "backend": params["backend"]}}

    fake = service(answers={"backend.discover": discover, "system.resources": {"result": {"gpus": []}}})
    assert cli("doctor") == 0
    out, _ = output(capsys)
    assert out["codex"] == {"available": False, "error": {"code": "UNAVAILABLE",
                                                          "message": "Codex executable not found"}}
    assert all(out[name] == {"available": True, "backend": name}
               for name in PROVIDERS if name != "codex")
    assert [request["params"]["backend"] for request in fake.requests
            if request["method"] == "backend.discover"] == list(PROVIDERS)


# TL-29: a failed handshake releases its socket and reader task.
async def test_failed_handshake_closes_connection_and_reader(tmp_path):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "run")))
    paths.ensure()
    closed = asyncio.Event()

    async def handler(reader, writer):
        request = json.loads(await reader.readline())
        writer.write(json.dumps({"version": 1, "id": request["id"],
                                 "error": {"code": "BUSY", "message": "Starting"}}).encode() + b"\n")
        await writer.drain()
        await reader.read()
        closed.set()
        writer.close()

    server = await asyncio.start_unix_server(handler, str(paths.socket))
    async with server:
        client = Client(paths)
        try:
            with pytest.raises(KiraError, match="Starting"):
                await client.connect()
            assert client._reader_task.done() and client.writer.is_closing()
            await asyncio.wait_for(closed.wait(), 2)
        finally:
            # Lets the server shut down even when the assertions above fail.
            await client.close()


async def test_relaxed_handshake_still_requires_the_same_protocol(tmp_path):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "run")))
    paths.ensure()
    hello = {"version": 1, "app_version": "0.0.1"}

    async def handler(reader, writer):
        while line := await reader.readline():
            request = json.loads(line)
            writer.write(json.dumps({"version": 1, "id": request["id"], "result": hello}).encode() + b"\n")
            await writer.drain()
        writer.close()

    server = await asyncio.start_unix_server(handler, str(paths.socket))
    async with server:
        relaxed = Client(paths)
        assert (await relaxed.connect(same_version=False))["app_version"] == "0.0.1"
        await relaxed.close()
        with pytest.raises(KiraError, match="stop-service"):
            await Client(paths).connect()
        hello["version"] = 2
        with pytest.raises(KiraError, match="protocol"):
            await Client(paths).connect(same_version=False)


# TL-15 and TL-16: systemd only starts the packaged code; failures name the right log.
#: What `systemctl --user show --property=NeedDaemonReload` answers ("yes": the unit file changed).
NEED_RELOAD = {"value": "no"}


@pytest.fixture
def xdg_profile(tmp_path, monkeypatch):
    monkeypatch.delenv("KIRA_HOME", raising=False)
    for name, folder in (("XDG_CONFIG_HOME", "c"), ("XDG_DATA_HOME", "d"),
                         ("XDG_STATE_HOME", "s"), ("XDG_RUNTIME_DIR", "r")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    original = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self, **kwargs: True if str(self) == PACKAGED_UNIT
                        else original(self, **kwargs))
    launches: list[tuple[str, tuple]] = []
    NEED_RELOAD["value"] = "no"

    async def systemctl(*argv, **kwargs):
        launches.append(("systemctl", argv))
        output = (NEED_RELOAD["value"] if "--property=NeedDaemonReload" in argv else "").encode()
        return SimpleNamespace(wait=lambda: asyncio.sleep(0, result=0), returncode=0, kill=lambda: None,
                               communicate=lambda: asyncio.sleep(0, result=(output, b"")))

    def detached(command, **kwargs):
        launches.append(("detached", tuple(command)))

    monkeypatch.setattr(client_module.asyncio, "create_subprocess_exec", systemctl)
    monkeypatch.setattr(client_module.subprocess, "Popen", detached)
    return launches


def answer_after_launch(monkeypatch, launches):
    async def connect(self, *, same_version=True):
        # Only a start answers: asking systemd about the unit file starts nothing.
        if not any(kind == "detached" or "start" in argv for kind, argv in launches):
            raise ConnectionRefusedError
        return {"version": 1, "app_version": __version__}

    monkeypatch.setattr(Client, "connect", connect)


async def test_source_checkout_never_starts_the_packaged_unit(xdg_profile, monkeypatch):
    answer_after_launch(monkeypatch, xdg_profile)
    await ensure_service(Paths.from_env())
    assert [kind for kind, _ in xdg_profile] == ["detached"]
    assert xdg_profile[0][1][-2:] == ("-m", "kira.service.server")


async def test_installed_package_uses_the_packaged_unit(xdg_profile, monkeypatch):
    monkeypatch.setattr(client_module, "running_installed_package", lambda: True)
    answer_after_launch(monkeypatch, xdg_profile)
    await ensure_service(Paths.from_env())
    assert xdg_profile == [
        ("systemctl", ("systemctl", "--user", "show", "--property=NeedDaemonReload", "--value",
                       "kira-desktop.service")),
        ("systemctl", ("systemctl", "--user", "start", "kira-desktop.service"))]


async def test_an_updated_unit_file_is_reloaded_before_the_service_starts(xdg_profile, monkeypatch):
    """After a package update systemd still has the old unit (without OOMPolicy=continue)."""
    monkeypatch.setattr(client_module, "running_installed_package", lambda: True)
    NEED_RELOAD["value"] = "yes"
    answer_after_launch(monkeypatch, xdg_profile)
    await ensure_service(Paths.from_env())
    commands = [argv[2] for _kind, argv in xdg_profile]
    assert commands[:3] == ["show", "daemon-reload", "start"]


async def test_a_running_service_gets_its_updated_unit_too(xdg_profile, monkeypatch):
    """A reload applies the new unit to the running service without stopping it."""
    monkeypatch.setattr(client_module, "running_installed_package", lambda: True)
    NEED_RELOAD["value"] = "yes"

    async def running(self, *, same_version=True):
        return {"version": 1, "app_version": __version__}

    monkeypatch.setattr(Client, "connect", running)
    await ensure_service(Paths.from_env())
    assert [argv[2] for _kind, argv in xdg_profile] == ["show", "daemon-reload"]


async def test_a_source_checkout_never_reloads_systemd(xdg_profile, monkeypatch):
    NEED_RELOAD["value"] = "yes"
    answer_after_launch(monkeypatch, xdg_profile)
    await ensure_service(Paths.from_env())
    assert [kind for kind, _ in xdg_profile] == ["detached"]


async def test_ensure_service_replaces_idle_older_version_service(tmp_path, monkeypatch):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "run")))
    paths.ensure()
    old_service: FakeService | None = None

    def on_shutdown(_params):
        assert old_service is not None
        threading.Thread(target=old_service.close, daemon=True).start()
        return {"result": {"stopping": True}}

    old_service = FakeService(paths.socket, app_version="0.0.1", answers={"service.shutdown": on_shutdown})
    new_services: list[FakeService] = []

    def spawn_new(command, **kwargs):
        if paths.socket.exists():
            paths.socket.unlink()
        new_services.append(FakeService(paths.socket, app_version=__version__))

    monkeypatch.setattr(client_module.subprocess, "Popen", spawn_new)
    try:
        await ensure_service(paths)
        assert old_service.methods() == ["hello", "hello", "service.shutdown"]
        assert len(new_services) == 1
        async with Client(paths) as client:
            hello = await client.request("hello")
            assert hello["app_version"] == __version__
    finally:
        old_service.close()
        for svc in new_services:
            svc.close()


async def test_ensure_service_preserves_busy_older_version_service(tmp_path, monkeypatch):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "run")))
    paths.ensure()
    old_service = FakeService(
        paths.socket,
        app_version="0.0.1",
        answers={"service.shutdown": {"error": {"code": "BUSY", "message": "Active runs remain"}}},
    )
    launched = []
    monkeypatch.setattr(client_module.subprocess, "Popen", lambda *a, **kw: launched.append(a))
    try:
        with pytest.raises(KiraError) as exc_info:
            await ensure_service(paths)
        assert exc_info.value.code == "VERSION_MISMATCH"
        assert "Active runs remain" in str(exc_info.value)
        assert not launched
        assert old_service.methods() == ["hello", "hello", "service.shutdown"]
    finally:
        old_service.close()


async def test_a_service_that_ends_without_answering_the_stop_is_replaced(tmp_path, monkeypatch):
    """The other edition installed over it: its files are gone, it may end before answering."""
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "run")))
    paths.ensure()
    old_service: FakeService | None = None

    def vanish(_params):
        assert old_service is not None
        old_service.stopped.set()
        old_service.listener.close()
        paths.socket.unlink(missing_ok=True)
        return None

    old_service = FakeService(paths.socket, app_version="0.0.1", answers={"service.shutdown": vanish})
    new_services: list[FakeService] = []
    monkeypatch.setattr(client_module.subprocess, "Popen",
                        lambda command, **kwargs: new_services.append(FakeService(paths.socket)))
    try:
        await ensure_service(paths)
        assert old_service.methods() == ["hello", "hello", "service.shutdown"] and len(new_services) == 1
    finally:
        old_service.close()
        for svc in new_services:
            svc.close()


@pytest.mark.parametrize("still_installed", [True, False])
async def test_the_window_stops_the_other_editions_service_only_when_it_is_a_leftover(
        tmp_path, monkeypatch, still_installed):
    """A Kira Desktop window left open after switching to Kira Terminal: no ping-pong."""
    from kira.domain import edition as editions

    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "run")))
    paths.ensure()
    terminal_root = tmp_path / "kira-terminal"
    if still_installed:
        terminal_root.mkdir()
        (terminal_root / "edition").write_text("terminal\n", encoding="utf-8")
    monkeypatch.setattr(client_module, "installation",
                        lambda: editions.Installation(editions.DESKTOP, tmp_path / "kira-desktop", False, None, "file"))
    old_service: FakeService | None = None

    def on_shutdown(_params):
        assert old_service is not None
        threading.Thread(target=old_service.close, daemon=True).start()
        return {"result": {"stopping": True}}

    old_service = FakeService(paths.socket, hello={"edition": "terminal", "root": str(terminal_root)},
                              answers={"service.shutdown": on_shutdown})
    new_services: list[FakeService] = []

    def spawn_new(command, **kwargs):
        paths.socket.unlink(missing_ok=True)
        new_services.append(FakeService(paths.socket, hello={"edition": "desktop",
                                                             "root": str(tmp_path / "kira-desktop")}))

    monkeypatch.setattr(client_module.subprocess, "Popen", spawn_new)
    try:
        if still_installed:
            with pytest.raises(KiraError) as refused:
                await ensure_service(paths, spare_other_editions=True)
            assert refused.value.code == "VERSION_MISMATCH" and "service.shutdown" not in old_service.methods()
            assert not new_services
            # Kira Terminal itself (or `kira`) still replaces it: only the window spares it.
            await ensure_service(paths)
            assert old_service.methods()[-1] == "service.shutdown"
        else:
            await ensure_service(paths, spare_other_editions=True)
            assert old_service.methods()[-1] == "service.shutdown" and len(new_services) == 1
    finally:
        old_service.close()
        for svc in new_services:
            svc.close()


@pytest.mark.parametrize("installed", [True, False])
async def test_start_failure_names_the_log_of_the_start_mode(xdg_profile, monkeypatch, installed):
    monkeypatch.setattr(client_module, "running_installed_package", lambda: installed)
    monkeypatch.setattr(client_module, "START_POLLS", 2)
    monkeypatch.setattr(client_module, "START_POLL_SECONDS", 0)

    async def refused(self, *, same_version=True):
        raise ConnectionRefusedError

    monkeypatch.setattr(Client, "connect", refused)
    with pytest.raises(ConnectionError) as error:
        await ensure_service(Paths.from_env())
    if installed:
        assert "journalctl --user -u kira-desktop.service" in str(error.value)
        assert "service.log" not in str(error.value)
    else:
        assert str(Paths.from_env().state / "service.log") in str(error.value)


# TL-26: empty XDG variables are unset, and the socket limit names KIRA_HOME.
def test_empty_xdg_variables_are_treated_as_unset(tmp_path, monkeypatch):
    monkeypatch.delenv("KIRA_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        monkeypatch.setenv(name, "")
    paths = Paths.from_env()
    assert paths == Paths(tmp_path / ".config/kira", tmp_path / ".local/share/kira",
                          tmp_path / ".local/state/kira", tmp_path / ".local/state/kira/runtime")
    paths.ensure()


def test_socket_length_error_names_kira_home(tmp_path, monkeypatch):
    monkeypatch.setenv("KIRA_HOME", str(tmp_path / ("long-profile-" * 8)))
    with pytest.raises(ValueError, match="KIRA_HOME"):
        Paths.from_env().ensure()
