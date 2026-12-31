"""Portable failure injection for installed runtime swaps and missing Ubuntu launchers."""

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"
NSIS = (PACKAGING / "windows/kira-desktop.nsi").read_text(encoding="utf-8")


def swap(folders, faults=(), invalid=False, startup=True):
    """Trace the swap's actual NSIS labels and moves on an in-memory folder map."""
    body = NSIS.split("Function SwapFolders\n", 1)[1].split("FunctionEnd", 1)[0]
    lines = [line.strip() for line in body.splitlines() if line.strip() and not line.strip().startswith(";")]
    labels = {line[:-1]: i for i, line in enumerate(lines) if line.endswith(":")}
    error = False
    update = True
    i = 0
    for _ in range(80):
        line = lines[i]
        i += 1
        args = line.replace('"$INSTDIR\\', '').replace('"', '').split()
        if line.endswith(":") or line.startswith(("StrCpy $0", "StrCpy $SwapFailure")):
            continue
        if line == "ClearErrors":
            error = False
        elif args[0] == "IfFileExists":
            folder = args[1].split("\\")[0]
            target = args[2] if folder in folders else args[3]
            if target != "0":
                i = labels[target]
        elif args[0] == "Rename":
            src, dst = args[1:]
            assert src in folders and dst not in folders
            error = src in faults
            if not error:
                folders[dst] = folders.pop(src)
        elif args[0] == "IfErrors":
            if error:
                i = labels[args[1]]
            error = False
        elif line.startswith("${IfNot}"):
            assert "KiraDesktop.exe" in line and "__init__.py" in lines[i]
            i = i + 1 if invalid else lines.index("${EndIf}", i)
        elif line == "${EndIf}":
            continue
        elif args[0] == "Goto":
            i = labels[args[1]]
        elif args[0] == "RMDir":
            folders.pop(args[2], None)
        elif line == "StrCpy $Update 0":
            update = False
        elif line == "Call VerifyStartup":
            error = not startup and "runtime.old" in folders and "app.old" in folders
        elif line == "Call Fail":
            return "restored" if update else "recovery"
        elif line == "Return":
            return "installed"
        else:
            pytest.fail(f"Unknown swap instruction: {line}")
    pytest.fail("The swap did not return")


@pytest.mark.parametrize("old", [{}, {"app": 1}, {"app": 1, "runtime": 1}])
def test_folder_swap_rolls_back_each_failed_move(old):
    initial = {**old, "app.new": 2, "runtime.new": 2}
    for fault in initial:
        folders = initial.copy()
        assert swap(folders, faults={fault}) == "restored"
        assert folders == old
    broken = initial.copy()
    assert swap(broken, invalid=True) == "restored"
    assert broken == old
    complete = initial.copy()
    assert swap(complete) == "installed"
    assert complete == {"app": 2, "runtime": 2}


def test_incomplete_rollback_preserves_backup_and_prevents_relaunch():
    folders = {"app": 1, "runtime": 1, "app.new": 2, "runtime.new": 2}
    assert swap(folders, faults={"app.new", "runtime.old"}) == "recovery"
    assert folders["runtime.old"] == folders["app"] == 1
    section = NSIS.split('Section "-${PRODUCT}"', 1)[1].split("Call RemoveOtherEdition", 1)[0]
    assert '"$INSTDIR\\runtime.old\\*.*"' in section and '"$INSTDIR\\app.old\\*.*"' in section
    assert "StrCpy $Update 0" in section and "$(ErrorRecovery)" in section


@pytest.mark.skipif(os.name != "posix" or not shutil.which("sh"), reason="POSIX shell required")
@pytest.mark.parametrize("edition", ["desktop", "terminal"])
@pytest.mark.parametrize("active", [True, False])
def test_missing_launcher_never_skips_an_active_service(tmp_path, edition, active):
    text = (PACKAGING / "install/install.sh").read_text(encoding="utf-8")
    stop = re.search(r"^stop_installed\(\) \{.*?^\}", text, re.M | re.S)
    assert stop
    # Simulate one process and an empty PATH. Do not query or stop any running service.
    script = stop.group().replace("/proc/[0-9]*", "fixture")
    harness = """
check_closed() { :; }
process_kind() { printf '%s' "$KIND"; }
m() { printf '%s' "$1"; }
fail() { echo "$1"; exit 1; }
REPLACING=''
"""
    result = subprocess.run([shutil.which("sh"), "-eu", "-c", harness + script + "\nstop_installed"],
                            env={"PATH": str(tmp_path), "INSTALLED": edition, "KIND": "service" if active else ""},
                            text=True, capture_output=True)
    assert result.returncode == int(active), result.stderr
    assert result.stdout.strip() == ("not_stopped" if active else "")


@pytest.mark.skipif(os.name != "posix" or not (os.environ.get("MAKENSIS") or shutil.which("makensis")),
                    reason="requires the NSIS compiler on a POSIX build host")
@pytest.mark.parametrize("edition", ["desktop", "terminal"])
def test_swap_compiles_in_both_installers_without_downloads(tmp_path, edition):
    from scripts import build_windows as build

    # Compile the actual installer with inert payload markers. No runtime, dependencies or network.
    stage = tmp_path / "stage"
    for file in ("runtime/Scripts/KiraDesktop.exe", "app/src/kira/__init__.py", "app/kira_setup.py",
                 "launch_kira.pyw", "kira.cmd", "kira-desktop.cmd", "Kira Desktop (Console).cmd",
                 "requirements.lock.txt", "edition", "bin/kira.cmd", "bin/kira-desktop.cmd",
                 "licenses/test.txt", "tools/uv.exe", "tools/uv-LICENSE.txt"):
        marker = stage / file
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_bytes(b"fixture")
    shutil.copyfile(build.WINDOWS_ICON, stage / "kira.ico")
    shutil.copyfile(build.WINDOWS_ICON, tmp_path / "kira.ico")
    (tmp_path / "uninstaller").mkdir()
    (tmp_path / "nsis").mkdir()
    for lang in ("it", "en"):
        (tmp_path / "nsis" / f"license-{lang}.txt").write_text("Fixture")
    output = tmp_path / "setup.exe"
    subprocess.run(build.makensis_command("1.2.3", stage, tmp_path, output, edition=edition), check=True)
    for executable in (output, tmp_path / "uninstaller" / build.uninstaller_name(edition)):
        assert build.installer_properties(executable)["pe32_plus"]


def test_failed_first_launch_restores_both_folders_before_any_registration():
    initial = {"app": 1, "runtime": 1, "app.new": 2, "runtime.new": 2}
    restored = initial.copy()
    assert swap(restored, startup=False) == "restored"
    assert restored == {"app": 1, "runtime": 1}
    broken = initial.copy()
    assert swap(broken, startup=False, faults={"app.old"}) == "recovery"
    assert broken["app.old"] == broken["runtime.old"] == 1
    body = NSIS.split("Function SwapFolders", 1)[1].split("FunctionEnd", 1)[0]
    assert body.index("Call VerifyStartup") < body.index('RMDir /r "$INSTDIR\\runtime.old"')
    section = NSIS.split('Section "-${PRODUCT}"', 1)[1].split("SectionEnd", 1)[0]
    assert section.index("Call SwapFolders") < section.index("Call WriteRegistry")
    probe = NSIS.split("Function VerifyStartup", 1)[1].split("FunctionEnd", 1)[0]
    assert "verify-start" in probe and "IfErrors rejected" in probe and "SetErrors" in probe
