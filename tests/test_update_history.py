"""Private, bounded installation history for Windows and Ubuntu, with no network."""
import os
from types import SimpleNamespace

import pytest

from kira.domain import update_history as history
from kira.domain.paths import Paths
from kira.terminal import update
from kira.ui import update_receipts
from kira.ui.preferences import read_preferences
from test_updates import answer, flow as flow

FULL = "kira-desktop_windows_amd64_setup.exe"
DIGEST = "d" * 64
DELTA = f"kira-desktop_2.0.0_windows_amd64_v1_example_{DIGEST}.kdelta"
RELEASE = {"version": "2.0.0", "assets": {
    FULL: {"size": 125_000_000, "url": "https://example.invalid/ignore"},
    DELTA: {"size": 18_000_000}}}


@pytest.fixture
def paths(tmp_path):
    return Paths(*(tmp_path / k for k in ("config", "data", "state", "runtime")))


def test_terminal_and_desktop_share_opt_in_and_only_save_sizes(paths, monkeypatch):
    monkeypatch.setattr(update_receipts.releases, "ubuntu_version", lambda: "windows")
    monkeypatch.setattr(update_receipts, "edition", lambda: "desktop")
    update_receipts.record(paths, RELEASE, DIGEST)
    assert not (paths.state / history.FILE).exists()
    assert update.command_text(paths, "cronologia on")[1] == "info"
    assert read_preferences(paths.config)["update_history"] is True
    update_receipts.record(paths, RELEASE, DIGEST)
    text = update.command_text(paths, "history")[0]
    assert "107.00 MB" in text and "18.00 MB" in text and "non confermato" in text
    raw = (paths.state / history.FILE).read_text()
    assert "url" not in raw and DIGEST not in raw and "example" not in raw
    update.command_text(paths, "history off")
    update_receipts.record(paths, RELEASE, "e" * 64)
    assert len(history.read(paths)) == 1


def test_confirm_only_newest_matching_edition_and_packaged_version(paths, monkeypatch):
    for _ in range(25):
        history.handed_off(paths, "1.0.0", "desktop", RELEASE, FULL, "e" * 64)
    assert len(history.read(paths)) == 20
    current = SimpleNamespace(edition="terminal", installed=True)
    monkeypatch.setattr(history, "installation", lambda: current)
    history.confirm_start(paths, "2.0.0")
    current.edition = "desktop"
    history.confirm_start(paths, "1.0.0")
    current.installed = False
    history.confirm_start(paths, "2.0.0")
    assert not history.read(paths)[0]["observed"]
    current.installed = True
    history.confirm_start(paths, "2.0.0")
    first, second, *_ = history.read(paths)
    assert first["observed"] and not second["observed"]
    assert first["size"] == first["full"] and first["kind"] == "full"


def test_invalid_or_unwritable_file_does_not_block_installation(paths):
    paths.state.mkdir()
    path = paths.state / history.FILE
    path.write_text('[{"target":"wrong","kind":[]}]')
    assert history.read(paths) == []
    path.unlink()
    path.mkdir()
    history.handed_off(paths, "1.0.0", "desktop", RELEASE, FULL, DIGEST)
    assert history.read(paths) == [] and list(paths.state.iterdir()) == [path]


def test_an_offer_or_refused_shutdown_is_not_an_installation(flow):
    workspace = flow["workspace"]
    workspace.setUiPreference("update_history", True)
    updates = flow["updates"]
    updates.check()
    updates.install()
    answer(flow["requests"], "database.backup")
    answer(flow["requests"], "service.shutdown", error={"code": "BUSY"})
    assert not history.read(workspace.paths)


def test_desktop_records_only_the_handoff(flow, monkeypatch):
    from kira.ui import updates as controller
    workspace = flow["workspace"]
    workspace.setUiPreference("update_history", True)
    monkeypatch.setattr(controller, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(update_receipts, "edition", lambda: "desktop")
    monkeypatch.setattr(controller.releases, "ubuntu_version", lambda: "windows")
    monkeypatch.setattr(controller.releases, "latest_release", lambda _: RELEASE)
    monkeypatch.setattr(controller.releases, "start_windows_installer", lambda _: os.getpid())
    updates = flow["updates"]
    updates.check()
    updates.install()
    answer(flow["requests"], "database.backup")
    assert not history.read(workspace.paths)
    answer(flow["requests"], "service.shutdown")
    assert flow["exits"] == [0]
    assert len(history.read(workspace.paths)) == 1
    assert "125.00 MB" in updates.historyText() and "2.0.0" in updates.historyText()


def test_terminal_decline_never_writes_a_receipt(paths, tmp_path, monkeypatch):
    from kira.ui import releases
    update.command_text(paths, "history on")
    monkeypatch.setattr(releases, "install_kind", lambda: ("package", tmp_path))
    monkeypatch.setattr(releases, "ubuntu_version", lambda: "windows")
    monkeypatch.setattr(update_receipts, "edition", lambda: "desktop")
    monkeypatch.setattr(update, "edition", lambda: "desktop")
    monkeypatch.setattr(update, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(update, "_say", lambda *args, **kwargs: None)
    package = tmp_path / "synthetic.exe"
    package.write_bytes(b"synthetic")
    for choice, count in (("n", 0), ("y", 1)):
        assert update.main(paths=paths, ask=lambda _: choice, windows=lambda _: 0, fetch=lambda: RELEASE,
                           prepare=lambda *args: (package, releases.file_sha256(package)),
                           start_installer=lambda _: None, stop=lambda _: "") == 0
        assert len(history.read(paths)) == count
