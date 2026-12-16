"""The Windows installer: a guided NSIS installer that downloads nothing and runs no shell.

These tests read the installer project (packaging/windows) and the build script;
they fail if a download, PowerShell, a script language other than Kira's own
Python or a .vbs launcher comes back, or if the uninstaller, the privacy page or
another page of the wizard goes missing.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import re
import shutil
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NSI = ROOT / "packaging/windows/kira-desktop.nsi"
HELPER = ROOT / "packaging/windows/kira_setup.py"
FORBIDDEN = ("powershell", "invoke-expression", "invoke-restmethod", "invoke-webrequest",
             "executionpolicy", "bypass", "downloadstring", "downloadfile", "webclient",
             "httpclient", "webrequest", "bitsadmin", "certutil", "cmd.exe", "cscript", "wscript",
             "mshta", "rundll32", "regsvr32", "msiexec", "urllib", "httpx", "socket", "import requests")
# NSIS plugins that download, run hidden programs or install anything.
FORBIDDEN_PLUGINS = ("nsisdl", "inetc", "inetload", "nsexec", "execdos", "execcmd", "nsis7z", "nsunzip")


@pytest.fixture(scope="module")
def build_windows():
    spec = importlib.util.spec_from_file_location("kira_build_windows_bootstrap",
                                                  ROOT / "scripts/build_windows.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def nsi() -> str:
    return NSI.read_text(encoding="utf-8")


def code_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith(";")]


@pytest.fixture
def installed_sources(build_windows, tmp_path):
    """What the installer places and runs besides Kira itself."""
    build_windows._write_launchers(tmp_path, "", python="runtime\\Scripts\\python.exe")
    sources = {"kira-desktop.nsi": NSI.read_text(encoding="utf-8"), "kira_setup.py": HELPER.read_text()}
    for path in sorted(tmp_path.iterdir()):
        if path.is_file():
            sources[path.name] = path.read_text(encoding="utf-8", errors="replace")
    return sources


def test_wizard_has_every_page_in_order(nsi):
    pages = [line for line in code_lines(nsi)
             if line.startswith(("!insertmacro MUI_PAGE_", "!insertmacro MUI_UNPAGE_", "Page ", "UninstPage "))]
    assert pages == [
        "!insertmacro MUI_PAGE_WELCOME",
        '!insertmacro MUI_PAGE_LICENSE "$(LicenseFile)"',
        "Page custom PrivacyPage PrivacyLeave",
        "!insertmacro MUI_PAGE_DIRECTORY",
        "Page custom OptionsPage OptionsLeave",
        "!insertmacro MUI_PAGE_INSTFILES",
        "!insertmacro MUI_PAGE_FINISH",
        "UninstPage custom un.DataPage un.DataLeave",
        "!insertmacro MUI_UNPAGE_INSTFILES",
        "!insertmacro MUI_UNPAGE_FINISH",
    ]
    assert "!define MUI_FINISHPAGE_RUN\n" in nsi and "MUI_FINISHPAGE_RUN_FUNCTION LaunchKira" in nsi
    # The wizard speaks Italian and English, English for any other Windows language.
    languages = re.findall(r'!insertmacro MUI_LANGUAGE "(\w+)"', nsi)
    assert languages == ["English", "Italian"]
    for name in set(re.findall(r"LangString (\w+) \$\{LANG_", nsi)):
        assert len(re.findall(rf"LangString {name} \$\{{LANG_(ITALIAN|ENGLISH)\}}", nsi)) == 2, name


def test_per_user_installation_without_administrator_rights(nsi):
    assert "RequestExecutionLevel user" in nsi
    assert "Target amd64-unicode" in nsi
    assert '!define DEFAULT_INSTDIR "$LOCALAPPDATA\\Programs\\${PRODUCT}"' in nsi
    assert '!define PRODUCT "Kira Desktop"' in nsi and '!define PRODUCT "Kira Terminal"' in nsi
    assert "HKLM" not in nsi and "SetShellVarContext all" not in nsi and "$PROGRAMFILES" not in nsi


def test_privacy_page_offers_the_installation_count_and_records_the_choice(nsi):
    page = nsi[nsi.index("Function PrivacyPage"):nsi.index("Function PrivacyLeave")]
    assert "${NSD_CreateCheckbox}" in page and "$(PrivacyCheckbox)" in page
    assert "${NSD_SetState} $PrivacyCheck $TelemetryState" in page
    assert "${NSD_CreateLink}" in page and "OpenPrivacyPolicy" in page
    # Checked unless Kira's settings already say otherwise.
    choice = nsi[nsi.index("Function ReadTelemetryChoice"):nsi.index("Function PrivacyPage")]
    assert "StrCpy $TelemetryState ${BST_CHECKED}" in choice
    assert '\'"anonymous_telemetry": false\'' in choice
    for language in ("ITALIAN", "ENGLISH"):
        text = re.search(rf'LangString PrivacyText \$\{{LANG_{language}\}} "([^"]+)"', nsi)[1]
        assert "$\\r$\\n" in text
    assert "Invia il conteggio delle installazioni" in nsi
    assert "Impostazioni → Dati locali → Aggiornamenti" in nsi
    # The checkbox becomes Kira's anonymous_telemetry setting.
    assert 'configure "$INSTDIR\\app\\src"$1' in nsi and 'StrCpy $1 " --telemetry $TelemetryArg"' in nsi


def test_the_installer_helper_writes_the_privacy_choice_into_kira_settings(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("kira_setup_helper", HELPER)
    assert spec and spec.loader
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "profile"))
    monkeypatch.setattr(helper, "prepare_catalog", lambda: None)
    from kira.domain.paths import Paths
    from kira.ui.preferences import read_preferences

    source = str(ROOT / "src")
    assert helper.main(["configure", source, "--telemetry", "off"]) == 0
    config = Paths.from_env().config
    assert read_preferences(config)["anonymous_telemetry"] is False
    # Without a choice (silent update) the setting stays as it is.
    assert helper.main(["configure", source]) == 0
    assert read_preferences(config)["anonymous_telemetry"] is False
    assert helper.main(["configure", source, "--telemetry", "on"]) == 0
    assert read_preferences(config)["anonymous_telemetry"] is True
    assert helper.main(["configure", source, "--telemetry", "maybe"]) == 2
    assert helper.main(["unknown", source]) == 2


def test_uninstaller_is_registered_and_keeps_user_data_unless_asked(nsi):
    assert 'WriteUninstaller "$INSTDIR\\${UNINSTALLER}"' in nsi
    registry = nsi[nsi.index("Function WriteRegistry"):nsi.index("Section \"-${PRODUCT}\"")]
    for value in ("DisplayName", "DisplayVersion", "Publisher", "DisplayIcon", "InstallLocation",
                  "UninstallString", "QuietUninstallString", "EstimatedSize"):
        assert f'"${{UNINSTALL_KEY}}" "{value}"' in registry, value
    assert '!define PUBLISHER "Kira Desktop"' in nsi
    assert '"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\${EDITION_KEY}"' in nsi
    assert '!define EDITION_KEY "KiraDesktop"' in nsi and '!define EDITION_KEY "KiraTerminal"' in nsi
    page = nsi[nsi.index("Function un.DataPage"):nsi.index("Function un.DataLeave")]
    # "Keep my data" is the default; deleting needs a choice (or /PURGE when silent).
    assert "${NSD_CreateFirstRadioButton}" in page and "$(UnKeep)" in page and "$(UnPurge)" in page
    assert "${NSD_Check} $KeepRadio" in page.split("${Else}")[1]
    section = nsi[nsi.index('Section "Uninstall"'):]
    assert "Call un.StopKira" in section and "Call un.EnsureClosed" in section
    assert section.count('RMDir /r "${DATA_DIR}"') == 1
    assert '${If} $PurgeData == 1\n    RMDir /r "${DATA_DIR}"' in section
    # Only an empty installation folder is removed.
    assert 'RMDir "$INSTDIR"' in section and 'RMDir /r "$INSTDIR"\n' not in section
    for shortcut in ('Delete "${DESKTOP_DIR}\\Kira Desktop.lnk"', 'Delete "${STARTMENU_DIR}\\Kira Desktop.lnk"'):
        assert shortcut in section
    assert 'DeleteRegKey HKCU "${UNINSTALL_KEY}"' in section


def test_installer_runs_no_shell_no_download_and_no_vbs(installed_sources, nsi):
    assert {"kira-desktop.nsi", "kira_setup.py", "launch_kira.pyw", "kira.cmd",
            "kira-desktop.cmd"} <= set(installed_sources)
    assert "Kira Desktop.vbs" not in installed_sources
    for name, text in installed_sources.items():
        lowered = text.lower()
        for word in FORBIDDEN:
            if name == "launch_kira.pyw" and word == "socket":
                continue
            assert word not in lowered, (name, word)
        assert not re.search(r"\biex\b|\birm\b|\biwr\b", lowered), name
    lines = code_lines(nsi)
    # A plugin call starts a line (the strings after System::Call name Windows functions).
    plugins = {match[1].lower() for line in lines if (match := re.match(r"(\w+)::\w+", line))}
    assert plugins <= {"system", "nsdialogs"}, plugins
    assert not any(plugin in nsi.lower() for plugin in FORBIDDEN_PLUGINS)
    # The only web addresses: the privacy policy opened on request, in the installer's language and at
    # the paragraph about the installation count, and the uninstall entry's links.
    assert set(re.findall(r"https?://[^\s\"']+", nsi)) == {
        "https://kiradesktop.com/privacy#conteggio-installazioni",
        "https://kiradesktop.com/en/privacy#installation-count", "https://kiradesktop.com"}
    assert [line for line in lines if line.startswith("ExecShell")] == ['ExecShell "open" "$(PrivacyUrl)"']
    # Everything started is inside the package: Kira's own Python and Kira itself. The one
    # exception is the other edition's own uninstaller, when this edition replaces it.
    other = "ExecWait '\"$OtherDir\\${OTHER_UNINSTALLER}\" /S _?=$OtherDir' $1"
    assert lines.count(other) == 1
    for line in lines:
        if line.startswith(("Exec ", "ExecWait ")) and line != other:
            assert re.match(r"Exec(Wait)? '\"(\$INSTDIR\\runtime\\Scripts\\(pythonw|KiraDesktop)\.exe|\$1)\" -I ", line), line
    # A .vbs of an earlier installer is only ever deleted.
    for line in lines:
        if ".vbs" in line.lower():
            assert line.startswith("Delete "), line


def test_python_and_libraries_come_from_the_package(nsi, build_windows):
    section = nsi[nsi.index('Section "-${PRODUCT}"'):nsi.index("Function LaunchKira")]
    assert 'File /r "${STAGE}/runtime/*"' in section and 'File /r "${STAGE}/app/*"' in section
    # The private Python ignores user site-packages and other environments.
    assert "include-system-site-packages = false" in section
    assert "uv.exe\"" not in section.replace('File "${STAGE}/tools/uv.exe"', "")
    assert re.fullmatch(r"3\.12\.\d+", build_windows.WINDOWS_PYTHON)
    command = build_windows.wheel_install_command(Path("req.txt"), Path("site"))
    for flag in ("--require-hashes", "--no-deps", "--target"):
        assert flag in command
    assert command[command.index("--only-binary") + 1] == ":all:"
    assert command[command.index("--python-platform") + 1] == "x86_64-pc-windows-msvc"


def test_update_replaces_program_and_libraries_and_keeps_the_rest(nsi):
    swap = nsi[nsi.index("Function SwapFolders"):nsi.index("!macro KiraShortcut")]
    # New runtime and app are unpacked aside, the old ones moved away, then replaced.
    assert swap.index('Rename "$INSTDIR\\runtime" "$INSTDIR\\runtime.old"') < swap.index(
        'Rename "$INSTDIR\\runtime.new" "$INSTDIR\\runtime"')
    assert 'RMDir /r "$INSTDIR\\runtime.old"' in swap and "Call Fail" in swap
    section = nsi[nsi.index('Section "-${PRODUCT}"'):nsi.index("Function LaunchKira")]
    assert section.index("Call StopKira") < section.index("Call EnsureClosed") < section.index("Call SwapFolders")
    # The working directory must not be a folder that is about to be renamed.
    assert section.index('SetOutPath "$INSTDIR"\n  Call SwapFolders') > section.index('File /r "${STAGE}/app/*"')
    assert '${OrIfNot} ${FileExists} "$INSTDIR\\app\\src\\kira\\__init__.py"' in swap
    assert "${DATA_DIR}" not in section
    # Earlier installers' environment and launcher go away.
    assert 'RMDir /r "$INSTDIR\\venv"' in section and 'Delete "$INSTDIR\\Kira Desktop.vbs"' in section
    init = nsi[nsi.index("Function .onInit"):nsi.index("Function ReadInstalledVersion")]
    # Switches of the in-app update of earlier versions and of this one.
    for switch in ('"/VERYSILENT"', '"/SILENT"', '"/UPDATE"', '"/WAITPID="', '"/DIR="', '"/TELEMETRY="'):
        assert switch in init, switch


def test_build_script_downloads_only_pinned_archives(build_windows):
    script = (ROOT / "scripts/build_windows.py").read_text()
    urls = set(re.findall(r"https?://[^\s\"')]+", script))
    assert urls == {"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/",
                    "https://github.com/astral-sh/python-build-standalone/releases/download/"}
    assert build_windows.PYTHON_ARCHIVE_URL.endswith(
        f"/{build_windows.PYTHON_STANDALONE_RELEASE}/cpython-{build_windows.WINDOWS_PYTHON}%2B"
        f"{build_windows.PYTHON_STANDALONE_RELEASE}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
    for digest in (build_windows.UV_WINDOWS_ARCHIVE_SHA256, build_windows.PYTHON_ARCHIVE_SHA256):
        assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert "Astral Software Inc." in build_windows.UV_LICENSE.read_text()
    assert "mcs" not in re.findall(r"\b\w+\b", script) and "csc.exe" not in script


def fake_uv_archive(path: Path) -> str:
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("uv.exe", b"MZ synthetic uv")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pinned_archives_are_refused_unless_their_digest_matches(build_windows, tmp_path):
    source = tmp_path / "source.zip"
    digest = fake_uv_archive(source)
    with pytest.raises(RuntimeError, match="does not match the pinned"):
        build_windows.fetch_uv_archive(tmp_path / "cache", source.as_uri(), "0" * 64)
    assert not list((tmp_path / "cache").iterdir())
    fetched = build_windows.fetch_uv_archive(tmp_path / "cache", source.as_uri(), digest)
    assert fetched.read_bytes() == source.read_bytes()
    with pytest.raises(RuntimeError, match="not the pinned uv archive"):
        build_windows._stage_uv(tmp_path / "stage", fetched)
    with pytest.raises(RuntimeError, match="not the pinned Python archive"):
        build_windows._stage_python(tmp_path / "runtime", fetched)


def python_archive(path: Path, extra: dict[str, bytes] | None = None) -> str:
    files = {"python/python.exe": b"MZ", "python/pythonw.exe": b"MZ", "python/python312.dll": b"MZ",
             "python/Lib/os.py": b"", "python/Lib/tkinter/__init__.py": b"", "python/tcl/tk.tcl": b"",
             "python/DLLs/_tkinter.pyd": b"", "python/Lib/site-packages/pip/__init__.py": b"",
             "python/include/Python.h": b"", "python/DLLs/_ssl.pyd": b"MZ", **(extra or {})}
    with tarfile.open(path, "w:gz") as bundle:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_staged_python_is_the_verified_archive_without_unused_parts(build_windows, tmp_path, monkeypatch):
    archive = tmp_path / "python.tar.gz"
    monkeypatch.setattr(build_windows, "PYTHON_ARCHIVE_SHA256", python_archive(archive))
    runtime = tmp_path / "runtime"
    build_windows._stage_python(runtime, archive)
    files = sorted(path.relative_to(runtime).as_posix() for path in runtime.rglob("*") if path.is_file())
    assert files == ["DLLs/_ssl.pyd", "Lib/os.py", "python.exe", "python312.dll", "pythonw.exe"]
    assert (runtime / "Lib/site-packages").is_dir()
    hostile = tmp_path / "hostile.tar.gz"
    monkeypatch.setattr(build_windows, "PYTHON_ARCHIVE_SHA256",
                        python_archive(hostile, {"python/../outside.txt": b"x"}))
    with pytest.raises(RuntimeError, match="Unexpected entry"):
        build_windows._stage_python(tmp_path / "other", hostile)
    assert not (tmp_path / "outside.txt").exists()


@pytest.mark.skipif(shutil.which("uv") is None, reason="exports from uv.lock with uv")
def test_exported_requirements_are_hash_locked_runtime_dependencies_only(build_windows, tmp_path):
    target = tmp_path / "requirements.lock.txt"
    build_windows._export_requirements(target)
    text = target.read_text()
    names = set(re.findall(r"^([a-z0-9][a-z0-9_.-]*)==", text, re.M))
    assert {"pyside6-essentials", "playwright", "wasmtime", "pydantic", "anthropic", "jiter"} <= names
    # The Claude Code extra stays out. opentelemetry-api is in: the Claude API provider's library needs it.
    for name in ("claude-agent-sdk", "mcp"):
        assert name not in names
    # No header: it would carry the build machine's path into the installer.
    assert not text.startswith("#")
    entries = re.split(r"\n(?=[a-z0-9])", text.strip())
    assert entries and all("--hash=sha256:" in entry for entry in entries)
    committed = (ROOT / "packaging/requirements.lock.txt").read_text().splitlines()
    assert text.splitlines() == committed[2:]


def test_package_launchers_use_the_bundled_python_and_no_vbs(build_windows, tmp_path):
    build_windows._write_launchers(tmp_path, "", python="runtime\\Scripts\\python.exe")
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "Kira Desktop (Console).cmd", "bin", "kira-desktop.cmd", "kira.cmd", "launch_kira.pyw"]
    assert ('"%~dp0runtime\\Scripts\\python.exe" -I "%~dp0launch_kira.pyw" --kira-entry=terminal %*'
            in (tmp_path / "kira.cmd").read_text())


def test_an_earlier_kira_restarting_hands_over_to_the_bundled_python(build_windows, tmp_path, monkeypatch):
    install = tmp_path / "Kira Desktop"
    install.mkdir()
    build_windows._write_launchers(install, "", python="runtime\\Scripts\\python.exe")
    path = install / "launch_kira.pyw"
    namespace = {"__file__": str(path), "__name__": "launch_kira"}
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), namespace)
    started = []
    monkeypatch.setattr(namespace["subprocess"], "Popen", lambda args, **kwargs: started.append(args))
    # A development installation (no bundled Python) runs as it is.
    assert namespace["_start_in_bundled_runtime"]() is False
    runtime = install / "runtime" / "Scripts"
    runtime.mkdir(parents=True)
    (runtime / "KiraDesktop.exe").write_bytes(b"MZ")
    assert namespace["_start_in_bundled_runtime"]() is True
    assert started[0][:3] == [str(runtime / "KiraDesktop.exe"), "-I", str(path.resolve())]
    # The bundled Python itself does not hand over again.
    monkeypatch.setattr(namespace["sys"], "executable", str(runtime / "KiraDesktop.exe"))
    assert namespace["_start_in_bundled_runtime"]() is False


def test_installer_images_and_icon_are_committed_in_the_right_format():
    folder = ROOT / "packaging/windows"
    import struct

    for name, size in (("installer-welcome.bmp", (164, 314)), ("installer-header.bmp", (150, 57))):
        data = (folder / name).read_bytes()
        assert data[:2] == b"BM"
        width, height, _planes, bits = struct.unpack("<iiHH", data[18:30])
        assert (width, abs(height)) == size and bits == 24, name
    icon = (folder / "kira.ico").read_bytes()
    _reserved, kind, frames = struct.unpack_from("<HHH", icon, 0)
    sizes = [struct.unpack_from("<B", icon, 6 + 16 * index)[0] for index in range(frames)]
    # 0 means 256 pixels.
    assert kind == 1 and sizes == [16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 128, 0]


def test_release_workflow_signs_on_github_runners_before_the_checksums():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    assert "self-hosted" not in workflow
    assert set(re.findall(r"runs-on: (\S+)", workflow)) == {"ubuntu-24.04"}
    assert "SIGN_WINDOWS: ${{ github.ref == 'refs/heads/main' && vars.SIGNPATH_SIGNING == 'true' }}" in workflow
    steps = re.findall(r"uses: (signpath/github-action-submit-signing-request@[0-9a-f]{40})", workflow)
    # Kira Desktop's uninstaller and installer, then Kira Terminal's.
    assert len(steps) == 4
    signing = [match.start() for match in re.finditer(r"if: env.SIGN_WINDOWS == 'true'", workflow)]
    assert len(signing) == 12
    order = [workflow.index(marker) for marker in (
        "python3 scripts/build_windows.py --package\n", "name: Sign the uninstaller",
        "--signed-uninstaller", "name: Sign the installer", "name: Use the signed installer",
        "sha256sum -- *.deb *.exe install.sh install.ps1 > SHA256SUMS")]
    assert order == sorted(order)
    assert "sudo apt-get install -y nsis" in workflow and "mono" not in workflow


def test_paths_stay_under_the_windows_limit(build_windows, tmp_path, nsi, monkeypatch):
    monkeypatch.setenv("MAKENSIS", "makensis")
    stage = tmp_path / "stage"
    deep = stage / "runtime/Lib/site-packages/pkg" / ("d" * 40) / "file.py"
    deep.parent.mkdir(parents=True)
    deep.write_text("")
    (stage / "kira.ico").write_bytes(b"")
    # Separator, relative path and the ".new" of the folder an update unpacks first.
    assert build_windows.longest_installed_path(stage) == 1 + len(deep.relative_to(stage).as_posix()) + 4
    (work := tmp_path / "work").mkdir()
    command = build_windows.makensis_command("1.2.3", stage, work, tmp_path / "setup.exe")
    room = int(next(arg for arg in command if arg.startswith("-DMAX_INSTDIR_LENGTH=")).split("=", 1)[1])
    assert room == build_windows.WINDOWS_MAX_PATH - build_windows.longest_installed_path(stage)
    too_deep = stage / "runtime" / ("x" * 200) / "y.py"
    too_deep.parent.mkdir(parents=True)
    too_deep.write_text("")
    with pytest.raises(RuntimeError, match="too long"):
        build_windows.makensis_command("1.2.3", stage, work, tmp_path / "setup.exe")
    too_deep.unlink()
    too_deep.parent.rmdir()
    # A precompiled file too deep for the folder room is left out; its source stays.
    limit = build_windows.WINDOWS_MAX_PATH - build_windows.MIN_INSTALL_ROOM
    cache = stage / "runtime" / "Lib" / "anthropic" / "types" / "__pycache__"
    cache.mkdir(parents=True)
    source = cache.parent / "deep_module.py"
    source.write_text("")
    long_pyc = cache / ("m" * (limit - len(cache.relative_to(stage).as_posix()) - 5) + ".cpython-312.pyc")
    short_pyc = cache / "deep_module.cpython-312.pyc"
    long_pyc.write_bytes(b"")
    short_pyc.write_bytes(b"")
    assert build_windows.drop_long_bytecode(stage) == [long_pyc.relative_to(stage).as_posix()]
    assert not long_pyc.exists() and short_pyc.exists() and source.exists()
    assert build_windows.longest_installed_path(stage) <= limit
    build_windows.makensis_command("1.2.3", stage, work, tmp_path / "setup.exe")
    # The wizard keeps Next disabled, and a silent installation stops, past that length.
    verify = nsi[nsi.index("Function .onVerifyInstDir"):]
    assert "${If} $0 > ${MAX_INSTDIR_LENGTH}\n    Abort" in verify
    assert '"$(ErrorLongPath)"' in nsi[nsi.index('Section "-${PRODUCT}"'):]
    assert "objects-Debug" in build_windows.WHEEL_BUILD_LEFTOVERS


def test_the_uninstaller_removes_the_start_with_the_computer_entry(nsi):
    from kira.ui.autostart import RUN_KEY, RUN_VALUE

    section = nsi[nsi.index('Section "Uninstall"'):]
    assert f'DeleteRegValue HKCU "${{RUN_KEY}}" "{RUN_VALUE}"' in section
    assert f'!define RUN_KEY "{RUN_KEY}"' in nsi


def test_the_installer_helper_closes_the_window_next_to_the_clock_first(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("kira_setup_helper", HELPER)
    assert spec and spec.loader
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    monkeypatch.setenv("KIRA_HOME", str(tmp_path / "profile"))
    from kira.domain import ui_instance

    asked = []
    answers = iter(["ok", "ok", None])
    monkeypatch.setattr(ui_instance, "request", lambda paths, command, timeout=3.0: (asked.append(command),
                                                                                    next(answers))[1])
    monkeypatch.setattr(helper.time, "sleep", lambda seconds: None)
    assert helper.close_window() is True
    assert asked == ["quit", "ping", "ping"]
    # No window: nothing to wait for. A window that does not close in time: the service step decides.
    monkeypatch.setattr(ui_instance, "request", lambda paths, command, timeout=3.0: None)
    assert helper.close_window() is False
    monkeypatch.setattr(ui_instance, "request", lambda paths, command, timeout=3.0: "ok")
    assert helper.close_window(wait=0.0) is False
    import kira.cli

    order = []
    monkeypatch.setattr(helper, "close_window", lambda: order.append("window"))
    monkeypatch.setattr(kira.cli, "main", lambda argv: order.append(argv) or 0)
    assert helper.stop_service(str(ROOT / "src")) == 0
    assert order == ["window", ["stop-service"]]
