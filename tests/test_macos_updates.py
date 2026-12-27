"""The macOS preview uses an isolated runtime and has no automatic update channel."""

import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from kira.domain.paths import Paths
from kira.terminal import update
from kira.ui import releases
from kira.ui.feedback import OS_LABELS
from kira.ui.updates import Updates


class Workspace(QObject):
    preferencesChanged = Signal()

    def __init__(self, paths):
        super().__init__()
        self.paths = paths
        self.uiPreferences = {"check_updates": True, "anonymous_telemetry": True}


def unexpected(*args, **kwargs):
    pytest.fail("The preview tried to run an update step")


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    root = tmp_path / "Kira Desktop.app" / "Contents" / "Resources"
    (root / "lib/kira").mkdir(parents=True)
    (root / "launcher.py").write_text("")
    (root / "edition").write_text("desktop")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(releases, "kira", SimpleNamespace(__file__=str(root / "lib/kira/__init__.py")))
    monkeypatch.setattr(releases, "http_client", unexpected)
    monkeypatch.setattr(releases, "ping_telemetry", unexpected)
    monkeypatch.setattr(releases, "prepare_package", unexpected)
    assert releases.install_kind() == ("package", root)
    return Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime")))


def test_macos_platform_never_uses_an_ubuntu_asset(bundle, tmp_path, monkeypatch):
    release = tmp_path / "os-release"
    release.write_text("ID=ubuntu\nVERSION_ID=24.04\n")
    monkeypatch.setenv("WSL_DISTRO_NAME", "ignored")
    assert OS_LABELS[releases.detect_os_platform()] == "macOS"
    for python in ((3, 12), (3, 14)):
        for path in (release, tmp_path / "missing"):
            key = releases.ubuntu_version(path, python=python)
            for edition in ("desktop", "terminal"):
                assert not releases.asset_names(key, edition, "1.0.0")


def test_macos_bundle_never_starts_an_update_or_linux_restart(qapp, bundle, monkeypatch):
    workspace = Workspace(bundle)
    controller = Updates(workspace)
    monkeypatch.setattr(controller, "_run", unexpected)
    monkeypatch.setattr(controller, "_mark_updating", unexpected)
    controller.startAutomaticChecks()
    controller._automatic_check()
    assert not controller._timer.isActive() and controller.state == "idle"
    controller.setEnabled(True)
    assert not controller.enabled and workspace.uiPreferences["check_updates"]
    controller.check()
    assert controller.message and not controller.available
    controller._state = "available"
    assert not controller.canInstall
    controller.install()
    controller.restart()


def test_macos_terminal_ignores_cached_notices_and_skips_downloads(bundle, monkeypatch):
    monkeypatch.setattr(releases, "local_network_only", lambda: False)
    update._write_state(bundle, {"version": "99.0.0", "checked_at": 123.0})
    assert not update.automatic_checks(bundle)
    assert update.check(bundle, now=124.0, fetch=unexpected) == {}
    assert update.check(bundle, force=True, fetch=unexpected) == {}
    assert update.command_text(bundle, "")[1] == "info"
    assert update.main(paths=bundle, fetch=unexpected, stop=unexpected, run=unexpected) == 1


def test_macos_checkout_still_checks_its_branch(qapp, bundle, tmp_path, monkeypatch):
    workspace = Workspace(bundle)
    controller = Updates(workspace, kind=("source", tmp_path))
    monkeypatch.setattr(releases, "source_status", lambda root: {"root": root})
    seen = []
    monkeypatch.setattr(controller, "_run", lambda name, work: seen.append((name, work())))
    controller.check()
    assert controller.enabled and seen == [("check", {"root": tmp_path})]
