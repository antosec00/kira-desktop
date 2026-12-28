"""Two editions, one installed at a time: Kira Desktop and Kira Terminal alone (Linux and Windows)."""

import importlib.util
import re
import runpy
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NOBLE = runpy.run_path(str(ROOT / "scripts/build_deb.py"))
RESOLUTE = runpy.run_path(str(ROOT / "packaging/resolute/build.py"))
CHECK = runpy.run_path(str(ROOT / "scripts/check_deb.py"))
LOCK = (ROOT / "packaging/requirements.lock.txt").read_text()
NSI = (ROOT / "packaging/windows/kira-desktop.nsi").read_text(encoding="utf-8")
EDITIONS = NOBLE["EDITIONS"]
WINDOW_ONLY = {"pyside6-essentials", "shiboken6", "playwright", "greenlet"}


@pytest.fixture(scope="module")
def build_windows():
    spec = importlib.util.spec_from_file_location("kira_build_windows_editions", ROOT / "scripts/build_windows.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def names(text: str) -> list[str]:
    return [name for name, _, _ in NOBLE["requirement_blocks"](text)[1]]


# -- the Terminal edition's libraries -------------------------------------------------------------
def test_the_terminal_lock_is_the_main_lock_without_the_windows_libraries():
    terminal = NOBLE["terminal_requirements"](LOCK)
    assert set(names(LOCK)) - set(names(terminal)) == WINDOW_ONLY
    # Every other distribution keeps its exact block: version, markers and hashes.
    blocks = {name: block for name, block, _ in NOBLE["requirement_blocks"](LOCK)[1]}
    for name, block, _ in NOBLE["requirement_blocks"](terminal)[1]:
        assert block == blocks[name], name
    assert "--hash=sha256:" in terminal and "pyside6" not in terminal.split("\n", 3)[-1].lower()


def test_the_terminal_set_is_closed():
    terminal = NOBLE["terminal_requirements"](LOCK)
    assert NOBLE["open_dependencies"](terminal) == []
    # A dependency taken away is found, with whoever needs it.
    header, blocks = NOBLE["requirement_blocks"](terminal)
    without_anyio = header + "".join(block for name, block, _ in blocks if name != "anyio")
    assert "httpx needs anyio" in NOBLE["open_dependencies"](without_anyio)
    # An extra counts too: pyjwt[crypto] needs cryptography.
    without_crypto = header + "".join(block for name, block, _ in blocks if name != "cryptography")
    assert "pyjwt[crypto] needs cryptography" in NOBLE["open_dependencies"](without_crypto)


def test_a_library_also_needed_by_the_terminal_stays():
    # greenlet comes only from playwright today; were anthropic to need it too, it would stay.
    shared = LOCK.replace("    # via playwright", "    # via\n    #   anthropic\n    #   playwright", 1)
    assert "greenlet" not in NOBLE["window_only_distributions"](shared)
    assert NOBLE["window_only_distributions"](LOCK) == WINDOW_ONLY


def test_a_lock_without_the_window_libraries_is_refused():
    header, blocks = NOBLE["requirement_blocks"](LOCK)
    without = header + "".join(block for name, block, _ in blocks if name != "playwright")
    with pytest.raises(RuntimeError, match="playwright"):
        NOBLE["terminal_requirements"](without)


def test_the_desktop_installs_the_whole_lock(tmp_path):
    exported = tmp_path / "requirements.lock.txt"
    exported.write_text(LOCK)
    assert NOBLE["edition_requirements"](EDITIONS["desktop"], exported, exported).read_text() == LOCK
    target = NOBLE["edition_requirements"](EDITIONS["terminal"], exported, tmp_path / "terminal.txt")
    assert set(names(target.read_text())) == set(names(LOCK)) - WINDOW_ONLY


# -- the Linux package ---------------------------------------------------------------------------
def test_the_two_packages_conflict_with_and_replace_each_other():
    desktop = NOBLE["control_text"](EDITIONS["desktop"], 1, NOBLE["DEPENDS"], "", "x")
    terminal = NOBLE["control_text"](EDITIONS["terminal"], 1, NOBLE["TERMINAL_DEPENDS"], "", "x")
    fields = {name: dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)
              for name, text in (("desktop", desktop), ("terminal", terminal))}
    assert fields["desktop"]["Package"] == "kira-desktop" and fields["terminal"]["Package"] == "kira-terminal"
    assert fields["desktop"]["Conflicts"] == fields["desktop"]["Replaces"] == "kira-terminal"
    assert fields["terminal"]["Conflicts"] == fields["terminal"]["Replaces"] == "kira-desktop"
    assert fields["desktop"]["Depends"] == NOBLE["DEPENDS"] and "Recommends" not in fields["desktop"]
    assert fields["terminal"]["Recommends"] == "bubblewrap" and fields["terminal"]["Suggests"] == "git"


def test_kira_terminal_depends_on_nothing_graphical():
    for depends in (NOBLE["TERMINAL_DEPENDS"], RESOLUTE["dependencies"]("terminal")):
        packages = [entry.split()[0] for entry in depends.split(", ")]
        assert not [name for name in packages if CHECK["GRAPHICAL_PACKAGES"].match(name)], packages
        assert "python3" in packages and "ca-certificates" in packages
    assert "python3 (>= 3.12), python3 (<< 3.13)" in NOBLE["TERMINAL_DEPENDS"]
    resolute = RESOLUTE["dependencies"]("terminal")
    assert "python3 (>= 3.14), python3 (<< 3.15), libc6 (>= 2.43)" in resolute and "fonts-" not in resolute
    # The Desktop's list is the same as before.
    assert RESOLUTE["dependencies"]("desktop").endswith(", fonts-noto-core")
    for name in ("libx11-6", "libxcb1", "xauth", "libgl1", "libnss3", "libwayland-client0", "xvfb",
                 "libqt6core6t64", "fonts-noto-core", "libdbus-1-3", "libegl1"):
        assert CHECK["GRAPHICAL_PACKAGES"].match(name), name
    for name in ("python3", "git", "bubblewrap", "ca-certificates", "libgcc-s1", "openssh-client", "less"):
        assert not CHECK["GRAPHICAL_PACKAGES"].match(name), name


def test_one_unit_for_both_editions_starts_the_launcher_of_its_own_root():
    for edition in EDITIONS.values():
        unit = NOBLE["service_unit"](edition).splitlines()
        assert "@" not in "".join(line for line in unit if not line.startswith("#"))
        # -B: Python writes no bytecode in /opt, even when Kira runs as root.
        assert f"ExecStart=/usr/bin/python3 -I -B {edition.root}/launcher.py service" in unit
        assert f"ExecStopPost=-/usr/bin/python3 -I -B {edition.root}/launcher.py service-stopped" in unit
        assert f"Documentation=file:/usr/share/doc/{edition.package}/README.md" in unit
        assert "OOMPolicy=continue" in unit
    assert EDITIONS["terminal"].root == "/opt/kira-terminal" and EDITIONS["desktop"].root == "/opt/kira-desktop"


@pytest.mark.parametrize("name", ["desktop", "terminal"])
def test_each_edition_places_its_commands_menu_edition_and_licenses(tmp_path, name):
    edition = EDITIONS[name]
    stage = tmp_path / "stage"
    library = stage / edition.root.lstrip("/") / "lib"
    library.mkdir(parents=True)
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("fixture==1\n")
    NOBLE["place_application"](stage, edition, library, requirements)
    root = stage / edition.root.lstrip("/")
    assert (root / "edition").read_text() == name  # the single word, nothing else
    assert (root / "launcher.py").read_bytes() == (ROOT / "packaging/launcher.py").read_bytes()
    commands = sorted(path.name for path in (stage / "usr/bin").iterdir())
    guard = stage / "usr/libexec/kira/install-deb"
    assert guard.read_bytes() == (ROOT / "src/kira/resources/install/verified-deb.sh").read_bytes()
    assert guard.stat().st_mode & 0o777 == 0o755
    assert commands == (["kira", "kira-desktop"] if name == "desktop" else ["kira"])
    assert (stage / "usr/bin/kira").read_text() == (
        f'#!/bin/sh\nexec /usr/bin/python3 -I -B {edition.root}/launcher.py --kira-entry=terminal "$@"\n')
    if name == "desktop":
        assert (stage / "usr/bin/kira-desktop").read_text() == (
            f'#!/bin/sh\nexec /usr/bin/python3 -I -B {edition.root}/launcher.py "$@"\n')
    entries = sorted(path.name for path in (stage / "usr/share/applications").iterdir())
    assert entries == (["kira-desktop.desktop", "kira-terminal.desktop"] if name == "desktop"
                       else ["kira-terminal.desktop"])
    assert [path.name for path in (stage / "usr/lib/systemd/user").iterdir()] == ["kira-desktop.service"]
    documentation = stage / edition.documentation
    licenses = {path.name for path in (documentation / "licenses").iterdir()}
    qt = set(NOBLE["WINDOW_ONLY_LICENSES"])
    assert (qt <= licenses) if name == "desktop" else not (qt & licenses)
    assert "deepseek_pow_solver-MIT.txt" in licenses
    # Pillow's native libraries: the Linux texts only.
    assert [name for name in licenses if name.startswith("Pillow-")] == ["Pillow-13.0.0-linux-wheels.txt"]
    assert (documentation / "requirements.lock.txt").read_text() == "fixture==1\n"
    assert (stage / "usr/share/icons/hicolor/512x512/apps/kira-desktop.png").is_file()


def test_kira_terminal_declares_the_libraries_of_pillow():
    # PIL/_imaging needs libz, the AVIF library in pillow.libs the C++ runtime (Debian policy 8.6).
    for depends in (NOBLE["TERMINAL_DEPENDS"], RESOLUTE["dependencies"]("terminal")):
        packages = [entry.split()[0] for entry in depends.split(", ")]
        assert "zlib1g" in packages and "libstdc++6" in packages


# -- bytecode: never an earlier version's ---------------------------------------------------------
def test_each_version_has_its_own_file_times(monkeypatch):
    # With SOURCE_DATE_EPOCH, as the release sets it: this works outside a git checkout too
    # (the «Source code» archive of a release). Without it, see the test below.
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1800000000")
    assert NOBLE["source_date_epoch"]() == 1800000000
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "ieri")
    with pytest.raises(SystemExit):
        NOBLE["source_date_epoch"]()
    builder = (ROOT / "scripts/build_deb.py").read_text() + (ROOT / "packaging/resolute/build.py").read_text()
    assert "1791417600" not in builder
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1800000001")
    assert "SOURCE_DATE_EPOCH=1800000001" in RESOLUTE["container_command"](ROOT, "sha256:fixture")
    assert "SOURCE_DATE_EPOCH=$(git log -1 --format=%ct HEAD)" in (ROOT / ".github/workflows/release.yml").read_text()


def _git_checkout() -> bool:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%ct", "HEAD"], capture_output=True,
                              text=True, check=False).stdout.strip().isdigit()
    except OSError:
        return False


@pytest.mark.skipif(not _git_checkout(), reason="not a git checkout: the build asks for SOURCE_DATE_EPOCH")
def test_without_source_date_epoch_the_built_commits_time(monkeypatch):
    """Never one fixed time for every version: the time of the commit being built."""
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    assert NOBLE["source_date_epoch"]() > 1_700_000_000


def test_the_package_ships_bytecode_checked_against_the_source(tmp_path):
    import importlib.util

    library = tmp_path / "lib"
    (library / "kira").mkdir(parents=True)
    (library / "kira/__init__.py").write_text('__version__ = "0.47.0"\n')
    NOBLE["compile_bytecode"](library, "/opt/kira-terminal")
    pyc = Path(importlib.util.cache_from_source(str(library / "kira/__init__.py")))
    # PEP 552 flags: 0b11 = hash-based and checked at every import, whatever the file times.
    assert int.from_bytes(pyc.read_bytes()[4:8], "little") == 0b11
    # A module of Kira left uncompiled stops the build.
    (library / "kira/rotto.py").write_text("def (:\n")
    with pytest.raises(RuntimeError, match="rotto.py"):
        NOBLE["compile_bytecode"](library, "/opt/kira-terminal")


@pytest.mark.parametrize("name", ["desktop", "terminal"])
def test_the_package_scripts_remove_only_bytecode_and_empty_folders(tmp_path, name):
    import subprocess

    edition = EDITIONS[name]
    other = EDITIONS["terminal" if name == "desktop" else "desktop"]
    stage = tmp_path / "stage"
    (stage / "DEBIAN").mkdir(parents=True)
    NOBLE["package_scripts"](stage, edition)
    scripts = {path.name: path for path in (stage / "DEBIAN").iterdir()}
    assert sorted(scripts) == ["postinst", "postrm", "preinst", "prerm"]
    for script in scripts.values():
        text = script.read_text()
        assert script.stat().st_mode & 0o111 and text.startswith("#!/bin/sh\n") and "@" not in text
        subprocess.run(["sh", "-n", str(script)], check=True)
        # Only bytecode folders, empty folders, and only under the two editions' roots.
        for line in text.splitlines():
            if "rm " in line or "-delete" in line:
                assert ("-name __pycache__ -exec rm -rf {} +" in line or "-type d -empty -delete" in line), line
                assert f"find {edition.root} " in line or f"find {other.root} " in line, line
    assert f"dpkg-query --show --showformat='${{db:Status-Status}}' {other.package}" in scripts["postinst"].read_text()
    for name_, arguments in (("preinst", "install|upgrade)"), ("prerm", "remove|upgrade|deconfigure)"),
                             ("postrm", "remove|purge|disappear)")):
        assert arguments in scripts[name_].read_text(), name_
    # Run on a copy of the folder: the bytecode and the empty folders go, anything else stays.
    root = tmp_path / "opt" / edition.package
    (root / "lib/kira/__pycache__").mkdir(parents=True)
    (root / "lib/kira/__pycache__/x.cpython-312.pyc").write_bytes(b"x")
    (root / "lib/vuota").mkdir()
    (root / "lib/kira/__init__.py").write_text("")
    for script in ("prerm", "postrm"):
        text = scripts[script].read_text().replace(edition.root, str(root))
        subprocess.run(["sh", "-c", text, script, "remove"], check=True)
    assert not (root / "lib/kira/__pycache__").exists() and not (root / "lib/vuota").exists()
    assert (root / "lib/kira/__init__.py").is_file()
    (root / "lib/kira/__init__.py").unlink()
    subprocess.run(["sh", "-c", scripts["postrm"].read_text().replace(edition.root, str(root)), "postrm", "remove"],
                   check=True)
    assert not root.exists()


def test_the_checksums_keep_both_editions(tmp_path):
    sums = tmp_path / "SHA256SUMS"
    for name, digest in (("kira-terminal_1_amd64.deb", "b" * 64), ("kira-desktop_1_amd64.deb", "a" * 64),
                         ("kira-terminal_1_amd64.deb", "c" * 64)):
        NOBLE["record_checksum"](sums, tmp_path / name, digest)
    assert sums.read_text() == f"{'a' * 64}  kira-desktop_1_amd64.deb\n{'c' * 64}  kira-terminal_1_amd64.deb\n"


def test_the_package_check_covers_the_switches_the_upgrade_and_the_purge():
    check = (ROOT / "scripts/check_deb.py").read_text()
    for step in ("fresh_install_without_graphics", "real_turn_with_scripted_provider_", "switch_to_",
                 "package_purge_preserves_profile", "upgrade_from_published_",
                 "bytecode_written_as_root_never_outlives_an_upgrade"):
        assert step in check, step
    assert CHECK["ENDPOINT"] == ROOT / "tests/fixtures/fake_openai_endpoint.py" and CHECK["ENDPOINT"].is_file()


# -- the Windows installer -----------------------------------------------------------------------
def test_the_windows_editions_have_their_names_and_folders(build_windows):
    assert build_windows.uninstaller_name("desktop") == build_windows.UNINSTALLER_NAME == "Uninstall Kira Desktop.exe"
    assert build_windows.uninstaller_name("terminal") == "Uninstall Kira Terminal.exe"
    assert build_windows.package_name("terminal") == "kira-terminal"
    assert build_windows.installer_work_dir("terminal").name == "windows-installer-terminal"
    assert build_windows.installer_work_dir("desktop").name == "windows-installer"


@pytest.mark.parametrize("edition", ["desktop", "terminal"])
def test_kira_terminal_alone_keeps_only_kira_and_both_write_their_edition(build_windows, tmp_path, edition):
    build_windows._write_launchers(tmp_path, "", python="runtime\\Scripts\\python.exe")
    build_windows.place_edition(tmp_path, edition)
    assert (tmp_path / "edition").read_bytes() == edition.encode()
    files = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*.cmd"))
    if edition == "terminal":
        assert files == ["bin/kira.cmd", "kira.cmd"]
    else:
        assert files == ["Kira Desktop (Console).cmd", "bin/kira-desktop.cmd", "bin/kira.cmd",
                         "kira-desktop.cmd", "kira.cmd"]


def test_the_windows_terminal_lock_comes_from_the_same_filter(build_windows, tmp_path, monkeypatch):
    monkeypatch.setattr(build_windows, "_export_requirements", lambda target: target.write_text(LOCK))
    target = tmp_path / "requirements.lock.txt"
    build_windows.edition_requirements(target, "terminal")
    assert set(names(target.read_text())) == set(names(LOCK)) - WINDOW_ONLY
    build_windows.edition_requirements(target, "desktop")
    assert target.read_text() == LOCK


def test_the_makensis_command_names_the_edition(build_windows, tmp_path, monkeypatch):
    monkeypatch.setenv("MAKENSIS", "makensis")
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "kira.ico").write_bytes(b"")
    command = build_windows.makensis_command("1.2.3", stage, tmp_path, tmp_path / "setup.exe", edition="terminal")
    assert "-DEDITION=terminal" in command
    assert any(arg.endswith("Uninstall Kira Terminal.exe") for arg in command if arg.startswith("-DUNINSTALLER_EXPORT="))
    assert "-DEDITION=desktop" in build_windows.makensis_command("1.2.3", stage, tmp_path, tmp_path / "s.exe")


@pytest.mark.parametrize("edition", ["desktop", "terminal"])
def test_each_system_keeps_the_licenses_of_its_own_wheels(edition):
    linux = NOBLE["license_patterns"](edition, "linux")
    windows = NOBLE["license_patterns"](edition, "windows")
    assert "*-windows-wheels.txt" in linux and "*-linux-wheels.txt" not in linux
    assert "*-linux-wheels.txt" in windows and "*-windows-wheels.txt" not in windows
    qt = set(NOBLE["WINDOW_ONLY_LICENSES"])
    assert (qt <= set(linux) and qt <= set(windows)) == (edition == "terminal")
    for name in ("Pillow-13.0.0-linux-wheels.txt", "Pillow-13.0.0-windows-wheels.txt"):
        assert (ROOT / "packaging/licenses" / name).is_file(), name


def test_the_terminal_license_page_does_not_mention_qt(build_windows, tmp_path):
    texts = build_windows._write_license_texts(tmp_path, "terminal")
    for path in texts.values():
        text = path.read_text(encoding="utf-8-sig")
        assert "Kira Terminal" in text and "PySide6" not in text and "Qt" not in text
    assert "PySide6" in build_windows._write_license_texts(tmp_path, "desktop")["en"].read_text(encoding="utf-8-sig")


def section(name: str) -> str:
    start = NSI.index(f"Function {name}\n")
    return NSI[start:NSI.index("FunctionEnd", start)]


def test_each_installer_has_its_own_folder_key_uninstaller_and_edition_file():
    top = NSI[:NSI.index("Name \"${PRODUCT}\"")]
    terminal, desktop = top.split('!else if "${EDITION}" == "desktop"')
    terminal = terminal[terminal.index('!if "${EDITION}" == "terminal"'):]
    assert '!define UNINSTALLER "Uninstall Kira Terminal.exe"' in terminal
    assert '!define EDITION_KEY "KiraTerminal"' in terminal and '!define OTHER_EDITION_KEY "KiraDesktop"' in terminal
    assert '!define UNINSTALLER "Uninstall Kira Desktop.exe"' in desktop
    assert '!define EDITION_KEY "KiraDesktop"' in desktop and '!define OTHER_EDITION_KEY "KiraTerminal"' in desktop
    install = NSI[NSI.index('Section "-${PRODUCT}"'):NSI.index("Function LaunchKira")]
    assert 'File "${STAGE}/edition"' in install
    assert 'Delete "$INSTDIR\\edition"' in NSI[NSI.index('Section "Uninstall"'):]
    # An installation of the other edition in the chosen folder is not «already installed».
    init = section(".onInit")
    assert "Call EditionAt" in init and '${If} $R1 == "${EDITION}"\n      StrCpy $Existing 1' in init
    assert init.index("Call FindOtherEdition") > init.index("Call ReadTelemetryChoice")
    edition_at = section("EditionAt")
    assert 'FileOpen $1 "$0\\edition" r' in edition_at and 'StrCpy $0 "desktop"' in edition_at


def test_kira_terminal_asks_before_replacing_the_desktop_and_no_is_the_default():
    find = section("FindOtherEdition")
    assert 'ReadRegStr $R1 HKCU "${OTHER_UNINSTALL_KEY}" "InstallLocation"' in find
    terminal = find[find.index('!if "${EDITION}" == "terminal"'):find.index("!else")]
    # Silent: nothing changes and the exit code says why, unless /REPLACEDESKTOP is given.
    assert '"/REPLACEDESKTOP"' in terminal
    assert "${ElseIf} ${Silent}" in terminal and "SetErrorLevel 3\n    Quit" in terminal
    # Kira Desktop replaces Kira Terminal without asking: the switch to the complete edition.
    assert find[find.index("!else"):].strip().startswith("!else\n  StrCpy $ReplaceOther 1")
    ask = section("AskToReplaceOther")
    assert "MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2" in ask and '"$(ReplaceDesktop)"' in ask
    assert ask.index("SetErrorLevel 3") < ask.index("replace:")
    assert "!define MUI_CUSTOMFUNCTION_GUIINIT AskToReplaceOther" in NSI
    for language in ("ITALIAN", "ENGLISH"):
        text = re.search(rf'LangString ReplaceDesktop \$\{{LANG_{language}\}} "([^"]+)"', NSI)[1]
        assert "Kira Desktop" in text and "Kira Terminal" in text
    assert "comprende già Kira Terminal" in NSI


def test_the_other_edition_goes_with_its_own_uninstaller_keeping_the_data():
    remove = section("RemoveOtherEdition")
    assert "ExecWait '\"$OtherDir\\${OTHER_UNINSTALLER}\" /S _?=$OtherDir' $1" in remove
    assert "/PURGE" not in remove
    assert '"$(ErrorReplace)"' in remove and "Call Fail" in remove
    assert 'Delete "$OtherDir\\${OTHER_UNINSTALLER}"' in remove and 'RMDir "$OtherDir"' in remove
    assert 'RMDir /r "$OtherDir"' not in remove
    install = NSI[NSI.index('Section "-${PRODUCT}"'):NSI.index("Function LaunchKira")]
    # After the checks of the folder and before anything of this edition is stopped or copied.
    assert install.index("Call UnsafePathCharacter") < install.index("Call RemoveOtherEdition")
    assert install.index("Call RemoveOtherEdition") < install.index("Call StopKira") < install.index("Call SwapFolders")


def test_a_failure_after_the_other_edition_was_removed_says_so():
    remove = section("RemoveOtherEdition")
    # Set only once the other edition's uninstaller has succeeded.
    assert remove.index("Call Fail") < remove.index("StrCpy $OtherRemoved 1")
    fail = NSI[NSI.index("!macro Fail UN"):NSI.index("!macroend", NSI.index("!macro Fail UN"))]
    assert '${If} $OtherRemoved == 1\n    StrCpy $0 "$(ErrorAfterReplace)"' in fail
    failed = section(".onInstFailed")
    assert "$OtherRemoved == 1" in failed and "$FailShown != 1" in failed and '"$(ErrorAfterReplace)"' in failed
    for language in ("ITALIAN", "ENGLISH"):
        text = re.search(rf'LangString ErrorAfterReplace \$\{{LANG_{language}\}} "([^"]+)"', NSI)[1]
        assert "${OTHER_PRODUCT}" in text and "${PRODUCT}" in text
        assert "nulla" not in text and "nothing" not in text
    # No unused variable in the Kira Terminal installer (makensis warning 6001).
    declaration = NSI.index("Var DesktopCheck")
    assert NSI.rfind('!if "${EDITION}" == "desktop"', 0, declaration) > NSI.rfind("!endif", 0, declaration)


def test_kira_terminal_alone_has_only_its_start_menu_entry_and_no_window_leftovers():
    shortcuts = section("WriteShortcuts")
    terminal = shortcuts[shortcuts.index('!if "${EDITION}" == "terminal"'):shortcuts.index("!else")]
    assert "KiraTerminalShortcut" in terminal and "Kira Desktop.lnk" not in terminal
    options = NSI[NSI.index("Function OptionsPage"):NSI.index("Function OptionsLeave")]
    assert '!if "${EDITION}" == "desktop"\n  ${NSD_CreateCheckbox} 0 4u 100% 12u "$(OptionsDesktop)"' in options
    # Kira Terminal never starts with the computer and has no Desktop shortcut or pin to remove.
    uninstall = NSI[NSI.index('Section "Uninstall"'):]
    for line in ('DeleteRegValue HKCU "${RUN_KEY}" "Kira Desktop"', 'Delete "${PINNED}\\Kira Desktop.lnk"'):
        before = uninstall[:uninstall.index(line)]
        assert before.rfind('!if "${EDITION}" == "desktop"') > before.rfind("!endif"), line


def test_the_release_signs_and_publishes_both_editions():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    for name in ("kira-terminal_ubuntu24.04_amd64.deb", "kira-terminal_ubuntu26.04_amd64.deb",
                 "kira-terminal_${VERSION}_windows_amd64_setup.exe", "Uninstall Kira Terminal.exe",
                 "--edition terminal"):
        assert name in workflow, name
    # Published without the version, like Kira Desktop's installer.
    assert ('cp "dist/kira-terminal_${VERSION}_windows_amd64_setup.exe" '
            "build/release-assets/kira-terminal_windows_amd64_setup.exe") in workflow
    # Each program is signed alone (the SignPath configuration takes one *.exe per zip).
    assert workflow.count("artifact-configuration-slug: windows-executable") == 4
    assert workflow.count("github-action-submit-signing-request@") == 4
    assert "sha256sum -- *.deb *.exe install.sh install.ps1 > SHA256SUMS" in workflow
