"""Updates from the terminal, without Qt: the file of each edition, its signature, ``kira update``.

Releases come from a scripted HTTP server on 127.0.0.1 (KIRA_UPDATE_RELEASE_URL), signed with
a key made for the test; apt, sudo and the installer are never run.
"""

from __future__ import annotations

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
            "kira-terminal_ubuntu26.04_amd64.deb", f"kira-terminal_{version}_windows_amd64_setup.exe"]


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
        (TERMINAL, "windows"): f"kira-terminal_{version}_windows_amd64_setup.exe",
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
    # The Terminal installer for Windows is also accepted without its version, like the Desktop one.
    plain = {"version": version, "assets": {"kira-terminal_windows_amd64_setup.exe": {}}}
    assert release_asset(plain, "windows", TERMINAL) == "kira-terminal_windows_amd64_setup.exe"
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
        assert f"sudo apt install --no-remove {package}" in out and "annullato" in out
        # Yes: the service stops first, then the exact command shown runs.
        code = update.main(ask=lambda question: "s", paths=terminal, run=lambda command: ran.append(command) or 0,
                           stop=lambda paths: stopped.append(paths) or "")
    assert code == 0 and stopped == [terminal]
    assert ran == [["sudo", "apt", "install", "--no-remove", str(package)]]
    assert "/files/kira-desktop_ubuntu24.04_amd64.deb" not in server.requests
    assert "aggiornata" in capsys.readouterr().out


def test_kira_update_without_a_terminal_or_sudo_only_shows_the_commands(signer, terminal, monkeypatch, capsys):
    files = signed_files(signer, {"kira-terminal_ubuntu24.04_amd64.deb": b"package"})
    with ReleaseServer(files, version=newer()) as server:
        monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", server.url)
        monkeypatch.setattr(update, "interactive", lambda: False)
        assert update.main(paths=terminal, run=lambda command: pytest.fail("ran"),
                           stop=lambda paths: pytest.fail("stopped")) == 0
        assert "sudo apt install --no-remove" in capsys.readouterr().out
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
    name = f"kira-terminal_{newer()}_windows_amd64_setup.exe"
    files = signed_files(signer, {name: b"installer", "kira-desktop_windows_amd64_setup.exe": b"other"})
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
