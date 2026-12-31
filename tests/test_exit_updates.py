"""Opt-in Windows updates on an actual exit, with an isolated service and no real installer."""

from types import SimpleNamespace

import pytest

from kira.domain import updating
from kira.ui import releases, updates as module
from kira.ui.preferences import read_preferences, valid_preference
from test_updates import answer, flow as flow, release_server, signed, signer as signer


@pytest.fixture
def ready(flow, monkeypatch):
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(releases, "ubuntu_version", lambda: "windows")
    launched = flow["launched"]
    def launch(package, *, on_exit=False):
        launched.append((package, on_exit))
        return 121
    monkeypatch.setattr(releases, "start_windows_installer", launch)
    updates = flow["updates"]
    shell = flow["workspace"].desktop
    shell.update_before_quit = updates.before_quit
    updates.setPrefetchEnabled(True)
    updates._automatic_check()
    assert updates.supportsExitInstall and not updates.readyOnExit
    updates.setInstallOnExit(True)
    assert updates.readyOnExit
    return flow


def test_exit_is_opt_in_and_disabling_downloads_revokes_consent(ready):
    updates = ready["updates"]
    assert valid_preference("install_on_exit", True)
    assert not valid_preference("install_on_exit", 1)
    assert read_preferences(ready["workspace"].paths.config)["install_on_exit"]
    updates.setPrefetchEnabled(False)
    updates.setPrefetchEnabled(True)
    assert not updates.installOnExit
    updates.setInstallOnExit(True)
    updates.setEnabled(False)
    updates.setEnabled(True)
    assert not updates.installOnExit


def test_exit_checks_again_then_backs_up_before_silent_handoff(ready):
    shell = ready["workspace"].desktop
    shell.requestQuit("menu")
    shell.requestQuit("shortcut")
    requests = ready["requests"]
    assert [r[0] for r in requests] == ["database.backup"]
    assert ready["edition"] == ["desktop", "desktop"]
    answer(requests, "database.backup", {"path": "backup"})
    assert not ready["launched"]
    answer(requests, "service.shutdown")
    assert ready["launched"] == [(ready["package"], True)]
    assert ready["exits"] == [0]
    assert releases.windows_installer_command(ready["package"], 12, on_exit=True) == [
        str(ready["package"]), "/S", "/WAITPID=12"]


@pytest.mark.parametrize("reason", ["later", "skip", "disabled", "installer", "busy", "downloading", "newer"])
def test_normal_quit_when_exit_update_is_not_appropriate(ready, reason, monkeypatch):
    shell = ready["workspace"].desktop
    updates = ready["updates"]
    if reason == "later":
        updates.defer()
        updates._automatic_check()
    elif reason == "skip":
        updates.skip()
    elif reason == "disabled":
        updates.setInstallOnExit(False)
    elif reason == "busy":
        shell._activity = {"queued": 1}
    elif reason == "downloading":
        updates._downloading = True
    elif reason == "newer":
        monkeypatch.setattr(releases, "latest_release", lambda _: {"version": "11.0.0"})
    shell.requestQuit("installer" if reason == "installer" else "tray")
    assert [r[0] for r in ready["requests"]] == ["service.shutdown"]
    assert not ready["launched"] and not ready["held"]


def test_hiding_to_tray_never_starts_installation(ready, monkeypatch):
    workspace = ready["workspace"]
    shell = workspace.desktop
    shell.configure(tray_available=True)
    workspace._preferences.update(close_question_seen=True, close_action="tray")
    hidden = []
    monkeypatch.setattr(shell, "hideWindow", lambda: hidden.append(True))
    shell.windowCloseRequested("close_button")
    assert hidden and not ready["requests"] and not ready["launched"]


@pytest.mark.parametrize("reason", ["timeout", "backup", "revoked", "busy", "changed"])
def test_no_install_after_failure_or_late_reply(ready, reason):
    updates = ready["updates"]
    requests = ready["requests"]
    ready["workspace"].desktop.requestQuit("shortcut")
    if reason == "timeout":
        updates._exit_timeout()
    if reason == "revoked":
        updates.setInstallOnExit(False)
    answer(requests, "database.backup", error={"message": "failed"} if reason == "backup" else None)
    if reason == "busy":
        answer(requests, "service.shutdown", error={"code": "BUSY"})
    if reason == "changed":
        ready["package"].write_bytes(b"changed")
        answer(requests, "service.shutdown")
    assert not ready["launched"] and not ready["exits"]
    assert not updating.active(ready["workspace"].paths)
    assert not ready["held"] or not ready["held"][-1]
    assert sum(r[0] == "database.backup" for r in requests) == 1
    assert updates.state == "failed"


def test_exit_cannot_download_a_missing_or_damaged_payload(tmp_path, signer, monkeypatch):
    payload = b"synthetic release"
    sums, sig = signed(signer, payload)
    with release_server(payload, sums, sig) as client:
        release = releases.latest_release(client)
        package = releases.prepare_package(client, release, "24.04", tmp_path, background=True)
        package.path.write_bytes(b"changed")
        original = releases.download
        def fetch(client, url, limit, *args, **kwargs):
            assert limit == releases.MAX_SMALL_BYTES
            return original(client, url, limit, *args, **kwargs)
        monkeypatch.setattr(releases, "download", fetch)
        for _ in range(2):
            with pytest.raises(releases.UpdateError):
                releases.prepare_package(client, release, "24.04", tmp_path, background=True, cached_only=True)
            package.path.unlink(missing_ok=True)


def test_late_shutdown_reply_cannot_launch_installer(ready):
    updates = ready["updates"]
    requests = ready["requests"]
    ready["workspace"].desktop.requestQuit("menu")
    answer(requests, "database.backup")
    assert updating.active(ready["workspace"].paths)
    updates._exit_timeout()
    answer(requests, "service.shutdown")
    assert not updating.active(ready["workspace"].paths)
    assert not ready["launched"] and ready["held"] == [True, False]


def test_next_launch_reports_version_and_avoids_retry_loop(ready, monkeypatch):
    workspace = ready["workspace"]
    target = ready["updates"].latestVersion
    workspace.desktop.requestQuit("menu")
    answer(ready["requests"], "database.backup")
    answer(ready["requests"], "service.shutdown")
    assert read_preferences(workspace.paths.config)["last_exit_install"] == target
    updating.end(workspace.paths)
    retry = module.Updates(workspace, kind=("package", ready["tmp"]))
    retry._automatic_check()
    assert retry.available and retry.canInstall and not retry.readyOnExit
    assert target in retry.lastExitResult and "Aggiorna ora" in retry.lastExitResult
    monkeypatch.setattr(module, "__version__", target)
    assert "riuscito" in retry.lastExitResult


def test_unwritable_update_marker_falls_back_to_regular_quit(ready, monkeypatch):
    def denied(*args):
        raise PermissionError
    monkeypatch.setattr(updating, "begin", denied)
    ready["workspace"].desktop.requestQuit("tray")
    answer(ready["requests"], "database.backup")
    assert ready["updates"].state == "failed"
    assert ready["held"] == [True, False]
    assert not ready["launched"] and not updating.active(ready["workspace"].paths)
