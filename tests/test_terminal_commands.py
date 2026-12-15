"""Kira 0.46: `kira` opens Kira Terminal, `kira-desktop` the window, and the menus have both.

Linux (.deb, both targets) and Windows (the installer's command files, Start menu, uninstaller).
The installed package itself is checked by scripts/installed_smoke.py inside check_deb.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

from kira import cli
from kira.terminal import window

ROOT = Path(__file__).resolve().parents[1]
NSI = ROOT / "packaging/windows/kira-desktop.nsi"


@pytest.fixture(scope="module")
def build_windows():
    spec = importlib.util.spec_from_file_location("kira_build_windows_commands", ROOT / "scripts/build_windows.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def desktop_entry(name: str) -> dict[str, str]:
    lines = (ROOT / "packaging" / f"{name}.desktop").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


# -- Linux ----------------------------------------------------------------------------------------
def test_the_linux_menu_has_the_window_and_kira_terminal_with_the_same_icon():
    application, terminal = desktop_entry("kira-desktop"), desktop_entry("kira-terminal")
    assert (application["Exec"], application["Terminal"]) == ("kira-desktop", "false")  # always the window
    assert (terminal["Name"], terminal["Exec"], terminal["Terminal"]) == ("Kira Terminal", "kira", "true")
    assert terminal["Icon"] == application["Icon"] == "kira-desktop"
    assert terminal["Type"] == "Application" and "Comment[it]" in terminal


@pytest.mark.parametrize("builder", ["scripts/build_deb.py", "packaging/resolute/build.py"])
def test_both_linux_packages_install_the_two_commands_and_the_two_menu_entries(builder):
    source = (ROOT / builder).read_text()
    assert '("kira-desktop", ""), ("kira", " --kira-entry=terminal")' in source
    for name in ("kira-desktop", "kira-terminal"):
        assert f'"packaging/{name}.desktop": "usr/share/applications/{name}.desktop"' in source


def test_the_package_checks_follow_the_menu_entry():
    check = (ROOT / "scripts/check_deb.py").read_text()
    assert '"/usr/share/applications/kira-terminal.desktop",' in check  # installed
    assert "assert not Path('/usr/share/applications/kira-terminal.desktop').exists()" in check  # removed
    smoke = (ROOT / "scripts/installed_smoke.py").read_text()
    assert 'report["commands"] = verify_commands()' in smoke
    assert '"kira": f"Kira Terminal {__version__}", "kira-desktop": f"Kira Desktop {__version__}"' in smoke


# -- Windows: command files, Start menu, uninstaller ------------------------------------------------
def test_kira_cmd_is_kira_terminal_and_kira_desktop_cmd_the_window(build_windows, tmp_path):
    build_windows._write_launchers(tmp_path, "", python="runtime\\Scripts\\python.exe")
    assert (tmp_path / "kira.cmd").read_bytes() == (
        b'@echo off\r\n"%~dp0runtime\\Scripts\\python.exe" -I "%~dp0launch_kira.pyw" --kira-entry=terminal %*\r\n')
    # What `kira.cmd` was up to 0.45: the window, with every subcommand.
    assert (tmp_path / "kira-desktop.cmd").read_bytes() == (
        b'@echo off\r\n"%~dp0runtime\\Scripts\\python.exe" -I "%~dp0launch_kira.pyw" %*\r\n')
    assert "--kira-entry" not in (tmp_path / "Kira Desktop (Console).cmd").read_text()


def test_the_installer_places_both_commands_and_the_uninstaller_removes_both():
    nsi = NSI.read_text(encoding="utf-8")
    install = nsi[nsi.index('Section "-Kira Desktop"'):nsi.index("Function LaunchKira")]
    for name in ("kira.cmd", "kira-desktop.cmd", "Kira Desktop (Console).cmd"):
        assert f'File "${{STAGE}}/{name}"' in install, name  # next to each other, as before
    uninstall = nsi[nsi.index('Section "Uninstall"'):]
    for name in ("kira.cmd", "kira-desktop.cmd", "Kira Desktop (Console).cmd"):
        assert f'Delete "$INSTDIR\\{name}"' in uninstall, name
    assert 'Delete "${STARTMENU_DIR}\\Kira Terminal.lnk"' in uninstall


def test_kira_terminal_is_in_the_start_menu_with_the_apps_icon_and_every_other_shortcut_opens_the_window():
    nsi = NSI.read_text(encoding="utf-8")
    shortcuts = nsi[nsi.index("Function WriteShortcuts"):nsi.index("Function WriteRegistry")]
    chosen = shortcuts[shortcuts.index("${If} $WantStart == 1"):]
    chosen = chosen[:chosen.index("${EndIf}")]
    with_start, without_start = chosen.split("${Else}")
    assert '!insertmacro KiraTerminalShortcut "${STARTMENU_DIR}\\Kira Terminal.lnk"' in with_start
    assert 'Delete "${STARTMENU_DIR}\\Kira Terminal.lnk"' in without_start
    macro = nsi[nsi.index("!macro KiraTerminalShortcut"):]
    macro = macro[:macro.index("!macroend")]
    assert '"$INSTDIR\\runtime\\Scripts\\KiraDesktop.exe"' in macro  # windowless: no console of its own
    assert "--kira-entry=terminal-window" in macro and '"$INSTDIR\\kira.ico"' in macro
    assert "$(TerminalComment)" in macro and nsi.count("LangString TerminalComment") == 2
    # Desktop, Start menu, taskbar pin, start with the computer and the update's restart: the window.
    window_macro = nsi[nsi.index("!macro KiraShortcut"):]
    window_macro = window_macro[:window_macro.index("!macroend")]
    assert "--kira-entry" not in window_macro
    for line in nsi.splitlines():
        if line.strip().startswith(("Exec ", "ExecWait ")):
            assert "--kira-entry" not in line, line
    # Updating from 0.45: the shortcuts that exist are kept, so the Start menu gets Kira Terminal too.
    init = nsi[nsi.index("Function .onInit"):nsi.index("Function ReadInstalledVersion")]
    assert '${If} ${FileExists} "${STARTMENU_DIR}\\Kira Desktop.lnk"\n      StrCpy $WantStart 1' in init


# -- Windows: the Start menu entry opens a terminal ----------------------------------------------------
def test_kira_terminal_opens_in_windows_terminal_where_there_is_one(tmp_path):
    kira = ["C:\\Kira\\runtime\\Scripts\\python.exe", "-I", "C:\\Kira\\launch_kira.pyw", "--kira-entry=terminal"]
    command, flags = window.window_command(kira, "D:\\Profili\\prova", "C:\\WindowsApps\\wt.exe")
    assert command == ["C:\\WindowsApps\\wt.exe", "new-tab", "--title", "Kira Terminal", "-d", "D:\\Profili\\prova",
                       *kira] and flags == 0
    # Otherwise a console of its own.
    command, flags = window.window_command(kira, "D:\\Profili\\prova", None)
    assert command == kira and flags == 0x00000010
    # «;» would start a second wt command.
    command, _ = window.window_command([r"C:\a;b\python.exe"], r"D:\Profili\prova", "wt.exe")
    assert command[-1] == r"C:\a\;b\python.exe"


def test_kira_terminal_runs_with_the_console_python_next_to_the_windowless_one(tmp_path):
    scripts = tmp_path / "runtime" / "Scripts"
    scripts.mkdir(parents=True)
    for name in ("KiraDesktop.exe", "python.exe"):
        (scripts / name).write_bytes(b"")
    launcher = tmp_path / "launch_kira.pyw"
    launcher.write_text("")
    assert window.kira_terminal_command(str(scripts / "KiraDesktop.exe"), str(launcher)) == [
        str(scripts / "python.exe"), "-I", str(launcher), "--kira-entry=terminal"]
    # From a copy of the source (no launcher): the module, never the folder it starts in.
    assert window.kira_terminal_command(str(scripts / "KiraDesktop.exe"), "") == [
        str(scripts / "python.exe"), "-P", "-m", "kira.cli", "--kira-entry=terminal"]


def test_windows_terminal_is_found_on_the_path_or_as_the_apps_alias(tmp_path):
    assert window.windows_terminal({"PATH": str(tmp_path), "LOCALAPPDATA": str(tmp_path)}) is None
    alias = tmp_path / "Microsoft" / "WindowsApps" / "wt.exe"
    alias.parent.mkdir(parents=True)
    alias.write_bytes(b"")
    assert window.windows_terminal({"PATH": "", "LOCALAPPDATA": str(tmp_path)}) == str(alias)


def test_the_start_menu_entry_starts_a_terminal_and_returns(monkeypatch, tmp_path):
    started = []

    def popen(command, **options):
        started.append((command, options))
        if command[0] == "wt.exe" and fail_wt:
            raise OSError("Windows Terminal could not start")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(cli.sys, "platform", "win32")
    monkeypatch.setattr(window.subprocess, "Popen", popen)
    monkeypatch.setattr(window, "windows_terminal", lambda: "wt.exe")
    monkeypatch.setattr(window.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr("kira.terminal.main", lambda **options: pytest.fail("Kira Terminal ran in the menu's process"))
    fail_wt = False
    assert cli.main(["--kira-entry=terminal-window"]) == 0
    (command, options), = started
    assert command[:2] == ["wt.exe", "new-tab"] and command[-1] == "--kira-entry=terminal"
    assert options["cwd"] == str(tmp_path) and options["close_fds"] is True
    # Windows Terminal there but failing: the console.
    started.clear()
    fail_wt = True
    assert cli.main(["--kira-entry=terminal-window"]) == 0
    assert started[0][0][0] == "wt.exe" and started[1][0][0] != "wt.exe" and len(started) == 2
    assert started[1][1]["creationflags"] == 0x00000010 and started[1][0][-1] == "--kira-entry=terminal"


def test_elsewhere_the_menu_entry_is_kira_terminal_itself(monkeypatch):
    calls = []
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setattr("kira.terminal.main", lambda **options: calls.append(options) or 0)
    assert cli.main(["--kira-entry=terminal-window"]) == 0
    assert calls == [{"continue_last": False, "prompt": None, "as_json": False, "allow": False, "model": ""}]

