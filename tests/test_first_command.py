"""A new installation stays new whatever its first command: every provider off, the choice at the start.

Each command a person may give first runs on a new profile as Kira Terminal alone
(tests/fixtures/first_command.py: the window's libraries cannot be imported), in a real
process. Then the service starts: the one the command started, or else one started as
systemd starts it, without any client before it. Its decision must be «new» with every
provider off, which is what opens the welcome with the choice of the providers.

``kira update`` is the command that matters most: it writes in the profile without the
service (the last check, the downloaded package, a download left half way, the «updating»
mark), and before 0.47.0 nothing did.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from kira import __version__
from kira.client import Client
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.provider_choice import profile_is_new
from kira.domain.providers import PROVIDER_SWITCHES, PROVIDERS
from kira.ui import releases
from test_ui_support import isolated_service_environment

pytestmark = [pytest.mark.fresh_profile,
              pytest.mark.skipif(sys.platform == "win32", reason="the service's socket is Linux's here")]

FIXTURES = Path(__file__).parent / "fixtures"
FIRST_COMMAND = FIXTURES / "first_command.py"
WITHOUT_WINDOW = FIXTURES / "without_window.py"
KIRA_SETUP = Path(__file__).parents[1] / "packaging" / "windows" / "kira_setup.py"
SOURCE = Path(__file__).parents[1] / "src"
#: The file of the release, and the name kira update gives it in data/updates.
ASSET = "kira-terminal_ubuntu24.04_amd64.deb"
DEB = "kira-terminal_{version}_ubuntu24.04_amd64.deb"


def newer() -> str:
    major, minor, _ = releases.parse_version(__version__)
    return f"{major}.{minor + 1}.0"


# -- a new installation ----------------------------------------------------------------------------
class Installation:
    """A new profile and an empty project folder; ``env`` is what every process of it gets."""

    def __init__(self, root: Path, env: dict[str, str], paths: Paths) -> None:
        self.root, self.env, self.paths = root, env, paths
        self.project = root / "progetto"
        self.project.mkdir()

    def kira(self, *arguments: str, env: dict[str, str] | None = None,
             timeout: float = 90) -> subprocess.CompletedProcess:
        result = subprocess.run([sys.executable, "-I", str(FIRST_COMMAND), *arguments], cwd=self.project,
                                env={**self.env, **(env or {})}, capture_output=True, text=True,
                                timeout=timeout, stdin=subprocess.DEVNULL)
        assert "Traceback" not in result.stderr, result.stderr
        return result

    def written(self) -> list[str]:
        """Every file in the profile, relative to its folders (what the command left there)."""
        found = []
        for root in (self.paths.config, self.paths.data, self.paths.state):
            if root.exists():
                found += [str(path.relative_to(root.parent)) for path in root.rglob("*") if not path.is_dir()]
        return sorted(found)


@pytest.fixture
def installation(monkeypatch) -> Iterator[Installation]:
    # Short paths: the service's socket has a length limit.
    root = Path(tempfile.mkdtemp(prefix="kfc-"))
    try:
        environment = isolated_service_environment(monkeypatch, root / "home")
        # Kira Terminal alone: the command without the window's libraries, and a service it starts
        # (which here could import them) of the same edition, as the installation's file says.
        environment["KIRA_EDITION"] = "terminal"
        yield Installation(root, environment, Paths.from_env())
    finally:
        stop_any_service(Paths(*(root / "home" / part for part in ("config", "data", "state", "runtime"))))
        subprocess.run(["rm", "-rf", str(root)], check=False)


# -- the service, after the command ----------------------------------------------------------------
async def _request(paths: Paths, method: str, params: dict | None = None, timeout: float = 30):
    # This test runs with the window's libraries: the service is the other edition.
    client = Client(paths)
    try:
        await asyncio.wait_for(client.connect(same_installation=False), timeout)
        return await client.request(method, params or {}, timeout=timeout)
    finally:
        await client.close()


def call(paths: Paths, method: str, params: dict | None = None, timeout: float = 30):
    return asyncio.run(_request(paths, method, params, timeout))


def gone(pid: int) -> bool:
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return True
    return fields[0] in {"Z", "X"}


def stop_any_service(paths: Paths) -> None:
    """Stop the service of ``paths`` if one answers, and wait until its process has ended."""
    try:
        pid = int(call(paths, "hello", timeout=5)["pid"])
    except (OSError, ConnectionError, TimeoutError, KiraError, KeyError, ValueError):
        return
    try:
        call(paths, "service.shutdown", {"stop_work": True}, timeout=10)
    except (OSError, ConnectionError, TimeoutError, KiraError):
        pass
    deadline = time.monotonic() + 30
    while not gone(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if not gone(pid):
        os.kill(pid, signal.SIGKILL)


def started_as_new(installation: Installation, env: dict[str, str] | None = None) -> dict:
    """Start the service (if the command did not), then check its decision: «new», every provider off."""
    paths = installation.paths
    process = None
    log = installation.root / "service.log"
    try:
        call(paths, "hello", timeout=5)
    except (OSError, ConnectionError, TimeoutError, KiraError):
        # As systemd starts it at login: the service alone, no client cleans anything first.
        with log.open("ab") as stream:
            process = subprocess.Popen([sys.executable, "-I", str(WITHOUT_WINDOW), "service"],
                                       env={**installation.env, **(env or {})}, stdout=stream, stderr=stream)
        deadline = time.monotonic() + 60
        while True:
            try:
                call(paths, "hello", timeout=5)
                break
            except (OSError, ConnectionError, TimeoutError, KiraError):
                if time.monotonic() > deadline or process.poll() is not None:
                    raise AssertionError(log.read_text(errors="replace")) from None
                time.sleep(0.1)
    try:
        settings = call(paths, "settings.get")["settings"]
        assert settings["provider_setup"] == "new", installation.written()
        assert [name for name in PROVIDERS if settings[PROVIDER_SWITCHES[name]]] == []
        return settings
    finally:
        stop_any_service(paths)
        if process is not None:
            process.wait(timeout=30)


# -- a release on 127.0.0.1 ------------------------------------------------------------------------
class Releases:
    """GitHub's latest release and its files; with ``hang`` the package stops half way."""

    def __init__(self, version: str, files: dict[str, bytes], *, hang: bool = False) -> None:
        self.version, self.files, self.hang = version, files, hang
        self.release = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server's name
                base = f"http://127.0.0.1:{owner.port}"
                if self.path == "/latest":
                    payload = json.dumps({
                        "tag_name": f"v{owner.version}", "draft": False, "prerelease": False, "body": "",
                        "html_url": f"{base}/release",
                        "assets": [{"name": name, "browser_download_url": f"{base}/files/{name}",
                                    "size": len(content)} for name, content in owner.files.items()]}).encode()
                else:
                    name = self.path.removeprefix("/files/")
                    if name not in owner.files:
                        self.send_error(404)
                        return
                    payload = owner.files[name]
                    if owner.hang and name.endswith(".deb"):
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload[:len(payload) // 2])
                        self.wfile.flush()
                        owner.release.wait(60)
                        return
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> Releases:
        self.thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)

    @property
    def env(self) -> dict[str, str]:
        return {"KIRA_UPDATE_RELEASE_URL": f"http://127.0.0.1:{self.port}/latest"}


@pytest.fixture
def signed(tmp_path):
    """(the env that makes this Kira an installed package trusting a test key, the signed files)."""
    if not Path("/usr/bin/dpkg-deb").is_file():
        pytest.skip("the installed Ubuntu updater reads Debian package metadata")
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
    root = tmp_path / "package"
    control = root / "DEBIAN"
    control.mkdir(parents=True)
    docs = root / "usr" / "share" / "doc" / "kira-terminal"
    docs.mkdir(parents=True)
    (docs / "example.txt").write_bytes(b"kira-terminal " * 4096)

    def files(version: str) -> dict[str, bytes]:
        (control / "control").write_text(
            f"Package: kira-terminal\nVersion: {version}\nArchitecture: amd64\n"
            "Maintainer: Test <maintainer@example.invalid>\nDescription: Synthetic first-command package\n",
            encoding="utf-8",
        )
        archive = tmp_path / ASSET
        # The interrupted request needs a body large enough to have reached disk before termination.
        subprocess.run(["/usr/bin/dpkg-deb", "-Znone", "--build", str(root), str(archive)],
                       check=True, stdout=subprocess.DEVNULL)
        package = {ASSET: archive.read_bytes()}
        sums = "".join(f"{hashlib.sha256(content).hexdigest()}  {name}\n" for name, content in package.items()).encode()
        return {**package, "SHA256SUMS": sums, "SHA256SUMS.sig": key.sign(sums)}

    return {"KIRA_TEST_RELEASE_KEY": public}, files


# -- kira update / kira aggiorna -------------------------------------------------------------------
@pytest.mark.parametrize("command", ["update", "aggiorna"])
def test_kira_update_with_a_newer_release_first(installation, signed, command):
    env, files = signed
    with Releases(newer(), files(newer())) as server:
        result = installation.kira(command, env={**env, **server.env})
    assert result.returncode == 0, result.stderr
    assert "Firma e impronta verificate" in result.stdout and "Per installarlo esegui" in result.stdout
    package = installation.paths.data / "updates" / DEB.format(version=newer())
    assert package.is_file()
    assert (installation.paths.state / "update-check.json").is_file()
    assert not (installation.paths.data / "kira.sqlite3").exists()  # the service never started
    assert profile_is_new(installation.paths)
    started_as_new(installation)


def test_kira_update_with_the_same_release_first(installation, signed):
    env, files = signed
    with Releases(__version__, files(__version__)) as server:
        result = installation.kira("aggiorna", env={**env, **server.env})
    assert result.returncode == 0, result.stderr
    assert "è aggiornata" in result.stdout
    assert installation.written() == ["state/update-check.json"]
    started_as_new(installation)


def test_kira_update_whose_check_fails_first(installation, signed):
    env, _files = signed
    with Releases(newer(), {}) as server:
        closed = server.env
    result = installation.kira("update", env={**env, **closed})  # nobody listens there any more
    assert result.returncode == 1 and "non riuscito" in result.stderr
    started_as_new(installation)


def test_kira_update_stopped_during_the_download_first(installation, signed):
    """Closed half way (the terminal closed, the computer turned off): the partial file stays."""
    env, files = signed
    with Releases(newer(), files(newer()), hang=True) as server:
        process = subprocess.Popen([sys.executable, "-I", str(FIRST_COMMAND), "update"], cwd=installation.project,
                                   env={**installation.env, **env, **server.env}, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 60
            parts: list[Path] = []
            while not parts and time.monotonic() < deadline and process.poll() is None:
                time.sleep(0.1)
                parts = [path for path in (installation.paths.data / "updates").glob(".*.part")
                         if path.stat().st_size > 0] if (installation.paths.data / "updates").is_dir() else []
            assert parts, installation.written()
        finally:
            process.kill()
            process.wait(timeout=10)
    assert parts[0].exists() and (installation.paths.state / "update-check.json").is_file()
    started_as_new(installation)


def test_the_updating_mark_left_by_an_update_that_never_ended(installation):
    """«kira update» ended while apt or the installer ran: its mark stays until a client clears it.
    The service started as systemd starts it is the first to see the profile."""
    subprocess.run([sys.executable, "-I", "-c", "from kira.domain import updating; from kira.domain.paths import "
                    "Paths; updating.begin(Paths.from_env())"], env=installation.env, check=True, timeout=60)
    assert installation.written() == ["state/updating.json"]
    started_as_new(installation)


# -- the other first commands -------------------------------------------------------------------------
@pytest.mark.parametrize("arguments, code", [
    (["--version"], 0),
    (["--finestra"], 2),
    (["spotlight"], 2),
    (["--spotlight"], 2),
    (["--background"], 2),
    (["browser-install"], 2),
    (["stop-service"], 0),
    (["--help"], 0),
])
def test_commands_that_start_nothing(installation, arguments, code):
    result = installation.kira(*arguments)
    assert result.returncode == code, result.stderr
    if code == 2:
        assert "solo in Kira Desktop" in result.stderr
    assert installation.written() == []
    started_as_new(installation)


@pytest.mark.parametrize("arguments", [["doctor"], ["rpc", "hello"], ["-p", "Ciao Kira"]])
def test_commands_that_start_the_service(installation, arguments):
    result = installation.kira(*arguments)
    if arguments[0] == "-p":
        # A new folder is not a project yet: it is created by the first «kira» in it.
        assert result.returncode == 2 and "non è un progetto di Kira" in result.stderr, result.stderr
    else:
        assert result.returncode == 0, result.stderr
    assert call(installation.paths, "hello", timeout=10)["edition"] == "terminal"  # this command started it
    settings = started_as_new(installation)
    if arguments[0] == "doctor":
        report = json.loads(result.stdout)
        assert report["service"]["edition"] == "terminal"
        assert all(report[name]["available"] is False for name in PROVIDERS if name in report)
    assert settings["provider_setup"] == "new"


def test_the_record_systemd_keeps_of_a_stop_before_the_decision(installation):
    """A service that ended before it decided (for lack of memory, say): ExecStopPost runs first."""
    result = installation.kira("service-stopped", env={"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited",
                                                       "EXIT_STATUS": "1"})
    assert result.returncode == 0, result.stderr
    assert installation.written() == ["state/service-stop.json"]
    started_as_new(installation)


def test_the_windows_installers_steps_before_the_first_start(installation):
    """The privacy page's choice (``configure``) and the stop of an older Kira (``stop-service``)."""
    for arguments in (["stop-service", str(SOURCE)], ["configure", str(SOURCE), "--telemetry", "off"]):
        result = subprocess.run([sys.executable, "-I", str(KIRA_SETUP), *arguments], env=installation.env,
                                capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        assert result.returncode == 0, result.stderr
    assert installation.written() == ["config/ui.json"]
    assert json.loads((installation.paths.config / "ui.json").read_text())["anonymous_telemetry"] is False
    started_as_new(installation)


# -- kira, in a terminal ----------------------------------------------------------------------------
def _screen(installation: Installation, env: dict[str, str]) -> tuple[subprocess.Popen, int]:
    import fcntl
    import struct
    import termios

    fd, child = os.openpty()
    fcntl.ioctl(child, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    process = subprocess.Popen([sys.executable, "-I", str(FIRST_COMMAND)], cwd=installation.project,
                               env={**env, "TERM": "xterm-256color", "PROMPT_TOOLKIT_NO_CPR": "1",
                                    "COLUMNS": "120", "LINES": "40"},
                               stdin=child, stdout=child, stderr=child, start_new_session=True)
    os.close(child)
    return process, fd


def _until(fd: int, needle: str, timeout: float = 60) -> str:
    seen = b""
    end = time.monotonic() + timeout
    while needle.encode() not in seen and time.monotonic() < end:
        ready, _, _ = select.select([fd], [], [], 0.1)
        if ready:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            seen += data
    text = seen.decode("utf-8", "replace")
    assert needle in text, text[-3000:]
    return text


def _close(process: subprocess.Popen, fd: int) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
    os.close(fd)


def test_kira_in_a_terminal_opens_the_welcome_with_the_choice(installation):
    process, fd = _screen(installation, installation.env)
    try:
        _until(fd, "Benvenuto in Kira")
    finally:
        _close(process, fd)
    started_as_new(installation)


def test_kira_update_then_kira_opens_the_welcome(installation, signed):
    """What the person sees: «kira update» first, then «kira» shows the welcome, every provider off."""
    env, files = signed
    with Releases(newer(), files(newer())) as server:
        assert installation.kira("update", env={**env, **server.env}).returncode == 0
    process, fd = _screen(installation, installation.env)
    try:
        _until(fd, "Benvenuto in Kira")
    finally:
        _close(process, fd)
    started_as_new(installation)


def test_kira_on_the_default_profile_cleans_kira_desktops_autostart_and_stays_new(monkeypatch):
    """After the switch from Kira Desktop the start removes its «start with the computer» entry,
    which lies next to the profile, never in it (``kira.terminal.desktop_only``). Here the profile
    is the default one (no KIRA_HOME), the only one where that happens."""
    from kira.terminal.desktop_only import forget_desktop_autostart
    from kira.ui.autostart import BACKGROUND, DEB_COMMAND

    if Path(DEB_COMMAND).exists():
        pytest.skip("Kira Desktop is installed on this computer: its entry is kept by design")
    root = Path(tempfile.mkdtemp(prefix="kfd-"))
    try:
        monkeypatch.delenv("KIRA_HOME", raising=False)
        for name, folder in (("HOME", "h"), ("XDG_CONFIG_HOME", "c"), ("XDG_DATA_HOME", "d"),
                             ("XDG_STATE_HOME", "s"), ("XDG_RUNTIME_DIR", "r"), ("XDG_CACHE_HOME", "k"),
                             ("CODEX_HOME", "x")):
            (root / folder).mkdir(mode=0o700)
            monkeypatch.setenv(name, str(root / folder))
        environment = {**os.environ, "KIRA_EDITION": "terminal"}
        entry = root / "c" / "autostart" / "kira-desktop.desktop"
        entry.parent.mkdir()
        entry.write_text(f"[Desktop Entry]\nType=Application\nName=Kira Desktop\nExec={DEB_COMMAND} {BACKGROUND}\n")
        assert forget_desktop_autostart(environ=environment, home=root / "h", installed_terminal=True,
                                        platform="linux")
        assert not entry.exists()
        installation = Installation(root, environment, Paths.from_env())
        assert installation.written() == []
        started_as_new(installation)
    finally:
        stop_any_service(Paths.from_env())
        subprocess.run(["rm", "-rf", str(root)], check=False)
