"""Kira 0.46: `kira` opens Kira Terminal, `kira-desktop` the window, and the menus have both.

Linux (.deb, both targets) and Windows (the installer's command files, Start menu, uninstaller).
The installed package itself is checked by scripts/installed_smoke.py inside check_deb.
"""

from __future__ import annotations

import importlib.util
import os
import re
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
    # The same entry is in Kira Terminal alone, which has no window.
    assert "window" not in terminal["Comment"] and "finestra" not in terminal["Comment[it]"]


def test_both_linux_packages_install_the_two_commands_and_the_two_menu_entries():
    import runpy

    editions = runpy.run_path(str(ROOT / "scripts/build_deb.py"))["EDITIONS"]
    assert editions["desktop"].commands == (("kira-desktop", ""), ("kira", " --kira-entry=terminal"))
    assert editions["desktop"].menu == ("kira-desktop", "kira-terminal")
    # Kira Terminal alone: `kira` and its menu entry, nothing of the window.
    assert editions["terminal"].commands == (("kira", " --kira-entry=terminal"),)
    assert editions["terminal"].menu == ("kira-terminal",)
    # Both targets place the commands and the entries with the same function.
    builder = (ROOT / "scripts/build_deb.py").read_text()
    assert 'f"packaging/{entry}.desktop": f"usr/share/applications/{entry}.desktop"' in builder
    assert 'noble["place_application"](stage, edition, library, requirements)' in (
        ROOT / "packaging/resolute/build.py").read_text()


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
    install = nsi[nsi.index('Section "-${PRODUCT}"'):nsi.index("Function LaunchKira")]
    assert 'File "${STAGE}/kira.cmd"' in install
    # The window's commands only in Kira Desktop (the Terminal edition has kira alone).
    window = install[install.index('!if "${EDITION}" == "desktop"'):]
    window = window[:window.index("!endif")]
    for name in ("kira-desktop.cmd", "Kira Desktop (Console).cmd"):
        assert f'File "${{STAGE}}/{name}"' in window, name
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
    launch = nsi[nsi.index("Function LaunchKira"):]
    launch = launch[:launch.index("FunctionEnd")]
    terminal, desktop = launch.split("!else")
    for line in nsi.splitlines():
        if line.strip().startswith(("Exec ", "ExecWait ")):
            # Only Kira Terminal alone restarts as Kira Terminal, in its terminal window.
            assert "--kira-entry" not in line or line in terminal, line
    assert "--kira-entry=terminal-window" in terminal and "--kira-entry" not in desktop
    # Updating from 0.45: the shortcuts that exist are kept, so the Start menu gets Kira Terminal too.
    init = nsi[nsi.index("Function .onInit"):nsi.index("Function ReadInstalledVersion")]
    assert '${If} ${FileExists} "${STARTMENU_DIR}\\${START_LINK}"\n      StrCpy $WantStart 1' in init
    assert '!define START_LINK "Kira Desktop.lnk"' in nsi and '!define START_LINK "Kira Terminal.lnk"' in nsi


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


def test_the_start_menus_console_is_called_kira_terminal_and_windows_terminal_gets_its_title(monkeypatch):
    started = []
    monkeypatch.setattr(window.subprocess, "Popen", lambda command, **options: started.append((command, options)))
    monkeypatch.setenv("PATH_DI_PROVA", "resta")
    monkeypatch.delenv(window.TITLE_VARIABLE, raising=False)
    # A console of its own: the variable asks Kira Terminal to name the window.
    monkeypatch.setattr(window, "windows_terminal", lambda: None)
    assert window.open_terminal_window() == 0
    command, options = started.pop()
    assert options["env"][window.TITLE_VARIABLE] == "Kira Terminal" and options["env"]["PATH_DI_PROVA"] == "resta"
    assert options["creationflags"] == 0x00000010 and window.TITLE_VARIABLE not in os.environ
    # Windows Terminal: --title names the tab, the environment is left as it is.
    monkeypatch.setattr(window, "windows_terminal", lambda: "C:\\WindowsApps\\wt.exe")
    assert window.open_terminal_window() == 0
    command, options = started.pop()
    assert command[:4] == ["C:\\WindowsApps\\wt.exe", "new-tab", "--title", "Kira Terminal"] and options["env"] is None


def test_the_title_variable_never_reaches_the_programs_kira_starts():
    environ = {window.TITLE_VARIABLE: "Kira Terminal", "ALTRO": "x"}
    assert window.take_window_title(environ) == "Kira Terminal" and environ == {"ALTRO": "x"}
    environ = {window.TITLE_VARIABLE: "un altro titolo"}
    assert window.take_window_title(environ) is None and environ == {}  # only Kira's own title, and gone
    assert window.take_window_title({}) is None


def test_the_console_title_is_set_only_on_windows(monkeypatch):
    import sys
    import types

    titles = []
    fake = types.SimpleNamespace(windll=types.SimpleNamespace(kernel32=types.SimpleNamespace(
        SetConsoleTitleW=lambda title: titles.append(title) or 1)))
    monkeypatch.setitem(sys.modules, "ctypes", fake)
    monkeypatch.setattr(window.sys, "platform", "linux")
    assert window.set_console_title("Kira Terminal") is False and titles == []
    monkeypatch.setattr(window.sys, "platform", "win32")
    assert window.set_console_title("Kira Terminal") is True and titles == ["Kira Terminal"]
    monkeypatch.setitem(sys.modules, "ctypes", types.SimpleNamespace())  # no windll: nothing breaks
    assert window.set_console_title("Kira Terminal") is False


def test_kira_terminal_names_its_window_only_when_the_start_menu_asked_and_only_interactive(monkeypatch):
    import kira.terminal as terminal
    from kira.terminal import script, start

    titles = []
    monkeypatch.setattr(window, "set_console_title", lambda title: titles.append(title) or True)
    monkeypatch.setattr(start, "main", lambda **options: 0)
    monkeypatch.setattr(script, "main", lambda *arguments, **options: 0)
    monkeypatch.setenv(window.TITLE_VARIABLE, "Kira Terminal")
    assert terminal.main() == 0 and titles == ["Kira Terminal"] and window.TITLE_VARIABLE not in os.environ
    assert terminal.main() == 0 and titles == ["Kira Terminal"]  # from a terminal of one's own: untouched
    monkeypatch.setenv(window.TITLE_VARIABLE, "Kira Terminal")
    assert terminal.main(prompt="ciao") == 0 and titles == ["Kira Terminal"]  # -p never names a window
    assert window.TITLE_VARIABLE not in os.environ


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


def test_windows_terminal_is_never_taken_from_the_current_folder(tmp_path, monkeypatch):
    project = tmp_path / "progetto"
    project.mkdir()
    planted = project / "wt.exe"
    planted.write_bytes(b"")
    planted.chmod(0o755)
    monkeypatch.chdir(project)
    relative = os.pathsep.join([".", "", "progetto", '"."'])
    assert window.windows_terminal({"PATH": relative, "LOCALAPPDATA": str(tmp_path)}) is None
    # The app alias comes first, before any folder of the PATH.
    alias = tmp_path / "Microsoft" / "WindowsApps" / "wt.exe"
    alias.parent.mkdir(parents=True)
    alias.write_bytes(b"")
    elsewhere = tmp_path / "altrove"
    elsewhere.mkdir()
    (elsewhere / "wt.exe").write_bytes(b"")
    environ = {"PATH": os.pathsep.join([".", str(elsewhere)]), "LOCALAPPDATA": str(tmp_path)}
    assert window.windows_terminal(environ) == str(alias)
    # Without the alias, only an absolute folder of the PATH; a relative LOCALAPPDATA counts for nothing.
    alias.unlink()
    assert window.windows_terminal(environ) == str(elsewhere / "wt.exe")
    assert window.windows_terminal({"PATH": ".", "LOCALAPPDATA": "."}) is None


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



# -- Windows: `kira` and `kira-desktop` in the user's PATH ---------------------------------------------
@pytest.fixture(scope="module")
def setup_helper():
    spec = importlib.util.spec_from_file_location("kira_setup_path", ROOT / "packaging/windows/kira_setup.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bin_holds_only_the_two_commands_with_paths_to_the_installation(build_windows, tmp_path):
    build_windows._write_launchers(tmp_path, "", python="runtime\\Scripts\\python.exe")
    assert sorted(path.name for path in (tmp_path / "bin").iterdir()) == ["kira-desktop.cmd", "kira.cmd"]
    assert (tmp_path / "bin" / "kira.cmd").read_bytes() == (
        b'@echo off\r\n"%~dp0..\\runtime\\Scripts\\python.exe" -I "%~dp0..\\launch_kira.pyw" '
        b'--kira-entry=terminal %*\r\n')
    assert (tmp_path / "bin" / "kira-desktop.cmd").read_bytes() == (
        b'@echo off\r\n"%~dp0..\\runtime\\Scripts\\python.exe" -I "%~dp0..\\launch_kira.pyw" %*\r\n')


FOLDER = r"D:\Profili\prova\AppData\Local\Programs\Kira Desktop\bin"
EXPAND = {"%LOCALAPPDATA%": r"D:\Profili\prova\AppData\Local", "%USERPROFILE%": r"D:\Profili\prova"}


def expand(value: str) -> str:
    for name, folder in EXPAND.items():
        value = value.replace(name, folder)
    return value


def test_the_path_gets_the_folder_once_and_keeps_everything_else(setup_helper):
    long = ";".join(f"%USERPROFILE%\\strumenti\\cartella-numero-{index:04d}" for index in range(80))
    assert len(long) > 2048
    added = setup_helper.path_with(long, FOLDER, expand)
    assert added == long + ";" + FOLDER  # whole, variables unexpanded
    assert setup_helper.path_with(added, FOLDER, expand) is None  # already there: unchanged
    for written in (FOLDER.upper() + "\\", f'"{FOLDER}"', r"%LOCALAPPDATA%\Programs\Kira Desktop\bin"):
        assert setup_helper.path_with(f"C:\\uno;{written};D:\\due", FOLDER, expand) is None, written
    assert setup_helper.path_with("", FOLDER, expand) == FOLDER  # an empty PATH
    assert setup_helper.path_with("C:\\uno;", FOLDER, expand) == "C:\\uno;" + FOLDER + ";"  # the «;» stays last


def test_adding_and_then_removing_gives_back_the_same_path(setup_helper):
    windows_default = r"%USERPROFILE%\AppData\Local\Microsoft\WindowsApps;"  # a new user's PATH
    long = ";".join(f"C:\\cartella-{index:04d}" for index in range(300))
    for before in (windows_default, "C:\\uno", "C:\\uno;", "C:\\uno;;", ";", long, long + ";"):
        added = setup_helper.path_with(before, FOLDER, expand)
        assert added.endswith(";") == before.endswith(";"), before[-20:]
        assert setup_helper.path_with(added, FOLDER, expand) is None  # already there
        assert setup_helper.path_without(added, FOLDER, expand) == before, before[-20:]


def test_removing_takes_away_only_that_entry(setup_helper):
    value = r"%USERPROFILE%\bin;;C:\uno;" + FOLDER + r";%LOCALAPPDATA%\x"
    assert setup_helper.path_without(value, FOLDER, expand) == r"%USERPROFILE%\bin;;C:\uno;%LOCALAPPDATA%\x"
    assert setup_helper.path_without(r"C:\uno;D:\due", FOLDER, expand) is None  # not there: unchanged
    assert setup_helper.path_without(FOLDER, FOLDER, expand) == ""
    long = ";".join(f"C:\\cartella-{index:04d}" for index in range(300))
    assert setup_helper.path_without(long + ";" + FOLDER, FOLDER, expand) == long


class FakeRegistry:
    """The few winreg calls the helper makes, over one value."""

    HKEY_CURRENT_USER, KEY_QUERY_VALUE, KEY_SET_VALUE, REG_SZ, REG_EXPAND_SZ, REG_BINARY = 1, 2, 4, 1, 2, 3

    def __init__(self, value=None):
        self.value, self.keys = value, []

    def CreateKeyEx(self, root, key, reserved, access):  # noqa: N802
        self.keys.append(key)
        import contextlib
        return contextlib.nullcontext(self)

    def QueryValueEx(self, handle, name):  # noqa: N802
        if self.value is None:
            raise FileNotFoundError(name)
        return self.value

    def SetValueEx(self, handle, name, reserved, kind, value):  # noqa: N802
        self.value = (value, kind)

    def DeleteValue(self, handle, name):  # noqa: N802
        self.value = None

    @staticmethod
    def ExpandEnvironmentStrings(value):  # noqa: N802
        return expand(value)


def test_the_registry_value_keeps_its_type_and_only_the_users_key_changes(setup_helper, monkeypatch):
    import sys

    registry = FakeRegistry((r"%USERPROFILE%\bin;C:\uno", FakeRegistry.REG_EXPAND_SZ))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    assert setup_helper.update_user_path(FOLDER, True, announce=False) == 0
    assert registry.value == (r"%USERPROFILE%\bin;C:\uno;" + FOLDER, FakeRegistry.REG_EXPAND_SZ)
    assert setup_helper.update_user_path(FOLDER, True, announce=False) == 0  # a second update: once
    assert registry.value[0].count("Kira Desktop") == 1
    assert setup_helper.update_user_path(FOLDER, False, announce=False) == 0
    assert registry.value == (r"%USERPROFILE%\bin;C:\uno", FakeRegistry.REG_EXPAND_SZ)
    assert registry.keys == ["Environment"] * 3
    # Windows' own user PATH ends with «;»: after the uninstall it is the very same value again.
    windows_default = r"%USERPROFILE%\AppData\Local\Microsoft\WindowsApps;"
    registry = FakeRegistry((windows_default, FakeRegistry.REG_EXPAND_SZ))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    setup_helper.update_user_path(FOLDER, True, announce=False)
    assert registry.value == (windows_default + FOLDER + ";", FakeRegistry.REG_EXPAND_SZ)
    setup_helper.update_user_path(FOLDER, False, announce=False)
    assert registry.value == (windows_default, FakeRegistry.REG_EXPAND_SZ)
    # A plain REG_SZ stays REG_SZ; no PATH at all becomes REG_EXPAND_SZ; another type is left alone.
    registry = FakeRegistry(("C:\\uno", FakeRegistry.REG_SZ))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    setup_helper.update_user_path(FOLDER, True, announce=False)
    assert registry.value == ("C:\\uno;" + FOLDER, FakeRegistry.REG_SZ)
    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "winreg", registry)
    setup_helper.update_user_path(FOLDER, True, "Software\\KiraProva", announce=False)
    assert registry.value == (FOLDER, FakeRegistry.REG_EXPAND_SZ) and registry.keys == ["Software\\KiraProva"]
    setup_helper.update_user_path(FOLDER, False, "Software\\KiraProva", announce=False)
    assert registry.value is None  # it had no PATH before
    registry = FakeRegistry((b"\x00", FakeRegistry.REG_BINARY))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    assert setup_helper.update_user_path(FOLDER, True, announce=False) == 3 and registry.value == (b"\x00", 3)


def test_a_folder_with_a_semicolon_or_a_percent_never_reaches_the_path(setup_helper, monkeypatch):
    import sys

    for folder in (r"C:\X;Y\Kira Desktop\bin", r"C:\100%TEMP%\Kira Desktop\bin", r"C:\a%b\bin"):
        with pytest.raises(ValueError):
            setup_helper.path_with(r"C:\uno", folder, expand)
        with pytest.raises(ValueError):
            setup_helper.path_without(r"C:\uno;" + folder, folder, expand)
        registry = FakeRegistry((r"%USERPROFILE%\bin;C:\uno", FakeRegistry.REG_EXPAND_SZ))
        monkeypatch.setitem(sys.modules, "winreg", registry)
        for add in (True, False):
            assert setup_helper.update_user_path(folder, add, announce=False) == 4
        assert registry.value == (r"%USERPROFILE%\bin;C:\uno", FakeRegistry.REG_EXPAND_SZ) and registry.keys == []
        assert setup_helper.main(["path-add", folder, "Software\\KiraProva"]) == 4


def test_the_installer_refuses_a_folder_with_a_semicolon_or_a_percent():
    nsi = NSI.read_text(encoding="utf-8")
    # The wizard keeps Next disabled and says why, on the folder page itself.
    verify = nsi[nsi.index("Function .onVerifyInstDir"):]
    verify = verify[:verify.index("FunctionEnd")]
    assert "Call UnsafePathCharacter" in verify and "Abort" in verify
    assert 'SendMessage $1 ${WM_SETTEXT} 0 "STR:$(ErrorPathCharacters)"' in verify
    assert 'SendMessage $1 ${WM_SETTEXT} 0 "STR:$(DirectoryTop)"' in verify
    assert '!define MUI_DIRECTORYPAGE_TEXT_TOP "$(DirectoryTop)"' in nsi
    check = nsi[nsi.index("Function UnsafePathCharacter"):]
    check = check[:check.index("FunctionEnd")]
    assert '${StrStr} $1 $INSTDIR ";"' in check and '${StrStr} $1 $INSTDIR "%"' in check
    # A silent new installation with /D= stops before it changes anything (an update stays where it is).
    install = nsi[nsi.index('Section "-${PRODUCT}"'):]
    install = install[:install.index("Call WaitForKira")]
    assert ('Call UnsafePathCharacter\n  Pop $0\n  ${If} $0 != ""\n  ${AndIf} $Existing != 1\n'
            '    StrCpy $0 "$(ErrorPathCharacters)"\n    Call Fail') in install
    for language in ("ITALIAN", "ENGLISH"):
        for name in ("ErrorPathCharacters", "DirectoryTop"):
            assert f"LangString {name} ${{LANG_{language}}} " in nsi


def test_the_installer_adds_bin_to_the_path_and_the_uninstaller_takes_it_away():
    nsi = NSI.read_text(encoding="utf-8")
    assert '!define ENVIRONMENT_KEY "Environment"' in nsi
    install = nsi[nsi.index('Section "-${PRODUCT}"'):nsi.index("Function LaunchKira")]
    assert ('SetOutPath "$INSTDIR\\bin"\n  File "${STAGE}/bin/kira.cmd"\n!if "${EDITION}" == "desktop"\n'
            '  File "${STAGE}/bin/kira-desktop.cmd"\n!endif') in install
    add = ('ExecWait \'"$INSTDIR\\runtime\\Scripts\\pythonw.exe" -I "$INSTDIR\\app\\kira_setup.py" path-add '
           '"$INSTDIR\\bin" "${ENVIRONMENT_KEY}"\' $0')
    assert install.count(add) == 1 and install.index("Call SwapFolders") < install.index(add)
    uninstall = nsi[nsi.index('Section "Uninstall"'):]
    remove = add.replace("path-add", "path-remove")
    assert uninstall.count(remove) == 1
    assert uninstall.index(remove) < uninstall.index('RMDir /r "$INSTDIR\\runtime"')
    assert 'RMDir "$INSTDIR\\bin"' in uninstall and "RMDir /r \"$INSTDIR\\bin\"" not in uninstall
    # The PATH is never read or written by NSIS itself (its strings stop at 1024 characters).
    assert not re.search(r"(Read|Write)Reg(Expand)?Str[^\n]*Environment", nsi)
    assert "EnVar::" not in nsi and "HKLM" not in nsi


def test_the_window_suggests_its_own_command_for_spotlight():
    # `kira` is Kira Terminal now: the window's texts suggest `kira-desktop --spotlight`.
    files = [*(ROOT / "src/kira/ui").rglob("*.py"), *(ROOT / "src/kira/ui").rglob("*.qml"),
             *(ROOT / "src/kira/ui/translations").rglob("*.json")]
    assert [path.name for path in files if re.search(r"\bkira --spotlight", path.read_text(encoding="utf-8"))] == []
    assert "kira-desktop --spotlight" in (ROOT / "src/kira/ui/ambient_controller.py").read_text(encoding="utf-8")
