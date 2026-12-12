"""«Avvia Kira all'accensione»: the command for each installation, and the entry, never the real registry."""

from __future__ import annotations

import sys

import pytest

from kira.ui.autostart import (
    BACKGROUND,
    Autostart,
    LinuxAutostartFile,
    WindowsRunKey,
    launch_command,
)


class FakeStore:
    def __init__(self, value: str | None = None) -> None:
        self.value = value
        self.writes: list[list[str]] = []

    def read(self):
        return self.value

    def write(self, command):
        self.writes.append(list(command))
        self.value = " ".join(command)

    def delete(self):
        self.value = None


def installed(root, layout="runtime"):
    (root / layout / "Scripts").mkdir(parents=True)
    (root / layout / "Scripts" / "KiraDesktop.exe").write_bytes(b"")
    (root / "launch_kira.pyw").write_text("")
    return root


def test_the_windows_installer_starts_its_own_launcher_hidden(tmp_path):
    root = installed(tmp_path / "Kira Desktop")
    command = launch_command(platform="win32", environ={}, kind=("package", root))
    assert command == [str(root / "runtime" / "Scripts" / "KiraDesktop.exe"), "-I",
                       str(root / "launch_kira.pyw"), BACKGROUND]
    older = installed(tmp_path / "Older", "venv")
    assert launch_command(platform="win32", environ={}, kind=("package", older))[0].endswith(
        "KiraDesktop.exe")


def test_the_deb_package_starts_its_command_hidden(tmp_path):
    binary = tmp_path / "kira-desktop"
    binary.write_text("#!/bin/sh\n")
    assert launch_command(platform="linux", environ={}, kind=("package", tmp_path),
                          deb_command=str(binary)) == [str(binary), BACKGROUND]
    assert launch_command(platform="linux", environ={}, kind=("package", tmp_path),
                          deb_command=str(tmp_path / "missing")) is None


def test_no_entry_for_a_source_checkout_or_a_separate_profile(tmp_path):
    root = installed(tmp_path / "Kira Desktop")
    assert launch_command(platform="win32", environ={}, kind=("source", tmp_path)) is None
    assert launch_command(platform="win32", environ={"KIRA_HOME": str(tmp_path)}, kind=("package", root)) is None
    assert launch_command(platform="darwin", environ={}, kind=("package", root)) is None
    assert not Autostart(None, FakeStore()).available


def test_the_linux_entry_is_a_desktop_file_in_the_autostart_folder(tmp_path):
    entry = LinuxAutostartFile({"XDG_CONFIG_HOME": str(tmp_path / "config")})
    assert entry.path == tmp_path / "config" / "autostart" / "kira-desktop.desktop"
    assert entry.read() is None
    entry.write(["/usr/bin/kira-desktop", BACKGROUND])
    text = entry.path.read_text(encoding="utf-8")
    assert "Exec=/usr/bin/kira-desktop --background\n" in text and "Type=Application" in text
    assert entry.read() == "/usr/bin/kira-desktop --background"
    # Turned off from the system's own settings.
    entry.path.write_text(text + "Hidden=true\n", encoding="utf-8")
    assert entry.read() is None
    entry.delete()
    entry.delete()
    assert not entry.path.exists()
    assert LinuxAutostartFile({"XDG_CONFIG_HOME": "relative"}, home=tmp_path).path == \
        tmp_path / ".config" / "autostart" / "kira-desktop.desktop"


def test_turning_it_on_and_off_and_following_a_moved_installation():
    store = FakeStore()
    autostart = Autostart(["C:\\Kira\\KiraDesktop.exe", "-I", "C:\\Kira\\launch_kira.pyw", BACKGROUND], store,
                          platform="win32")
    assert autostart.available and not autostart.enabled()
    assert autostart.set_enabled(True) and autostart.enabled()
    assert autostart.set_enabled(False) and not autostart.enabled()
    autostart.refresh()
    assert store.writes == [autostart.command]  # off stays off
    store.value = '"D:\\Old\\KiraDesktop.exe" -I "D:\\Old\\launch_kira.pyw" --background'
    autostart.refresh()
    assert store.writes[-1] == autostart.command and len(store.writes) == 2


def test_a_failing_store_is_reported_not_raised():
    class Broken(FakeStore):
        def write(self, command):
            raise PermissionError("denied")

    assert not Autostart(["/usr/bin/kira-desktop", BACKGROUND], Broken(), platform="linux").set_enabled(True)


@pytest.mark.skipif(sys.platform == "win32", reason="Away from Windows the Run key must never be touched")
def test_the_run_key_does_nothing_away_from_windows():
    key = WindowsRunKey()
    assert key.read() is None
    key.delete()
    with pytest.raises(OSError):
        key.write(["kira"])


def test_the_settings_row_only_with_an_icon_and_an_installed_kira(qapp, tmp_path, monkeypatch):
    from kira.domain.paths import Paths
    from kira.ui.controller import Workspace

    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "home"))
    workspace = Workspace(Paths.from_env())
    shell = workspace.desktop
    store = FakeStore()
    shell.configure(tray_available=False, autostart=Autostart(["/usr/bin/kira-desktop", BACKGROUND], store))
    assert not shell.autostartAvailable and not shell.autostartEnabled
    shell.setAutostart(True)
    assert store.value is None
    shell.configure(tray_available=True)
    assert shell.autostartAvailable and not shell.autostartEnabled
    shell.setAutostart(True)
    assert shell.autostartEnabled and store.value == "/usr/bin/kira-desktop --background"
    shell.setAutostart(False)
    assert not shell.autostartEnabled and store.value is None
    shell.configure(tray_available=True, autostart=Autostart(None, FakeStore()))
    assert not shell.autostartAvailable
