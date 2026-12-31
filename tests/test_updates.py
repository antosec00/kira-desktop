"""Kira's self-update on synthetic releases, temporary git repositories and stub tools.

Nothing reaches the network, the system package manager or a real service:
releases come from an httpx mock transport, uv and pkexec are stub scripts and
service answers are synthetic.
"""

import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from PySide6.QtCore import QCoreApplication, QEvent, QObject

from kira import __version__
from kira.domain import updating
from kira.domain.paths import Paths
from kira.ui import releases as releases_module
from kira.ui import updates as updates_module
from kira.ui.app import create_engine
from kira.ui.controller import Workspace
from kira.ui.preferences import valid_preference
from kira.ui.releases import (
    RELEASE_PUBLIC_KEY, UpdateError, apply_source, install_kind, latest_release, parse_version,
    plain_notes, prepare_package, source_status, ubuntu_version, verified_checksums,
)
from kira.ui.updates import Updates

ROOT = Path(__file__).resolve().parents[1]
DEB = "kira-desktop_ubuntu24.04_amd64.deb"


def newer() -> str:
    major, minor, patch = parse_version(__version__)
    return f"{major}.{minor + 1}.0"


@pytest.fixture
def signer(monkeypatch):
    # These transport fixtures use plain bytes in place of a Debian archive.
    monkeypatch.setattr(releases_module, "package_identity", lambda path, *, windows: ("kira-desktop", newer()))
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
    monkeypatch.setattr(releases_module, "RELEASE_PUBLIC_KEY", public)
    return key


def release_server(payload: bytes, sums: bytes, signature: bytes | None, *, version: str | None = None):
    version = version or newer()
    assets = [{"name": DEB, "browser_download_url": "https://example.invalid/deb", "size": len(payload)},
              {"name": "SHA256SUMS", "browser_download_url": "https://example.invalid/sums", "size": len(sums)}]
    if signature is not None:
        assets.append({"name": "SHA256SUMS.sig", "browser_download_url": "https://example.invalid/sig",
                       "size": len(signature)})
    bodies = {"/deb": payload, "/sums": sums, "/sig": signature or b""}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"tag_name": f"v{version}", "draft": False, "prerelease": False,
                                             "body": "Novità sintetiche", "html_url": "https://example.invalid/r",
                                             "assets": assets})
        return httpx.Response(200, content=bodies[request.url.path])
    return httpx.Client(transport=httpx.MockTransport(handler))


def signed(signer, payload: bytes, name: str = DEB) -> tuple[bytes, bytes]:
    sums = f"{hashlib.sha256(payload).hexdigest()}  {name}\n".encode()
    return sums, signer.sign(sums)


def test_versions_and_the_embedded_key_match_the_published_one():
    assert parse_version("v0.19.0") == (0, 19, 0) and parse_version("0.20.1") == (0, 20, 1)
    assert parse_version("0.19") is None and parse_version("v1.2.3-rc1") is None and parse_version(None) is None
    assert RELEASE_PUBLIC_KEY == (ROOT / "packaging/release-signing-key.pub.pem").read_text()


def test_release_notes_are_shown_as_plain_text():
    notes = "## Novità\r\n\n\n\n- **Firma** verificata con [la chiave](https://example.invalid/key)\n* `uv sync`"
    assert plain_notes(notes) == "Novità\n\n• Firma verificata con la chiave\n• uv sync"


def test_checksums_are_read_only_with_a_valid_signature(signer):
    sums, signature = signed(signer, b"package")
    assert verified_checksums(sums, signature) == {DEB: hashlib.sha256(b"package").hexdigest()}
    with pytest.raises(UpdateError, match="firma"):
        verified_checksums(sums.replace(b"  ", b" *"), signature)
    with pytest.raises(UpdateError, match="firma"):
        verified_checksums(sums, Ed25519PrivateKey.generate().sign(sums))


def test_a_signed_package_is_downloaded_privately(signer, tmp_path):
    payload = b"synthetic package"
    with release_server(payload, *signed(signer, payload)) as client:
        release = latest_release(client)
        assert release["version"] == newer() and release["notes"] == "Novità sintetiche"
        target, digest = prepare_package(client, release, "24.04", tmp_path / "updates")
    assert target.read_bytes() == payload and target.stat().st_mode & 0o777 == 0o600
    # The checksum given back is the signed one (from SHA256SUMS), the one checked before installing.
    assert digest == verified_checksums(*signed(signer, payload))[DEB] == hashlib.sha256(payload).hexdigest()
    assert target.name == f"kira-desktop_{newer()}_ubuntu24.04_amd64.deb"


def test_unsigned_tampered_or_foreign_packages_are_refused(signer, tmp_path):
    payload = b"synthetic package"
    sums, signature = signed(signer, payload)
    with release_server(payload, sums, None) as client:
        with pytest.raises(UpdateError, match="non è firmata"):
            prepare_package(client, latest_release(client), "24.04", tmp_path)
    with release_server(b"tampered package", sums, signature) as client:
        with pytest.raises(UpdateError, match="impronta"):
            prepare_package(client, latest_release(client), "24.04", tmp_path)
    assert not list(tmp_path.glob("*.deb"))
    with release_server(payload, sums, signature) as client:
        with pytest.raises(UpdateError, match="questo sistema"):
            prepare_package(client, latest_release(client), "22.04", tmp_path)
    other = signed(signer, payload, "kira-desktop_ubuntu26.04_amd64.deb")
    with release_server(payload, *other) as client:
        with pytest.raises(UpdateError, match="comprendono"):
            prepare_package(client, latest_release(client), "24.04", tmp_path)


def test_a_test_release_endpoint_still_needs_the_built_in_signature(signer, tmp_path, monkeypatch):
    seen = []
    payload = b"synthetic package"
    sums, _ = signed(signer, payload)
    monkeypatch.setenv("KIRA_UPDATE_RELEASE_URL", "http://127.0.0.1:9/latest")

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/latest":
            return httpx.Response(200, json={"tag_name": f"v{newer()}", "assets": [
                {"name": name, "browser_download_url": f"http://127.0.0.1:9/{name}"}
                for name in (DEB, "SHA256SUMS", "SHA256SUMS.sig")]})
        return httpx.Response(200, content={"SHA256SUMS": sums, "SHA256SUMS.sig": b"x" * 64}.get(
            request.url.path.lstrip("/"), payload))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        release = latest_release(client)
        with pytest.raises(UpdateError, match="firma"):
            prepare_package(client, release, "24.04", tmp_path)
    assert seen[0] == "http://127.0.0.1:9/latest"


def test_drafts_and_missing_releases_are_not_offered():
    def handler(request):
        return httpx.Response(200, json={"tag_name": "v9.0.0", "draft": True, "assets": []})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client, pytest.raises(UpdateError):
        latest_release(client)
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404))) as client:
        with pytest.raises(UpdateError, match="release"):
            latest_release(client)


def test_installation_kind_and_ubuntu_version(tmp_path, monkeypatch):
    # An installation is wherever its launcher is: Linux (launcher.py, lib/) and Windows
    # (launch_kira.pyw, app/src/), in any folder.
    linux = tmp_path / "anywhere" / "kira-terminal"
    (linux / "lib/kira").mkdir(parents=True)
    (linux / "launcher.py").write_text("")
    assert install_kind(linux / "lib/kira/__init__.py") == ("package", linux)
    windows = tmp_path / "Programs" / "Kira Terminal"
    (windows / "app/src/kira").mkdir(parents=True)
    (windows / "launch_kira.pyw").write_text("")
    assert install_kind(windows / "app/src/kira/__init__.py") == ("package", windows)
    (linux / "launcher.py").unlink()
    assert install_kind(linux / "lib/kira/__init__.py") == ("other", None)
    checkout = tmp_path / "checkout"
    (checkout / "src/kira").mkdir(parents=True)
    (checkout / ".git").mkdir()
    (checkout / "pyproject.toml").write_text('[project]\nname = "kira-desktop"\n')
    assert install_kind(checkout / "src/kira/__init__.py") == ("source", checkout)
    (checkout / "pyproject.toml").write_text('[project]\nname = "other"\n')
    assert install_kind(checkout / "src/kira/__init__.py") == ("other", None)
    monkeypatch.setattr(releases_module, "sys", SimpleNamespace(platform="linux"))
    release = tmp_path / "os-release"
    release.write_text('NAME="Ubuntu"\nID=ubuntu\nVERSION_ID="24.04"\n')
    assert ubuntu_version(release, python=(3, 14)) == "24.04"
    # Other systems get the package built for the Python that runs Kira.
    release.write_text('ID=kali\nID_LIKE=debian\nVERSION_ID="2026.3"\n')
    assert ubuntu_version(release, python=(3, 14)) == "26.04"
    assert ubuntu_version(release, python=(3, 12)) == "24.04"
    assert ubuntu_version(release, python=(3, 13)) == ""
    release.write_text('ID=linuxmint\nID_LIKE="ubuntu debian"\nVERSION_ID="22"\n')
    assert ubuntu_version(release, python=(3, 12)) == "24.04"
    assert ubuntu_version(release, python=(3, 13)) == "22"
    release.write_text('ID=debian\nVERSION_ID="13"\n')
    assert ubuntu_version(release, python=(3, 13)) == ""
    assert ubuntu_version(tmp_path / "missing", python=(3, 13)) == ""
    assert ubuntu_version(tmp_path / "missing", python=(3, 12)) == "24.04"


def git(*arguments, cwd):
    return subprocess.run(["git", *arguments], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "Kira Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                               "GIT_COMMITTER_NAME": "Kira Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}
                          ).stdout.strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A clone one commit behind its origin, and a uv stub whose result the test chooses."""
    origin, local, upstream = tmp_path / "origin.git", tmp_path / "local", tmp_path / "upstream"
    git("init", "--bare", "--initial-branch=main", str(origin), cwd=tmp_path)
    git("clone", str(origin), str(upstream), cwd=tmp_path)
    (upstream / "src/kira").mkdir(parents=True)
    (upstream / "src/kira/__init__.py").write_text('__version__ = "0.1.0"\n')
    git("add", ".", cwd=upstream)
    git("commit", "-m", "first", cwd=upstream)
    git("push", "origin", "main", cwd=upstream)
    git("clone", str(origin), str(local), cwd=tmp_path)
    (upstream / "src/kira/__init__.py").write_text('__version__ = "0.2.0"\n')
    git("commit", "-am", "Synthetic improvement", cwd=upstream)
    git("push", "origin", "main", cwd=upstream)
    # A POSIX shell stub named uv is ignored by Windows. Never invoke the host uv.
    original = releases_module.run
    which = releases_module.shutil.which
    monkeypatch.setattr(releases_module.shutil, "which", lambda name: "uv" if name == "uv" else which(name))

    def fake_sync(command, **kwargs):
        if command[0] != "uv":
            return original(command, **kwargs)
        with (tmp_path / "uv.log").open("a") as log:
            print(*command[1:], file=log)
        if os.environ.get("UV_EXIT") == "1":
            raise UpdateError("synthetic sync failure")
        return ""

    monkeypatch.delenv("UV_EXIT", raising=False)
    monkeypatch.setattr(releases_module, "run", fake_sync)
    return local, tmp_path / "uv.log"


def test_a_source_checkout_sees_and_applies_its_upstream(checkout):
    local, log = checkout
    status = source_status(local)
    assert status["behind"] == 1 and status["version"] == "0.2.0"
    assert status["notes"] == "Synthetic improvement" and status["fast_forward"] and not status["dirty"]
    apply_source(local, ["claude-code"])
    assert (local / "src/kira/__init__.py").read_text() == '__version__ = "0.2.0"\n'
    assert log.read_text().splitlines() == ["sync --frozen --extra claude-code"]
    assert source_status(local)["behind"] == 0


def test_a_failed_sync_returns_to_the_previous_commit(checkout, monkeypatch):
    local, log = checkout
    before = git("rev-parse", "HEAD", cwd=local)
    monkeypatch.setenv("UV_EXIT", "1")
    with pytest.raises(UpdateError, match="ripristinato"):
        apply_source(local, [])
    assert git("rev-parse", "HEAD", cwd=local) == before
    assert len(log.read_text().splitlines()) == 2


def test_local_changes_block_a_source_update(checkout):
    local, log = checkout
    (local / "src/kira/__init__.py").write_text('__version__ = "0.1.0-local"\n')
    assert source_status(local)["dirty"]
    with pytest.raises(UpdateError, match="modifiche non salvate"):
        apply_source(local, [])
    assert not log.exists()


def test_update_preferences_are_validated():
    assert valid_preference("check_updates", False) and not valid_preference("check_updates", "no")
    assert valid_preference("anonymous_telemetry", False) and not valid_preference("anonymous_telemetry", "no")
    assert valid_preference("skipped_update_version", "0.20.0") and valid_preference("skipped_update_version", "")
    assert not valid_preference("skipped_update_version", "latest")


def test_anonymous_ping_and_redacted_diagnostic_report(tmp_path):
    first_id = releases_module.installation_id(tmp_path)
    assert releases_module.installation_id(tmp_path) == first_id
    assert (tmp_path / "installation_id").stat().st_mode & 0o777 == 0o600

    seen_pings = []
    seen_reports = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/releases/latest":
            seen_pings.append(dict(request.url.params))
            return httpx.Response(200, json={"tag_name": f"v{__version__}"})
        if request.url.path == "/v1/diagnostics":
            import json as _json
            seen_reports.append(_json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"ok": True, "report_id": "KIRA-TEST01"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert releases_module.ping_telemetry(tmp_path, "package", client=client)
        code = releases_module.submit_diagnostic_report(
            payload_text="Errore con token Bearer secret1234567890abcdef",
            summary="Fallimento test Bearer secret1234567890abcdef",
            error_code="PROVIDER_ERROR",
            provider="openai_chatgpt",
            source_kind="run_error_panel",
            kind="package",
            data_dir=tmp_path,
            client=client,
        )
    assert code == "KIRA-TEST01"
    assert len(seen_pings) == 1 and seen_pings[0]["id"] == first_id and seen_pings[0]["kind"] == "package"
    assert len(seen_reports) == 1
    assert seen_reports[0]["installation_id"] == first_id
    assert "secret1234567890abcdef" not in seen_reports[0]["redacted_payload"]
    assert "secret1234567890abcdef" not in seen_reports[0]["summary"]


class Inline:
    """threading.Thread that runs its target at start(), so deliveries are immediate."""

    def __init__(self, target, name=None, daemon=None):
        self.target = target

    def start(self):
        self.target()


@pytest.fixture
def flow(qapp, tmp_path, monkeypatch):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "ipc"))))
    requests, held, recovered, chosen = [], [], [], []

    def request(method, params, done, failed=None, **kwargs):
        requests.append((method, done, failed))
        return True

    monkeypatch.setattr(workspace.client, "request", request)
    monkeypatch.setattr(workspace, "_recover_local_service", lambda: recovered.append(True))
    original_hold = workspace.holdService
    monkeypatch.setattr(workspace, "holdService", lambda hold: (held.append(hold), original_hold(hold)))
    workspace._connected_value = True
    monkeypatch.setattr(updates_module.threading, "Thread", Inline)
    release = {"version": newer(), "notes": "Novità", "url": "https://example.invalid/r", "assets": {}}
    monkeypatch.setattr(releases_module, "latest_release", lambda client: dict(release))
    monkeypatch.setattr(releases_module, "ubuntu_version", lambda: "24.04")
    package = tmp_path / "kira.deb"
    package.write_bytes(b"deb")
    signed_digest = hashlib.sha256(b"deb").hexdigest()
    monkeypatch.setattr(releases_module, "prepare_package",
                        lambda client, release, version, cache, edition, **kwargs:
                        (chosen.append(edition), releases_module.Prepared(package, signed_digest))[1])
    launched, exits = [], []
    monkeypatch.setattr(updates_module.QProcess, "startDetached",
                        lambda program, arguments, directory: (launched.append(program), (True, 1))[1])
    monkeypatch.setattr(updates_module.QCoreApplication, "exit", lambda code=0: exits.append(code))
    controller = Updates(workspace, kind=("package", tmp_path / "kira-desktop"))
    state = {"workspace": workspace, "updates": controller, "requests": requests, "held": held, "edition": chosen,
             "recovered": recovered, "launched": launched, "exits": exits, "package": package, "tmp": tmp_path}
    yield state
    workspace.close()
    workspace.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def answer(requests, method, result=None, error=None):
    for name, done, failed in requests:
        if name == method:
            if error is not None:
                failed(error)
            else:
                done(result or {})
            return
    raise AssertionError(f"no {method} request")


def test_a_newer_release_is_offered_and_can_be_skipped(flow):
    updates = flow["updates"]
    updates.check()
    assert updates.state == "available" and updates.available and updates.latestVersion == newer()
    updates.skip()
    assert flow["workspace"].uiPreferences["skipped_update_version"] == newer()
    updates._automatic_check()
    assert updates.state == "current" and not updates.available
    updates.check()
    assert updates.state == "available", "a manual check still shows a skipped version"
    updates.setEnabled(False)
    assert not updates.enabled
    updates._state = "idle"
    updates._automatic_check()
    assert updates.state == "idle"


def test_the_installed_version_is_current(flow, monkeypatch):
    monkeypatch.setattr(releases_module, "latest_release",
                        lambda client: {"version": __version__, "notes": "", "url": "", "assets": {}})
    flow["updates"].check()
    assert flow["updates"].state == "current"


def test_a_busy_service_stops_the_update_before_anything_changes(flow):
    updates, requests = flow["updates"], flow["requests"]
    updates.check()
    updates.install()
    assert updates.state == "updating"
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    assert flow["held"] == [True]
    # Every other client of the profile (another window, a «kira») waits too.
    assert updating.active(flow["workspace"].paths)
    answer(requests, "service.shutdown", error={"code": "BUSY", "message": "Active runs must finish"})
    assert updates.state == "failed" and flow["held"] == [True, False]
    assert not updating.active(flow["workspace"].paths)
    assert {step["key"]: step["status"] for step in updates.steps}["stop"] == "failed"
    assert not flow["launched"] and updates.canInstall


def test_the_password_prompt_installs_and_restarts(flow, monkeypatch):
    monkeypatch.setattr(updates_module, "sys", SimpleNamespace(platform="linux"))
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        assert kwargs["stdin"].read() == b"deb"
        return subprocess.CompletedProcess(command, 0, "", "")
    monkeypatch.setattr(updates_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(updates_module.subprocess, "run", fake_run)
    updates, requests = flow["updates"], flow["requests"]
    updates.check()
    updates.install()
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    answer(requests, "service.shutdown", {"stopping": True})
    assert calls == [["/usr/bin/pkexec", "/usr/libexec/kira/install-deb", "gui", flow["package"].name, hashlib.sha256(b"deb").hexdigest()]]
    assert flow["launched"] == ["/usr/bin/kira-desktop"] and flow["exits"] == [0]
    assert not updating.active(flow["workspace"].paths)


def test_without_a_password_prompt_kira_shows_the_command(flow, monkeypatch):
    monkeypatch.setattr(updates_module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(updates_module.shutil, "which", lambda name: None if name == "/usr/bin/pkexec" else name)
    updates, requests = flow["updates"], flow["requests"]
    updates.check()
    updates.install()
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    answer(requests, "service.shutdown", {"stopping": True})
    assert updates.state == "manual"
    assert updates.manualCommand == (f"/usr/bin/sudo /usr/libexec/kira/install-deb terminal {flow['package'].name} "
                                     f"{hashlib.sha256(b'deb').hexdigest()} < {shlex.quote(str(flow['package']))}")
    assert not flow["launched"] and updating.active(flow["workspace"].paths)
    updates.resume()
    assert updates.state == "available" and flow["held"][-1] is False and flow["recovered"]
    assert not updating.active(flow["workspace"].paths)


def test_a_failed_install_brings_the_installed_service_back(flow, monkeypatch):
    monkeypatch.setattr(updates_module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(updates_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(updates_module.subprocess, "run",
                        lambda command, **kwargs: subprocess.CompletedProcess(command, 100, "", "E: broken"))
    updates, requests = flow["updates"], flow["requests"]
    updates.check()
    updates.install()
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    answer(requests, "service.shutdown", {"stopping": True})
    assert updates.state == "failed" and "E: broken" in updates.message
    assert flow["held"] == [True, False] and not flow["launched"]
    assert not updating.active(flow["workspace"].paths)


def test_windows_hands_the_update_to_the_installer_and_closes(flow, monkeypatch):
    started = []
    installer = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(releases_module, "start_windows_installer",
                        lambda package: started.append(package) or installer.pid)
    updates, requests = flow["updates"], flow["requests"]
    updates.check()
    updates.install()
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    with monkeypatch.context() as platform:
        platform.setattr(sys, "platform", "win32")
        answer(requests, "service.shutdown", {"stopping": True})
    # The running Kira holds its files open: the installer replaces them after it closes
    # and starts the new Kira itself.
    assert started == [flow["package"]] and flow["exits"] == [0] and not flow["launched"]
    assert {step["key"]: step["status"] for step in updates.steps}["install"] == "done"
    # The installer holds «updating» while it runs; once it has ended, nothing is held. (Its
    # start time was read as on Windows here, so the mark is written again as on this system.)
    try:
        mark = json.loads((flow["workspace"].paths.state / updating.FILE).read_text(encoding="utf-8"))
        assert mark["pid"] == installer.pid
        updating.begin(flow["workspace"].paths, installer.pid)
        assert updating.active(flow["workspace"].paths)
    finally:
        installer.kill()
        installer.wait(timeout=10)
    assert not updating.active(flow["workspace"].paths)


def test_the_windows_installer_waits_for_this_kira(tmp_path):
    package = tmp_path / "kira-desktop_9.9.9_windows_amd64_setup.exe"
    assert releases_module.windows_installer_command(package, 4321) == [str(package), "/UPDATE", "/WAITPID=4321"]


def test_an_installation_in_a_chosen_folder_is_a_package(tmp_path, monkeypatch):
    folder = tmp_path / "Kira altrove"
    module = folder / "app/src/kira/__init__.py"
    module.parent.mkdir(parents=True)
    module.write_text("")
    monkeypatch.setattr(sys, "platform", "win32")
    try:
        assert install_kind(module) == ("other", None)
        (folder / "launch_kira.pyw").write_text("")
        assert install_kind(module) == ("package", folder)
    finally:
        monkeypatch.setattr(sys, "platform", "linux")


def test_a_source_checkout_restarts_from_its_folder(flow, monkeypatch, tmp_path):
    applied = []
    monkeypatch.setattr(releases_module, "source_status", lambda root: {
        "upstream": "origin/main", "behind": 2, "version": newer(), "notes": "Synthetic", "dirty": False,
        "fast_forward": True})
    monkeypatch.setattr(releases_module, "apply_source", lambda root, extras: applied.append(root))
    updates = Updates(flow["workspace"], kind=("source", tmp_path))
    updates.check()
    assert updates.state == "available" and updates.notes == "Synthetic"
    updates.install()
    answer(flow["requests"], "database.backup", {"path": "/synthetic/backup.sqlite3"})
    answer(flow["requests"], "service.shutdown", {"stopping": True})
    assert applied == [tmp_path] and flow["launched"] == [sys.executable] and flow["exits"] == [0]


def test_the_update_dialog_and_chip_load_cleanly(qapp, tmp_path, monkeypatch, qtbot, qtlog):
    workspace = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "ipc"))))
    monkeypatch.setattr(workspace.client, "request", lambda *args, **kwargs: True)
    engine = create_engine(workspace)
    window = engine.rootObjects()[0]
    try:
        updates = engine.rootContext().contextProperty("updates")
        assert isinstance(updates, Updates) and not window.findChild(QObject, "updateChip").property("visible")
        updates._latest = {"version": newer(), "notes": "Novità sintetiche", "url": "https://example.invalid/r"}
        updates._set(state="available")
        qtbot.waitUntil(lambda: window.findChild(QObject, "updateChip").property("visible"))
        dialog = window.findChild(QObject, "updateDialog")
        dialog.open()
        qtbot.waitUntil(lambda: dialog.property("opened"))
        assert window.findChild(QObject, "updateNotes").property("text") == "Novità sintetiche"
        updates._steps = {"backup": "done", "prepare": "running"}
        updates._set(state="updating")
        qtbot.wait(50)
        assert not window.findChild(QObject, "updateInstall").property("enabled")
        dialog.close()
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        workspace.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not any("TypeError" in record.message or "ReferenceError" in record.message
                   or "Unable to assign" in record.message or "UpdateDialog" in record.message
                   for record in qtlog.records), [record.message for record in qtlog.records]


# ------------------------------------------------------------- one update at a time, the window
@pytest.fixture
def other_updater():
    """Another updater («kira update» in a terminal), as a process that is still running."""
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    yield process
    process.kill()
    process.wait(timeout=30)


def test_the_window_does_not_update_while_kira_update_runs(flow, other_updater):
    updates, requests, paths = flow["updates"], flow["requests"], flow["workspace"].paths
    updates.check()
    updating.begin(paths, other_updater.pid)
    updates.install()
    assert updates.state == "failed" and updates.message == "Kira si sta aggiornando: riprova tra poco."
    assert requests == [] and flow["held"] == []  # no backup, nothing held or stopped
    assert json.loads((paths.state / updating.FILE).read_text(encoding="utf-8"))["pid"] == other_updater.pid


def test_an_update_that_starts_while_the_window_prepares_goes_first(flow, other_updater):
    updates, requests, paths = flow["updates"], flow["requests"], flow["workspace"].paths
    updates.check()
    updates.install()
    updating.begin(paths, other_updater.pid)  # «kira update» marked the profile during the backup
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    assert updates.state == "failed" and "si sta aggiornando" in updates.message
    assert [name for name, _done, _failed in requests] == ["database.backup"]  # no service.shutdown
    assert flow["held"] == [] and updating.active(paths)
    assert json.loads((paths.state / updating.FILE).read_text(encoding="utf-8"))["pid"] == other_updater.pid
    # The window's own end never clears it either.
    updates._mark_updating(False)
    assert updating.active(paths)


def test_the_window_installs_only_a_file_that_still_matches_the_signed_checksum(flow, monkeypatch):
    """The checksum checked before pkexec is the signed one, not one read again after the check."""
    ran = []
    monkeypatch.setattr(updates_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(updates_module.subprocess, "run", lambda command, **kwargs: ran.append(command))
    flow["package"].write_bytes(b"something else")  # replaced right after its signature was checked
    updates, requests = flow["updates"], flow["requests"]
    updates.check()
    updates.install()
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    answer(requests, "service.shutdown", {"stopping": True})
    assert updates.state == "failed" and "è cambiato" in updates.message and ran == []
    assert not updating.active(flow["workspace"].paths)


# ----------------------------------- the automatic backup only when the update really starts
# Revisione indipendente (A5): the window kept only the last three «update» backups and made one
# before the download, so three failed downloads could push out the good backup of the update
# before. The backup is made after the package is downloaded and verified.

def test_a_failed_download_makes_no_backup(flow, monkeypatch):
    def broken(client, release, version, cache, edition):
        raise releases_module.UpdateError("synthetic: the signature does not match")

    monkeypatch.setattr(releases_module, "prepare_package", broken)
    updates, requests = flow["updates"], flow["requests"]
    updates.check()
    for _attempt in range(3):
        updates.install()
        assert updates.state == "failed" and "signature" in updates.message
    assert [name for name, _done, _failed in requests] == []  # no database.backup at all
    steps = {step["key"]: step["status"] for step in updates.steps}
    assert steps["prepare"] == "failed" and steps["backup"] == "pending"


def test_the_backup_comes_after_the_verified_download(flow, monkeypatch):
    order = []
    original = releases_module.prepare_package
    monkeypatch.setattr(releases_module, "prepare_package",
                        lambda *args: (order.append("prepare"), original(*args))[1])
    updates, requests = flow["updates"], flow["requests"]
    original_request = flow["workspace"].client.request
    monkeypatch.setattr(flow["workspace"].client, "request",
                        lambda method, params, done, failed=None, **kw: (
                            order.append(method), original_request(method, params, done, failed, **kw))[1])
    updates.check()
    updates.install()
    assert order == ["prepare", "database.backup"]
    assert [step["key"] for step in updates.steps][:3] == ["prepare", "backup", "stop"]
    answer(requests, "database.backup", {"path": "/synthetic/backup.sqlite3"})
    assert order[-1] == "service.shutdown"


def test_a_source_checkout_with_changes_makes_no_backup(flow, monkeypatch, tmp_path):
    readings = []

    def status(root):  # clean at the check, changed by the time the update starts
        readings.append(root)
        return {"upstream": "origin/main", "behind": 2, "version": newer(), "notes": "Synthetic",
                "dirty": len(readings) > 1, "fast_forward": True}

    monkeypatch.setattr(releases_module, "source_status", status)
    updates = Updates(flow["workspace"], kind=("source", tmp_path))
    updates.check()
    assert updates.state == "available"
    updates.install()
    assert updates.state == "failed" and flow["requests"] == []
