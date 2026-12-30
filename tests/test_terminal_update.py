"""Updates from the terminal, without Qt: the file of each edition, its signature, ``kira update``.

Releases come from a scripted HTTP server on 127.0.0.1 (KIRA_UPDATE_RELEASE_URL), signed with
a key made for the test; apt, sudo and the installer are never run.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from kira import __version__
from kira.domain.edition import DESKTOP, TERMINAL
from kira.domain.paths import Paths
from kira.terminal import update
from kira.ui import releases
from kira.ui.preferences import read_preferences, write_preferences
from kira.ui.releases import asset_names, release_asset

SYSTEMS = ("24.04", "26.04", "windows")


def newer() -> str:
    major, minor, _ = releases.parse_version(__version__)
    return f"{major}.{minor + 1}.0"


def every_file(version: str) -> list[str]:
    return ["kira-desktop_ubuntu24.04_amd64.deb", "kira-desktop_ubuntu26.04_amd64.deb",
            "kira-desktop_windows_amd64_setup.exe", "kira-terminal_ubuntu24.04_amd64.deb",
            "kira-terminal_ubuntu26.04_amd64.deb", "kira-terminal_windows_amd64_setup.exe"]


def test_each_edition_takes_only_its_own_file():
    version = newer()
    release = {"version": version, "assets": {name: {} for name in every_file(version)}}
    chosen = {(edition, system): release_asset(release, system, edition)
              for edition in (DESKTOP, TERMINAL) for system in SYSTEMS}
    assert chosen == {
        (DESKTOP, "24.04"): "kira-desktop_ubuntu24.04_amd64.deb",
        (DESKTOP, "26.04"): "kira-desktop_ubuntu26.04_amd64.deb",
        (DESKTOP, "windows"): "kira-desktop_windows_amd64_setup.exe",
        (TERMINAL, "24.04"): "kira-terminal_ubuntu24.04_amd64.deb",
        (TERMINAL, "26.04"): "kira-terminal_ubuntu26.04_amd64.deb",
        (TERMINAL, "windows"): "kira-terminal_windows_amd64_setup.exe",
    }
    for system in SYSTEMS:
        assert all(name.startswith("kira-desktop_") for name in asset_names(system, DESKTOP, version))
        assert all(name.startswith("kira-terminal_") for name in asset_names(system, TERMINAL, version))
        # A release with only the other edition's files offers nothing.
        only_desktop = {"version": version, "assets": {name: {} for name in every_file(version)
                                                        if name.startswith("kira-desktop_")}}
        only_terminal = {"version": version, "assets": {name: {} for name in every_file(version)
                                                         if name.startswith("kira-terminal_")}}
        assert release_asset(only_desktop, system, TERMINAL) == ""
        assert release_asset(only_terminal, system, DESKTOP) == ""
    # Only the names published: an installer named with its version is not taken, for either edition.
    for edition, name in ((TERMINAL, f"kira-terminal_{version}_windows_amd64_setup.exe"),
                          (DESKTOP, f"kira-desktop_{version}_windows_amd64_setup.exe")):
        assert release_asset({"version": version, "assets": {name: {}}}, "windows", edition) == ""
    assert asset_names("22.04", TERMINAL, version) == () and asset_names("22.04", DESKTOP, version) == ()


class ReleaseServer:
    """GitHub's latest release and its files, on 127.0.0.1."""

    def __init__(self, files: dict[str, bytes], *, version: str) -> None:
        self.files = files
        self.version = version
        self.requests: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - http.server's name
                owner.requests.append(self.path)
                if self.path == "/latest":
                    base = f"http://127.0.0.1:{owner.port}"
                    body = json.dumps({"tag_name": f"v{owner.version}", "draft": False, "prerelease": False,
                                       "body": "Novità", "html_url": f"{base}/release",
                                       "assets": [{"name": name, "browser_download_url": f"{base}/files/{name}",
                                                   "size": len(content)} for name, content in owner.files.items()]})
                    payload = body.encode()
                else:
                    content = owner.files.get(self.path.removeprefix("/files/"))
                    if content is None:
                        self.send_error(404)
                        return
                    payload = content
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> ReleaseServer:
        self.thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/latest"


@pytest.fixture
def signer(monkeypatch):
    # The update flow uses synthetic package bodies. Native metadata has its own fixture tests.
    def identity(path, *, windows):
        name = "Terminal" if update.edition() == TERMINAL else "Desktop"
        return (f"Kira {name}" if windows else f"kira-{name.lower()}"), newer()

    monkeypatch.setattr(releases, "package_identity", identity)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
    monkeypatch.setattr(releases, "RELEASE_PUBLIC_KEY", public)
    return key


def signed_files(key, files: dict[str, bytes], *, sign_with=None) -> dict[str, bytes]:
    sums = "".join(f"{hashlib.sha256(content).hexdigest()}  {name}\n" for name, content in files.items()).encode()
    return {**files, "SHA256SUMS": sums, "SHA256SUMS.sig": (sign_with or key).sign(sums)}


@pytest.fixture
def terminal(tmp_path, monkeypatch):
    """Kira Terminal alone, installed from its .deb on Ubuntu 24.04, with a disposable profile."""
    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", tmp_path / "opt" / "kira-terminal"))
    monkeypatch.setattr(releases, "ubuntu_version", lambda: "24.04")
    monkeypatch.setattr(update, "edition", lambda: TERMINAL)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(update.shutil, "which", lambda name: "/usr/bin/sudo")
    monkeypatch.setattr(update, "as_root", lambda: False)
    paths = Paths.from_env()
    paths.ensure()
    return paths


def test_kira_update_installs_only_a_verified_file_after_a_confirmation(signer, terminal, monkeypatch, capsys):
    payload = b"kira-terminal package"
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": payload,
                                  "kira-desktop_ubuntu24.04_amd64.deb": b"the other edition"})
    ran, stopped, asked = [], [], []
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        # No: nothing is stopped or installed, the verified file stays.
        code = update.main(ask=lambda question: asked.append(question) or "n", paths=terminal,
                           run=ran.append, stop=lambda paths: stopped.append(paths) or "")
        assert code == 0 and ran == [] and stopped == []
        package = terminal.data / "updates" / f"kira-terminal_{newer()}_ubuntu24.04_amd64.deb"
        assert package.read_bytes() == payload and package.stat().st_mode & 0o777 == 0o600
        out = capsys.readouterr().out
        assert f" < {package}" in out and "annullato" in out
        # Yes: the service stops first, then the exact command shown runs.
        code = update.main(ask=lambda question: "s", paths=terminal, run=lambda command: ran.append(command) or 0,
                           stop=lambda paths: stopped.append(paths) or "")
    assert code == 0 and stopped == [terminal]
    assert ran == [["/usr/bin/sudo", "/usr/libexec/kira/install-deb", "terminal", package.name, hashlib.sha256(payload).hexdigest()]]
    assert "/files/kira-desktop_ubuntu24.04_amd64.deb" not in server.requests
    assert "aggiornata" in capsys.readouterr().out


def test_kira_update_without_a_terminal_or_sudo_only_shows_the_commands(signer, terminal, monkeypatch, capsys):
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        monkeypatch.setattr(update, "interactive", lambda: False)
        assert update.main(paths=terminal, run=lambda command: pytest.fail("ran"),
                           stop=lambda paths: pytest.fail("stopped")) == 0
        assert "/usr/bin/sudo /usr/libexec/kira/install-deb terminal" in capsys.readouterr().out
        monkeypatch.setattr(update.shutil, "which", lambda name: None)
        assert update.main(ask=lambda question: pytest.fail("asked"), paths=terminal,
                           run=lambda command: pytest.fail("ran"), stop=lambda paths: pytest.fail("stopped")) == 0
        assert "kira stop-service" in capsys.readouterr().out


def test_a_busy_kira_or_a_failed_install_changes_nothing(signer, terminal, monkeypatch, capsys):
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "s", paths=terminal, run=lambda command: pytest.fail("ran"),
                           stop=lambda paths: "Kira sta lavorando") == 1
        assert "Kira sta lavorando" in capsys.readouterr().err
        assert update.main(ask=lambda question: "sì", paths=terminal, run=lambda command: 100,
                           stop=lambda paths: "") == 1
        assert "codice 100" in capsys.readouterr().err


@pytest.mark.parametrize("problem", ["signature", "checksum", "size", "missing"])
def test_a_file_that_fails_its_checks_is_never_installed(signer, terminal, monkeypatch, capsys, problem):
    payload = b"kira-terminal package"
    name = "kira-terminal_ubuntu24.04_amd64.deb"
    files = signed_files(signer, {name: payload}, sign_with=Ed25519PrivateKey.generate()
                         if problem == "signature" else None)
    if problem == "checksum":
        files[name] = b"tampered package"
    if problem == "size":
        monkeypatch.setattr(releases, "MAX_PACKAGE_BYTES", len(payload) - 1)
    if problem == "missing":
        files = signed_files(signer, {"kira-desktop_ubuntu24.04_amd64.deb": payload})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        code = update.main(ask=lambda question: pytest.fail("asked"), paths=terminal,
                           run=lambda command: pytest.fail("ran"), stop=lambda paths: pytest.fail("stopped"))
    assert code == 1
    error = capsys.readouterr().err
    assert {"signature": "firma", "checksum": "impronta", "size": "più grande",
            "missing": "non contiene"}[problem] in error
    assert not list(terminal.data.glob("updates/*.deb"))
    assert not any(path.endswith("kira-desktop_ubuntu24.04_amd64.deb") for path in server.requests)


def test_windows_starts_the_verified_installer_after_a_confirmation(signer, terminal, monkeypatch, capsys):
    monkeypatch.setattr(releases, "ubuntu_version", lambda: "windows")
    monkeypatch.setattr(sys, "platform", "win32")
    files = signed_files(signer, {"kira-terminal_windows_amd64_setup.exe": b"installer",
                                  "kira-desktop_windows_amd64_setup.exe": b"other"})
    name = f"kira-terminal_{newer()}_windows_amd64_setup.exe"  # kept with its version, like Kira Desktop's
    started: list[Path] = []
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "n", paths=terminal, start_installer=started.append,
                           stop=lambda paths: "") == 0
        assert started == []
        assert update.main(ask=lambda question: "y", paths=terminal, start_installer=started.append,
                           stop=lambda paths: "") == 0
    assert started == [terminal.data / "updates" / name] and started[0].read_bytes() == b"installer"


def test_without_network_kira_update_says_so_and_the_start_says_nothing(terminal, monkeypatch, capsys):
    with ReleaseServer({}, version=newer()) as server:
        url = server.url
    monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", url)  # the server is gone: nothing answers
    assert update.main(ask=lambda question: pytest.fail("asked"), paths=terminal) == 1
    error = capsys.readouterr().err
    assert "non riuscito" in error and "Traceback" not in error
    import asyncio

    assert asyncio.run(update.startup_notice(terminal)) == ""
    text, level = update.command_text(terminal, "")
    assert level == "error" and "non riuscito" in text


def test_the_start_notice_follows_the_window_setting_and_checks_once_a_day(signer, terminal, monkeypatch):
    import asyncio

    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    # With KIRA_NETWORK=local (every test) the notice never starts.
    assert asyncio.run(update.startup_notice(terminal)) == "" and not update.automatic_checks(terminal)
    monkeypatch.delenv("KIRA_NETWORK")
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        notice = asyncio.run(update.startup_notice(terminal))
        assert newer() in notice and "kira update" in notice and "Kira Terminal" in notice
        assert asyncio.run(update.startup_notice(terminal)) == notice
        assert server.requests.count("/latest") == 1  # the second start used the day's answer
        # A day later it asks again.
        assert update.check(terminal, now=__import__("time").time() + update.CHECK_SECONDS + 1)
        assert server.requests.count("/latest") == 2
        # The version skipped in the window is not announced; /aggiorna still says it.
        preferences = read_preferences(terminal.config)
        write_preferences(terminal.config, {**preferences, "skipped_update_version": newer()})
        assert asyncio.run(update.startup_notice(terminal)) == ""
        text, level = update.command_text(terminal, "")
        assert newer() in text and level == "warning"
        # «spento» turns the window's setting off: no check at the start.
        assert update.command_text(terminal, "spento")[1] == "info"
        assert read_preferences(terminal.config)["check_updates"] is False
        (terminal.state / update.STATE_FILE).unlink()  # no answer of the day to fall back on
        before = server.requests.count("/latest")
        assert asyncio.run(update.startup_notice(terminal)) == ""
        assert server.requests.count("/latest") == before
        assert update.command_text(terminal, "acceso")[1] == "info"
        assert read_preferences(terminal.config)["check_updates"] is True


def test_an_up_to_date_kira_and_a_copy_of_the_sources(terminal, monkeypatch, capsys, tmp_path):
    with ReleaseServer({}, version=__version__) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(paths=terminal) == 0
        assert __version__ in capsys.readouterr().out
        assert update.command_text(terminal, "")[1] == "info"
    monkeypatch.setattr(releases, "install_kind", lambda: ("source", tmp_path))
    assert update.main(paths=terminal) == 0 and "git" in capsys.readouterr().out
    monkeypatch.setattr(releases, "install_kind", lambda: ("other", None))
    assert update.main(paths=terminal) == 1


def test_kira_update_is_a_command_of_both_names(monkeypatch):
    from kira import cli

    called = []
    monkeypatch.setattr(update, "main", lambda: called.append(True) or 0)
    assert cli.main(["update"], entry="terminal") == 0
    assert cli.main(["aggiorna"], entry="desktop") == 0
    assert called == [True, True]


# ------------------------------------------------------------------- «Kira si sta aggiornando»
def test_while_apt_runs_no_client_starts_the_service_again(signer, terminal, monkeypatch, capsys):
    """From the stop to the end of apt: neither a second «kira» (another process) nor the window starts it."""
    import asyncio
    import os
    import subprocess

    from kira.client import ensure_service
    from kira.domain import updating
    from kira.domain.contracts import KiraError
    from kira.terminal import connection as connection_module
    from kira.terminal.connection import start_service

    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    seen: dict[str, object] = {}

    def apt(command):
        seen["active"] = updating.active(terminal)
        # A second «kira», in its own process, as a person would type it in another terminal.
        second = subprocess.run([sys.executable, "-m", "kira", "rpc", "hello"], env=dict(os.environ),
                                capture_output=True, text=True, timeout=60, cwd=terminal.state)
        seen["second"] = (second.returncode, second.stdout + second.stderr)
        # The window's way (ensure_service) and the terminal's way (start_service), in this process.
        for name, start in (("window", ensure_service), ("terminal", start_service)):
            try:
                asyncio.run(start(terminal))
                seen[name] = "started"
            except KiraError as error:
                seen[name] = error.code
        # Installed on Linux, `kira` starts the systemd unit: not while apt runs either.
        with monkeypatch.context() as installed:
            installed.setattr(connection_module, "installed_unit_applies", lambda: True)
            installed.setattr(connection_module.asyncio, "create_subprocess_exec",
                              lambda *argv, **kwargs: pytest.fail(f"started {argv}"))
            try:
                asyncio.run(start_service(terminal))
                seen["unit"] = "started"
            except KiraError as error:
                seen["unit"] = error.code
        return 0

    try:
        with ReleaseServer(files, version=newer()) as server:
            monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
            assert update.main(ask=lambda question: "s", paths=terminal, run=apt, stop=lambda paths: "") == 0
    finally:
        # If this ever fails, the second «kira» may have started a service: it must not outlive the test.
        if terminal.socket.exists():
            subprocess.run([sys.executable, "-m", "kira", "rpc", "service.shutdown", '{"stop_work": true}'],
                           env=dict(os.environ), capture_output=True, timeout=60, cwd=terminal.state)
    assert seen["active"] is True and seen["window"] == seen["terminal"] == seen["unit"] == updating.CODE
    code, output = seen["second"]
    assert code != 0 and updating.CODE in output and "si sta aggiornando" in output
    assert not terminal.socket.exists()  # nobody started a service
    # apt has finished: the mark is gone, also after a failed apt or a refused stop.
    assert not updating.active(terminal) and not (terminal.state / updating.FILE).exists()
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "s", paths=terminal, run=lambda command: 100,
                           stop=lambda paths: "") == 1
        assert not updating.active(terminal)
        assert update.main(ask=lambda question: "s", paths=terminal, run=lambda command: pytest.fail("ran"),
                           stop=lambda paths: "Kira sta lavorando") == 1
        assert not updating.active(terminal)


def test_the_updating_mark_never_stays_behind(tmp_path, monkeypatch):
    import subprocess

    from kira.domain import updating

    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "run")))
    paths.state.mkdir(parents=True)
    updating.begin(paths)
    assert updating.active(paths)
    with pytest.raises(Exception) as refused:
        updating.refuse_while_updating(paths)
    assert getattr(refused.value, "code", "") == updating.CODE
    # Past its time limit.
    assert not updating.active(paths, now=__import__("time").time() + updating.MAX_SECONDS + 1)
    # Held by a process that has ended.
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait(timeout=30)
    updating.begin(paths, ended.pid)
    assert not updating.active(paths) and not (paths.state / updating.FILE).exists()
    # Unreadable or tampered marks count as none.
    (paths.state / updating.FILE).write_text("not json", encoding="utf-8")
    assert not updating.active(paths)
    updating.end(paths)


def test_kira_desktop_with_its_window_open_is_updated_from_the_window(signer, terminal, monkeypatch, capsys):
    monkeypatch.setattr(update, "edition", lambda: DESKTOP)
    files = signed_files(signer, {"kira-desktop_ubuntu24.04_amd64.deb": b"package"})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: pytest.fail("asked"), paths=terminal,
                           run=lambda command: pytest.fail("ran"), stop=lambda paths: pytest.fail("stopped"),
                           windows=lambda paths: 1) == 1
    error = capsys.readouterr().err
    assert "Kira Desktop è aperta" in error and "Impostazioni → Dati locali → Aggiornamenti" in error
    assert "icona vicino all'orologio" in error  # Kira started with the computer shows only its icon
    assert server.requests == []  # nothing downloaded
    # A window that connects after the check: the service refuses the stop, nothing is installed.
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "s", paths=terminal, run=lambda command: pytest.fail("ran"),
                           stop=lambda paths: update.window_open_text(), windows=lambda paths: 0) == 1
    assert "Kira Desktop è aperta" in capsys.readouterr().err


async def test_the_service_refuses_kira_update_while_a_window_is_connected(tmp_path):
    from kira.client import Client
    from kira.domain.contracts import KiraError
    from kira.service.server import Service

    paths = Paths(*(tmp_path / part for part in ("config", "data", "state", "run")))
    service = Service(paths)
    await service.start()
    window, terminal_client, updater = Client(paths), Client(paths), Client(paths)
    try:
        for client in (window, terminal_client, updater):
            await client.connect()
        await window.request("client.identify", {"kind": "window"})
        await terminal_client.request("client.identify", {"kind": "terminal"})
        assert (await updater.request("service.clients"))["clients"] == {"window": 1, "terminal": 1}
        with pytest.raises(KiraError) as refused:
            await updater.request("service.shutdown", {"origin": "update"})
        assert refused.value.code == "WINDOW_OPEN" and not service.stopping.is_set()
        with pytest.raises(KiraError):
            await updater.request("client.identify", {"kind": "browser"})
        # With only terminals connected, the update may stop it.
        await window.close()
        for _ in range(100):
            if (await updater.request("service.clients"))["clients"]["window"] == 0:
                break
            await asyncio.sleep(0.02)
        assert (await updater.request("service.shutdown", {"origin": "update"}))["stopping"] is True
    finally:
        for client in (window, terminal_client, updater):
            await client.close()
        await service.close()


# ------------------------------------------------------------------------------ details
def test_as_root_without_sudo_apt_runs_without_sudo(signer, terminal, monkeypatch, capsys):
    monkeypatch.setattr(update, "as_root", lambda: True)
    monkeypatch.setattr(update.shutil, "which", lambda name: None)  # a container: no sudo
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    ran = []
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "s", paths=terminal, run=lambda command: ran.append(command) or 0,
                           stop=lambda paths: "") == 0
    package = terminal.data / "updates" / f"kira-terminal_{newer()}_ubuntu24.04_amd64.deb"
    assert ran == [["/usr/libexec/kira/install-deb", "terminal", package.name, hashlib.sha256(b"package").hexdigest()]]
    out = capsys.readouterr().out
    assert f"\n  /usr/libexec/kira/install-deb terminal {package.name}" in out and "/usr/bin/sudo" not in out and "password" not in out


def test_sudo_asks_for_the_persons_own_password(signer, terminal, monkeypatch, capsys):
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        update.main(ask=lambda question: "n", paths=terminal, run=lambda command: 0, stop=lambda paths: "")
    out = capsys.readouterr().out
    assert "ti chiede la password del tuo utente" in out and "amministratore" not in out


def test_the_verified_file_is_checked_again_right_before_apt(signer, terminal, monkeypatch, capsys):
    from kira.domain import updating

    updates_folder = terminal.data / "updates"
    updates_folder.mkdir(parents=True, mode=0o755)
    updates_folder.chmod(0o755)
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    package = updates_folder / f"kira-terminal_{newer()}_ubuntu24.04_amd64.deb"

    def tamper(paths):
        package.write_bytes(b"something else")  # while the person was reading the question
        return ""

    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "s", paths=terminal, run=lambda command: pytest.fail("ran"),
                           stop=tamper) == 1
    assert "è cambiato" in capsys.readouterr().err and not updating.active(terminal)
    # The folder of the downloads is private even though it existed, and no partial file stays.
    assert updates_folder.stat().st_mode & 0o777 == 0o700
    assert not list(updates_folder.glob("*.part")) and not list(updates_folder.glob(".*.part"))


def test_two_downloads_never_write_into_the_same_partial_file(signer, terminal, monkeypatch):
    names = []
    real_open = releases.os.open

    def record(path, flags, *args):
        if str(path).endswith(".part"):
            names.append(Path(path).name)
            assert flags & releases.os.O_EXCL and flags & getattr(releases.os, "O_NOFOLLOW", 0) == getattr(
                releases.os, "O_NOFOLLOW", 0)
        return real_open(path, flags, *args)

    monkeypatch.setattr(releases.os, "open", record)
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "n", paths=terminal) == 0
        # A retry rechecks the verified file without fetching the same payload.
        assert update.main(ask=lambda question: "n", paths=terminal) == 0
        assert len(names) == 1
        # Force an actual second transfer to exercise exclusive partial paths.
        target, = (terminal.data / "updates").glob("*.deb")
        target.unlink()
        assert update.main(ask=lambda question: "n", paths=terminal) == 0
    assert len(names) == 2 and names[0] != names[1]


def test_a_release_without_this_editions_file_is_not_announced(signer, terminal, monkeypatch):
    monkeypatch.delenv("KIRA_NETWORK")
    files = signed_files(signer, {"kira-desktop_ubuntu24.04_amd64.deb": b"the other edition"})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert asyncio.run(update.startup_notice(terminal)) == ""
        text, level = update.command_text(terminal, "")
    assert level == "info" and newer() not in text
    # The same release, for Kira Desktop: announced.
    monkeypatch.setattr(update, "edition", lambda: DESKTOP)
    (terminal.state / update.STATE_FILE).unlink()
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert newer() in asyncio.run(update.startup_notice(terminal))


def test_the_edition_filter_alone_never_offers_the_other_editions_file():
    version = newer()
    for system in SYSTEMS:
        for edition, other in ((DESKTOP, "kira-terminal_"), (TERMINAL, "kira-desktop_")):
            # Even if the tables named a file of the other edition, it is left out.
            assert not any(name.startswith(other) for name in asset_names(system, edition, version))
    tables = dict(releases.TERMINAL_ASSETS)
    try:
        releases.TERMINAL_ASSETS["24.04"] = ("kira-desktop_ubuntu24.04_amd64.deb",)
        assert asset_names("24.04", TERMINAL, version) == ()
    finally:
        releases.TERMINAL_ASSETS.clear()
        releases.TERMINAL_ASSETS.update(tables)


def test_leaving_kira_terminal_never_waits_for_a_network_that_does_not_answer(terminal, monkeypatch):
    import time

    monkeypatch.delenv("KIRA_NETWORK")
    monkeypatch.setattr(update, "NOTICE_SECONDS", 0.3)
    release = threading.Event()

    def hanging() -> dict:
        release.wait(30)  # a server that accepted and never answers
        return {}

    monkeypatch.setattr(update, "_quick_release", hanging)
    started = time.monotonic()
    try:
        assert asyncio.run(update.startup_notice(terminal)) == ""
        assert time.monotonic() - started < 5  # asyncio.run did not wait for the check
        # Nor does the exit of the program: the check left behind is a daemon thread.
        behind = [thread for thread in threading.enumerate() if thread.name == "kira-update-notice"]
        assert behind and all(thread.daemon for thread in behind)
    finally:
        release.set()


# ------------------------------------------------------------------- one update at a time
@pytest.fixture
def other_updater():
    """Another updater (a second «kira update», a window), as a process that is still running."""
    import subprocess

    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    yield process
    process.kill()
    process.wait(timeout=30)


def test_an_updater_never_clears_another_updaters_mark(terminal, other_updater):
    """The race of the check (A marks, B marks over it, A ends): B's mark stays until B ends."""
    from kira.domain import updating

    updating.begin(terminal)                       # A, this process
    updating.begin(terminal, other_updater.pid)    # B, still updating
    updating.end(terminal)                         # A has finished
    assert updating.active(terminal), "A cleared the mark of B, which is still updating"
    updating.end(terminal, other_updater.pid)      # B has finished
    assert not updating.active(terminal) and not (terminal.state / updating.FILE).exists()


def test_kira_update_does_nothing_while_another_update_runs(signer, terminal, monkeypatch, capsys, other_updater):
    from kira.domain import updating

    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    updating.begin(terminal, other_updater.pid)
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: pytest.fail("asked"), paths=terminal,
                           run=lambda command: pytest.fail("ran"), stop=lambda paths: pytest.fail("stopped")) == 1
    assert "Kira si sta aggiornando: riprova tra poco." in capsys.readouterr().err
    assert server.requests == []  # nothing checked or downloaded
    mark = json.loads((terminal.state / updating.FILE).read_text(encoding="utf-8"))
    assert mark["pid"] == other_updater.pid and updating.active(terminal)


def test_an_update_that_starts_during_the_question_goes_first(signer, terminal, monkeypatch, capsys, other_updater):
    """Another updater marks the profile while this one waits for its «yes»: nothing is stopped."""
    from kira.domain import updating

    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})

    def yes_while_another_starts(question):
        updating.begin(terminal, other_updater.pid)
        return "s"

    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=yes_while_another_starts, paths=terminal, run=lambda command: pytest.fail("ran"),
                           stop=lambda paths: pytest.fail("stopped")) == 1
    assert "si sta aggiornando" in capsys.readouterr().err
    mark = json.loads((terminal.state / updating.FILE).read_text(encoding="utf-8"))
    assert mark["pid"] == other_updater.pid and updating.active(terminal)


# ------------------------------------------------------------------- the signed checksum
def test_apt_gets_the_file_only_if_it_still_matches_the_signed_checksum(terminal, monkeypatch, capsys):
    """The checksum checked before apt is the signed one, not one read again after the check."""
    from kira.domain import updating

    package = terminal.data / "updates" / f"kira-terminal_{newer()}_ubuntu24.04_amd64.deb"
    signed_digest = hashlib.sha256(b"package").hexdigest()

    def prepared_then_swapped(release, version_id, cache, edition):
        # Verified against the signature, then replaced before the caller reads it again.
        package.parent.mkdir(parents=True, exist_ok=True)
        package.write_bytes(b"something else")
        return releases.Prepared(package, signed_digest)

    with ReleaseServer({}, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        assert update.main(ask=lambda question: "s", paths=terminal, prepare=prepared_then_swapped,
                           run=lambda command: pytest.fail("ran"), stop=lambda paths: "") == 1
    assert "è cambiato" in capsys.readouterr().err and not updating.active(terminal)


# ----------------------------------------------------- the start waits for an update that ends
class _FakeClient:
    """The service's answers once it is reachable: only what Connection.open asks."""

    def __init__(self, paths):
        self._reader_task = asyncio.get_running_loop().create_future()  # never done: connected

    async def connect(self, **kwargs):
        return {"app_version": __version__}

    async def request(self, method, params=None, timeout=45):
        return {"settings": {}}

    async def close(self):
        self._reader_task.cancel()


def test_kira_terminal_waits_for_an_update_that_is_ending(terminal, monkeypatch, other_updater):
    """On Windows the installer reopens Kira while it still holds the mark: the start waits for it."""
    import time

    from kira.domain import updating
    from kira.terminal import connection as connection_module

    tries = []

    async def start_service(paths):
        tries.append(time.monotonic())
        updating.refuse_while_updating(paths)
        return ""

    monkeypatch.setattr(connection_module, "start_service", start_service)
    monkeypatch.setattr(connection_module, "Client", _FakeClient)
    updating.begin(terminal, other_updater.pid)
    threading.Timer(1.0, other_updater.kill).start()  # the installer ends a moment later
    said: list[str] = []

    async def open_it():
        connection = connection_module.Connection(terminal)
        try:
            return await connection.open(wait_update=said.append)
        finally:
            await connection.close()

    started = time.monotonic()
    assert asyncio.run(open_it())["app_version"] == __version__
    assert said == [updating.waiting_message()] and "15" in said[0]
    assert len(tries) >= 2 and time.monotonic() - started < updating.WAIT_SECONDS


def test_the_start_gives_up_after_its_time_with_todays_message(terminal, monkeypatch, capsys, other_updater):
    """Kira Terminal, «kira -p» and «kira rpc»: they wait, then say «riprova tra poco»; nothing starts."""
    import io
    import time

    from kira import cli
    from kira.domain import updating
    from kira.terminal import connection as connection_module
    from kira.terminal.script import run_script

    monkeypatch.setattr(updating, "WAIT_SECONDS", 1.0)
    updating.begin(terminal, other_updater.pid)

    async def open_it():
        connection = connection_module.Connection(terminal)
        try:
            await connection.open(wait_update=said.append)
        finally:
            await connection.close()

    said: list[str] = []
    started = time.monotonic()
    with pytest.raises(connection_module.ServiceProblem, match="riprova tra poco"):
        asyncio.run(open_it())
    assert said == [updating.waiting_message()] and time.monotonic() - started >= 1.0
    # kira -p
    out, err = io.StringIO(), io.StringIO()
    code = asyncio.run(run_script("ciao", as_json=True, allow=False, continue_last=False, model="", out=out, err=err))
    result = json.loads(out.getvalue())
    assert code != 0 and result["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert "riprova tra poco" in result["error"]["message"] and "aspetto che finisca" in err.getvalue()
    # kira rpc
    capsys.readouterr()
    assert cli.main(["rpc", "hello"], entry="terminal") == 1
    error = capsys.readouterr().err
    assert "aspetto che finisca" in error and updating.CODE in error
    assert not terminal.socket.exists()  # nobody started a service
