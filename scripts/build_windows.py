#!/usr/bin/env python3
"""Build, sync, and install the native Windows distribution of Kira Desktop.

Can be executed either from WSL2 (`uv run python scripts/build_windows.py`) or
natively on Windows (`python scripts/build_windows.py`).
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[1]
# Kira's square icon picture; src/kira/ui/icon.py draws every size of the icon from it.
ICON_PNG = REPO_ROOT / "src" / "kira" / "ui" / "assets" / "kira-icon.png"
ICON_MODULE = REPO_ROOT / "src" / "kira" / "ui" / "icon.py"

# The uv release the installer carries for the documented manual extras (it
# installs nothing during the installation); its archive is verified at build.
UV_VERSION = "0.13.13"
UV_WINDOWS_ARCHIVE = "uv-x86_64-pc-windows-msvc.zip"
UV_WINDOWS_ARCHIVE_SHA256 = "b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a"
UV_WINDOWS_ARCHIVE_URL = (f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/"
                          f"{UV_WINDOWS_ARCHIVE}")
UV_LICENSE = REPO_ROOT / "packaging" / "windows" / "uv-LICENSE-MIT.txt"
# The standalone CPython the installer carries (python-build-standalone, pinned below).
WINDOWS_PYTHON = "3.12.16"


def _detect_windows_user_dirs() -> tuple[Path, Path, Path]:
    """Return (localappdata, appdata, desktop) as host-accessible Paths."""
    if sys.platform == "win32":
        localappdata = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        appdata = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        desktop = Path.home() / "Desktop"
        return localappdata, appdata, desktop

    users_root = Path("/mnt/c/Users")
    skip = {"All Users", "Default", "Default User", "Public", "WsiAccount", "desktop.ini"}
    candidates: list[Path] = []
    if users_root.is_dir():
        for p in sorted(users_root.iterdir()):
            if p.name in skip or p.name.startswith("CodexSandbox"):
                continue
            try:
                if p.is_dir() and (p / "AppData" / "Local").is_dir() and (p / "Desktop").is_dir():
                    candidates.append(p)
            except OSError:
                continue
    if not candidates:
        raise RuntimeError("Impossibile individuare la cartella utente Windows in /mnt/c/Users")
    win_home = candidates[0]
    return (
        win_home / "AppData" / "Local",
        win_home / "AppData" / "Roaming",
        win_home / "Desktop",
    )


def _to_windows_path(path: Path) -> str:
    if sys.platform == "win32":
        return str(path.resolve())
    result = subprocess.run(
        ["wslpath", "-w", str(path.resolve())],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def icon_module() -> ModuleType:
    """src/kira/ui/icon.py, loaded from its file: it needs only Qt, not the application."""
    spec = importlib.util.spec_from_file_location("kira_icon", ICON_MODULE)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {ICON_MODULE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_ico_from_png(png_path: Path, ico_path: Path) -> None:
    """Write the Windows .ico (PNG frames from 16 to 256 pixels) from the square icon picture."""
    icon_module().write_ico(png_path, ico_path)


def _sync_tree(src: Path, dst: Path) -> int:
    """Copy files from src to dst when missing or modified, removing stale files."""
    copied = 0
    dst.mkdir(parents=True, exist_ok=True)
    expected_names: set[str] = set()
    for item in src.iterdir():
        if item.name == "__pycache__" or item.suffix in {".pyc", ".pyo"}:
            continue
        expected_names.add(item.name)
        target = dst / item.name
        if item.is_dir():
            copied += _sync_tree(item, target)
        else:
            src_stat = item.stat()
            need_copy = True
            if target.exists():
                dst_stat = target.stat()
                if dst_stat.st_size == src_stat.st_size and int(dst_stat.st_mtime) >= int(src_stat.st_mtime):
                    need_copy = False
            if need_copy:
                shutil.copy2(item, target)
                copied += 1
    for existing in list(dst.iterdir()):
        if existing.name == "__pycache__" or existing.name.endswith(".egg-info"):
            continue
        if existing.name not in expected_names:
            if existing.is_dir():
                shutil.rmtree(existing, ignore_errors=True)
            else:
                existing.unlink(missing_ok=True)
    return copied


def _write_launchers(install_dir: Path, wsl_repo_win_path: str,
                     python: str = "venv\\Scripts\\python.exe") -> None:
    """launch_kira.pyw, the three command files and bin\\; ``python`` is the console interpreter."""
    # A packaged installation follows no development copy. An empty path must
    # not become Path(""), which is the current directory of whoever starts Kira.
    dev_repo = f"Path({wsl_repo_win_path!r})" if wsl_repo_win_path else "None"
    launch_pyw = install_dir / "launch_kira.pyw"
    launch_pyw.write_text(
        f'''"""Native Windows launcher for Kira Desktop with automatic dev-repo sync."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

INSTALL_DIR = Path(__file__).resolve().parent
APP_DIR = INSTALL_DIR / "app"
# The private Python of an installation made by the installer; absent in a development one.
RUNTIME_DIR = INSTALL_DIR / "runtime" / "Scripts"
# The development copy this installation follows; None when installed from a package.
DEV_REPO: Path | None = {dev_repo}


def _sync_dir(src: Path, dst: Path) -> int:
    changed = 0
    dst.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    for item in src.iterdir():
        if item.name == "__pycache__" or item.suffix in {{".pyc", ".pyo"}}:
            continue
        seen.add(item.name)
        target = dst / item.name
        if item.is_dir():
            changed += _sync_dir(item, target)
        else:
            try:
                s_stat = item.stat()
                if target.exists():
                    t_stat = target.stat()
                    if t_stat.st_size == s_stat.st_size and int(t_stat.st_mtime) >= int(s_stat.st_mtime):
                        continue
                shutil.copy2(item, target)
                changed += 1
            except OSError:
                pass
    for existing in list(dst.iterdir()):
        if existing.name == "__pycache__" or existing.name.endswith(".egg-info"):
            continue
        if existing.name not in seen:
            try:
                if existing.is_dir():
                    shutil.rmtree(existing, ignore_errors=True)
                else:
                    existing.unlink(missing_ok=True)
            except OSError:
                pass
    return changed


def _auto_sync_from_dev_repo() -> bool:
    # Only an explicit absolute development copy is ever followed: a relative
    # one would be whatever folder Kira happens to be started from.
    if DEV_REPO is None or not DEV_REPO.is_absolute():
        return False
    try:
        src_kira = DEV_REPO / "src" / "kira"
        if not src_kira.is_dir():
            return False
        changed = _sync_dir(src_kira, APP_DIR / "src" / "kira")
        for meta in ("pyproject.toml", "README.md", "LICENSE"):
            s_file = DEV_REPO / meta
            t_file = APP_DIR / meta
            if s_file.is_file():
                if not t_file.exists() or int(s_file.stat().st_mtime) > int(t_file.stat().st_mtime):
                    shutil.copy2(s_file, t_file)
                    changed += 1
        return changed > 0
    except OSError:
        return False


def _start_in_bundled_runtime() -> bool:
    """Start the installation's own Python when another interpreter runs this file.

    An earlier Kira restarting after an update runs the new launcher with its
    old interpreter; the installed Kira then starts with its own.
    """
    program = RUNTIME_DIR / "KiraDesktop.exe"
    if not program.is_file():
        return False
    try:
        if Path(sys.executable).resolve().parent == RUNTIME_DIR.resolve():
            return False
    except OSError:
        return False
    subprocess.Popen([str(program), "-I", str(Path(__file__).resolve()), *sys.argv[1:]],
                     cwd=str(INSTALL_DIR), close_fds=True)
    return True


def _remove_previous_environment() -> None:
    """Remove the environment of an earlier installer once nothing runs from it."""
    legacy = INSTALL_DIR / "venv"
    if not (RUNTIME_DIR / "KiraDesktop.exe").is_file() or not (legacy / "pyvenv.cfg").is_file():
        return

    def remove() -> None:
        import time

        time.sleep(30)
        # An extended-length path: that environment can hold paths over 260 characters.
        shutil.rmtree(chr(92) * 2 + "?" + chr(92) + str(legacy), ignore_errors=True)
        for name in ("Kira Desktop.vbs", "setup_windows_env.py"):
            try:
                (INSTALL_DIR / name).unlink(missing_ok=True)
            except OSError:
                pass

    threading.Thread(target=remove, name="kira-remove-previous-environment", daemon=True).start()


def main() -> int:
    if sys.platform == "win32" and _start_in_bundled_runtime():
        return 0
    if sys.platform == "win32":
        _remove_previous_environment()
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Kira.Desktop")
        except Exception:
            pass
    for var in ("WAYLAND_DISPLAY", "DISPLAY", "WSL_DISTRO_NAME", "WSL_INTEROP"):
        os.environ.pop(var, None)
    # The installer ships Kira's bytecode already compiled: nothing is written next to it, so a
    # file left by an earlier start can never stand in for the code of an update.
    sys.dont_write_bytecode = True
    synced_changes = _auto_sync_from_dev_repo()
    src_path = str(APP_DIR / "src")
    if src_path not in sys.path:
        sys.path.insert(0, src_path)
    if synced_changes:
        try:
            import asyncio
            from kira.client import Client
            from kira.domain.paths import Paths

            async def _restart_idle_service() -> None:
                paths = Paths.from_env()
                if not paths.socket.exists():
                    return
                client = Client(paths=paths)
                try:
                    await asyncio.wait_for(client.connect(same_version=False), timeout=1.5)
                    await asyncio.wait_for(client.request("service.shutdown"), timeout=2.5)
                finally:
                    await client.close()

            asyncio.run(_restart_idle_service())
        except Exception:
            pass
    from kira.cli import main as kira_main
    return kira_main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
''',
        encoding="utf-8",
    )

    debug_cmd = install_dir / "Kira Desktop (Console).cmd"
    debug_cmd.write_bytes(
        (
            '@echo off\r\n'
            'cd /d "%~dp0"\r\n'
            f'"%~dp0{python}" -I "%~dp0launch_kira.pyw" %*\r\n'
        ).encode("ascii")
    )

    # `kira` is Kira Terminal; `kira-desktop` is the window (what `kira` was before 0.46), as are
    # the shortcuts and "Kira Desktop (Console).cmd". Every subcommand works with both names.
    cli_cmd = install_dir / "kira.cmd"
    cli_cmd.write_bytes(
        (
            '@echo off\r\n'
            f'"%~dp0{python}" -I "%~dp0launch_kira.pyw" --kira-entry=terminal %*\r\n'
        ).encode("ascii")
    )
    window_cmd = install_dir / "kira-desktop.cmd"
    window_cmd.write_bytes(
        (
            '@echo off\r\n'
            f'"%~dp0{python}" -I "%~dp0launch_kira.pyw" %*\r\n'
        ).encode("ascii")
    )
    # The same two commands in bin\, a folder with nothing else, which the installer puts in
    # the user's PATH: `kira` and `kira-desktop` typed in any new terminal.
    commands = install_dir / "bin"
    commands.mkdir(exist_ok=True)
    for name, entry in (("kira.cmd", " --kira-entry=terminal"), ("kira-desktop.cmd", "")):
        (commands / name).write_bytes(
            (
                '@echo off\r\n'
                f'"%~dp0..\\{python}" -I "%~dp0..\\launch_kira.pyw"{entry} %*\r\n'
            ).encode("ascii")
        )


def _build_branded_executable(install_dir: Path) -> None:
    """Create venv\\Scripts\\KiraDesktop.exe with the Kira PE icon resource."""
    win_python = install_dir / "venv" / "Scripts" / "python.exe"
    if not win_python.is_file():
        return
    win_install = _to_windows_path(install_dir)
    script = f"""
import ctypes, shutil, struct, sys
from ctypes import wintypes
from pathlib import Path

install_dir = Path({win_install!r})
scripts_dir = install_dir / "venv" / "Scripts"
ico_path = install_dir / "kira.ico"
base_dir = Path(sys.base_prefix)

for dll in ("python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
    src = base_dir / dll
    dst = scripts_dir / dll
    if src.exists() and not dst.exists():
        shutil.copy2(src, dst)

kira_exe = scripts_dir / "KiraDesktop.exe"
try:
    shutil.copy2(base_dir / "pythonw.exe", kira_exe)
except PermissionError:
    raise SystemExit(0)

data = bytearray(kira_exe.read_bytes())
pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
magic = struct.unpack_from("<H", data, pe_offset + 24)[0]
dd_offset = pe_offset + 24 + (112 if magic == 0x20B else 96)
sec_dir_offset = dd_offset + 4 * 8
sec_rva, sec_size = struct.unpack_from("<II", data, sec_dir_offset)
if sec_rva and sec_size:
    struct.pack_into("<II", data, sec_dir_offset, 0, 0)
    if sec_rva + sec_size == len(data):
        del data[sec_rva:]
dll_char_offset = pe_offset + 24 + 70
dll_chars = struct.unpack_from("<H", data, dll_char_offset)[0]
struct.pack_into("<H", data, dll_char_offset, dll_chars & ~0x0080)
kira_exe.write_bytes(data)

ico = ico_path.read_bytes()
_, _, count = struct.unpack_from("<HHH", ico, 0)
kernel32 = ctypes.windll.kernel32
kernel32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
kernel32.BeginUpdateResourceW.restype = wintypes.HANDLE
kernel32.UpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.WORD, ctypes.c_void_p, wintypes.DWORD]
kernel32.UpdateResourceW.restype = wintypes.BOOL
kernel32.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
kernel32.EndUpdateResourceW.restype = wintypes.BOOL

h_upd = kernel32.BeginUpdateResourceW(str(kira_exe), False)
if h_upd:
    grp_entries = []
    for i in range(count):
        w, h, colors, res, planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", ico, 6 + i * 16)
        icon_id = i + 1
        img_bytes = ico[offset : offset + size]
        buf = ctypes.create_string_buffer(img_bytes, len(img_bytes))
        kernel32.UpdateResourceW(h_upd, ctypes.cast(3, wintypes.LPCWSTR), ctypes.cast(icon_id, wintypes.LPCWSTR), 1033, buf, len(img_bytes))
        grp_entries.append(struct.pack("<BBBBHHIH", w, h, colors, res, planes, bpp, size, icon_id))
    grp_data = struct.pack("<HHH", 0, 1, count) + b"".join(grp_entries)
    grp_buf = ctypes.create_string_buffer(grp_data, len(grp_data))
    for gid in (1, 2):
        kernel32.UpdateResourceW(h_upd, ctypes.cast(14, wintypes.LPCWSTR), ctypes.cast(gid, wintypes.LPCWSTR), 1033, grp_buf, len(grp_data))
        kernel32.UpdateResourceW(h_upd, ctypes.cast(14, wintypes.LPCWSTR), ctypes.cast(gid, wintypes.LPCWSTR), 0, grp_buf, len(grp_data))
    kernel32.EndUpdateResourceW(h_upd, False)
"""
    subprocess.run([str(win_python), "-c", script], stdin=subprocess.DEVNULL, check=True)


def _create_windows_shortcuts(install_dir: Path, desktop_dir: Path, appdata_dir: Path) -> None:
    win_install = _to_windows_path(install_dir)
    win_exe = f"{win_install}\\venv\\Scripts\\KiraDesktop.exe"
    win_launcher = f"{win_install}\\launch_kira.pyw"
    win_ico = f"{win_install}\\kira.ico"

    shortcuts = [
        _to_windows_path(desktop_dir / "Kira Desktop.lnk"),
        _to_windows_path(appdata_dir / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Kira Desktop.lnk"),
    ]
    ps_lines = ["$ws = New-Object -ComObject WScript.Shell"]
    for lnk in shortcuts:
        ps_lines.extend([
            f"$s = $ws.CreateShortcut('{lnk}')",
            f"$s.TargetPath = '{win_exe}'",
            f'$s.Arguments = \'-I "{win_launcher}"\'',
            f"$s.WorkingDirectory = '{win_install}'",
            f"$s.IconLocation = '{win_ico},0'",
            "$s.Description = 'Kira Desktop'",
            "$s.Save()",
        ])
    powershell = "powershell.exe" if shutil.which("powershell.exe") else "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", "; ".join(ps_lines)],
        stdin=subprocess.DEVNULL,
        check=True,
    )


def _read_version() -> str:
    init_text = (REPO_ROOT / "src" / "kira" / "__init__.py").read_text(encoding="utf-8")
    for line in init_text.splitlines():
        if line.startswith("__version__"):
            return line.split('"')[1]
    return "0.49.0"


# ---------------------------------------------------------------------------
# The Windows installer (--package)
#
# The installer is an NSIS 3 program (zlib licence) compiled on Linux by
# makensis from packaging/windows/kira-desktop.nsi. Its payload is assembled
# here from pinned, verified files only: the source, a standalone CPython of an
# exact version, the hash-locked runtime wheels for win_amd64, uv for the
# documented manual extras, and the licences. Installing it downloads nothing.

PYTHON_STANDALONE_RELEASE = "20261201"
PYTHON_ARCHIVE = (f"cpython-{WINDOWS_PYTHON}+{PYTHON_STANDALONE_RELEASE}"
                  "-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
PYTHON_ARCHIVE_SHA256 = "952f83b16f7e8023bac5e1c48dba9e4c1b9a14d63341eb5433c05869093acb97"
PYTHON_ARCHIVE_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
                      f"{PYTHON_STANDALONE_RELEASE}/" + PYTHON_ARCHIVE.replace("+", "%2B"))
WINDOWS_PACKAGING = REPO_ROOT / "packaging" / "windows"
NSIS_SCRIPT = WINDOWS_PACKAGING / "kira-desktop.nsi"
SETUP_HELPER = WINDOWS_PACKAGING / "kira_setup.py"
INSTALLER_IMAGES = ("installer-welcome.bmp", "installer-header.bmp")
# Multi-size icon of the installer, the shortcuts and KiraDesktop.exe (scripts/render_installer_images.py).
WINDOWS_ICON = WINDOWS_PACKAGING / "kira.ico"
UNINSTALLER_NAME = "Uninstall Kira Desktop.exe"
#: The two editions: Kira Desktop (the window and Kira Terminal) and Kira Terminal alone,
#: without PySide6, shiboken6 and playwright. One is installed at a time, with the same profile.
EDITIONS = ("desktop", "terminal")
PRODUCTS = {"desktop": "Kira Desktop", "terminal": "Kira Terminal"}
#: Command files of the window, left out of Kira Terminal alone.
WINDOW_COMMANDS = ("kira-desktop.cmd", "Kira Desktop (Console).cmd", "bin/kira-desktop.cmd")


def uninstaller_name(edition: str = "desktop") -> str:
    return f"Uninstall {PRODUCTS[edition]}.exe"


def package_name(edition: str = "desktop") -> str:
    return "kira-desktop" if edition == "desktop" else "kira-terminal"


def deb_builder() -> ModuleType:
    """scripts/build_deb.py: the Terminal edition's requirements come from the same lock."""
    spec = importlib.util.spec_from_file_location("kira_build_deb", REPO_ROOT / "scripts" / "build_deb.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load scripts/build_deb.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("kira_build_deb", module)
    spec.loader.exec_module(module)
    return module
# Parts of the standalone Python that Kira never uses: Tk, IDLE, the test
# suite, C headers and import libraries, pip and its bootstrap.
PYTHON_PRUNED_DIRS = ("include", "libs", "tcl", "Scripts", "Lib/tkinter", "Lib/idlelib",
                      "Lib/turtledemo", "Lib/test", "Lib/ensurepip", "Lib/site-packages")
PYTHON_PRUNED_FILES = ("DLLs/_tkinter.pyd", "DLLs/tcl86t.dll", "DLLs/tk86t.dll", "Lib/turtle.py")
# Compiler outputs that some wheels carry by mistake (PySide6 ships CMake object
# folders under qml/Qt/labs): never loaded, and deep enough to pass Windows' path limit.
WHEEL_BUILD_LEFTOVERS = ("objects-Debug", "objects-Release", "objects-RelWithDebInfo", "objects-MinSizeRel")
# Windows paths stay under 260 characters: the installation folder may be as
# long as 259 minus the longest path inside it (the installer enforces that).
WINDOWS_MAX_PATH = 259
# Characters the installation folder can always use (a long user name included).
MIN_INSTALL_ROOM = 90

LICENSE_PREAMBLE_TERMINAL = {
    "it": ("Kira Terminal è software libero, distribuito con la licenza MIT riportata sotto.\r\n\r\n"
           "Il programma di installazione contiene anche componenti di terze parti con le loro "
           "licenze: Python (licenza PSF), le librerie Python elencate in requirements.lock.txt "
           "e uv (MIT). I testi sono nella cartella «licenses» dell'installazione, in "
           "runtime\\LICENSE.txt e nelle cartelle *.dist-info delle librerie."),
    "en": ("Kira Terminal is free software, distributed under the MIT License below.\r\n\r\n"
           "This installer also contains third-party components under their own licenses: "
           "Python (PSF License), the Python libraries listed in requirements.lock.txt and uv "
           "(MIT). Their texts are in the installation's \"licenses\" folder, in "
           "runtime\\LICENSE.txt and in each library's *.dist-info folder."),
}
LICENSE_PREAMBLE = {
    "it": ("Kira Desktop è software libero, distribuito con la licenza MIT riportata sotto.\r\n\r\n"
           "Il programma di installazione contiene anche componenti di terze parti con le loro "
           "licenze: Python (licenza PSF), Qt e PySide6 (LGPLv3), le librerie Python elencate in "
           "requirements.lock.txt e uv (MIT). I testi sono nella cartella «licenses» "
           "dell'installazione, in runtime\\LICENSE.txt e nelle cartelle *.dist-info delle librerie."),
    "en": ("Kira Desktop is free software, distributed under the MIT License below.\r\n\r\n"
           "This installer also contains third-party components under their own licenses: "
           "Python (PSF License), Qt and PySide6 (LGPLv3), the Python libraries listed in "
           "requirements.lock.txt and uv (MIT). Their texts are in the installation's "
           "\"licenses\" folder, in runtime\\LICENSE.txt and in each library's *.dist-info folder."),
}

RT_ICON, RT_GROUP_ICON, RT_VERSION, RT_MANIFEST = 3, 14, 16, 24
IMAGE_FILE_MACHINE_AMD64 = 0x8664


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_verified(cache_dir: Path, url: str, filename: str, sha256: str) -> Path:
    """A pinned build input, downloaded once and always checked against its SHA-256."""
    import urllib.request

    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{sha256}-{filename}"
    if target.is_file() and _sha256(target) == sha256:
        return target
    partial = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=300) as response, partial.open("wb") as stream:  # noqa: S310
        shutil.copyfileobj(response, stream)
    actual = _sha256(partial)
    if actual != sha256:
        partial.unlink()
        raise RuntimeError(f"{filename}: SHA-256 {actual} does not match the pinned {sha256}")
    os.replace(partial, target)
    return target


def fetch_uv_archive(cache_dir: Path, url: str = UV_WINDOWS_ARCHIVE_URL,
                     sha256: str = UV_WINDOWS_ARCHIVE_SHA256) -> Path:
    return fetch_verified(cache_dir, url, UV_WINDOWS_ARCHIVE, sha256)


def fetch_python_archive(cache_dir: Path, url: str = PYTHON_ARCHIVE_URL,
                         sha256: str = PYTHON_ARCHIVE_SHA256) -> Path:
    return fetch_verified(cache_dir, url, PYTHON_ARCHIVE, sha256)


def _stage_uv(stage_dir: Path, archive: Path) -> None:
    import zipfile

    if _sha256(archive) != UV_WINDOWS_ARCHIVE_SHA256:
        raise RuntimeError(f"{archive} is not the pinned uv archive")
    tools = stage_dir / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        (tools / "uv.exe").write_bytes(bundle.read("uv.exe"))
    shutil.copy2(UV_LICENSE, tools / "uv-LICENSE.txt")


def _pruned(relative: str) -> bool:
    return relative in PYTHON_PRUNED_FILES or any(
        relative == folder or relative.startswith(folder + "/") for folder in PYTHON_PRUNED_DIRS)


def _stage_python(runtime_dir: Path, archive: Path) -> None:
    """Unpack the verified standalone CPython into runtime_dir, without the parts Kira never uses."""
    import tarfile

    if _sha256(archive) != PYTHON_ARCHIVE_SHA256:
        raise RuntimeError(f"{archive} is not the pinned Python archive")
    runtime_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as bundle:
        members = []
        for member in bundle.getmembers():
            name = member.name
            if not name.startswith("python/") or ".." in Path(name).parts:
                raise RuntimeError(f"Unexpected entry in the Python archive: {name}")
            relative = name[len("python/"):]
            if not relative or _pruned(relative) or not (member.isfile() or member.isdir()):
                continue
            member.name = relative
            members.append(member)
        bundle.extractall(runtime_dir, members=members, filter="data")
    for required in ("python.exe", "pythonw.exe", "python312.dll", "Lib/os.py"):
        if not (runtime_dir / required).is_file():
            raise RuntimeError(f"The staged Python has no {required}")
    (runtime_dir / "Lib" / "site-packages").mkdir(exist_ok=True)


def _export_requirements(target: Path) -> None:
    """Hash-locked runtime requirements from uv.lock, exported like the .deb lock (no extras)."""
    if shutil.which("uv") is None:
        raise RuntimeError("uv is required to export the hash-locked requirements")
    environment = {**os.environ, "UV_NO_CONFIG": "1"}
    subprocess.run(["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--format",
                    "requirements-txt", "--no-header", "--quiet", "-o", str(target)],
                   cwd=REPO_ROOT, env=environment, stdin=subprocess.DEVNULL, check=True)


def wheel_install_command(requirements: Path, site_packages: Path) -> list[str]:
    """uv installs the win_amd64 wheels of the lock, every one checked against its hash."""
    return ["uv", "pip", "install", "--target", str(site_packages),
            "--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.12",
            "--require-hashes", "--only-binary", ":all:", "--no-deps",
            "--link-mode", "copy", "--no-progress", "-r", str(requirements)]


def _install_wheels(requirements: Path, site_packages: Path, edition: str = "desktop") -> None:
    environment = {**os.environ, "UV_NO_CONFIG": "1"}
    subprocess.run(wheel_install_command(requirements, site_packages), cwd=REPO_ROOT, env=environment,
                   stdin=subprocess.DEVNULL, check=True)
    # Console launchers written for the build machine; Kira starts nothing from them.
    shutil.rmtree(site_packages / "bin", ignore_errors=True)
    for name in WHEEL_BUILD_LEFTOVERS:
        for leftover in sorted(site_packages.rglob(name), reverse=True):
            if leftover.is_dir():
                shutil.rmtree(leftover)
    window = ("PySide6", "shiboken6", "playwright", "greenlet")
    for required in ("PySide6", "playwright", "pydantic_core", "wasmtime", "anthropic", "jiter"):
        if edition == "terminal" and required in window:
            continue
        if not (site_packages / required).is_dir():
            raise RuntimeError(f"The Windows wheels did not install {required}")
    if edition == "terminal":
        leftovers = [name for name in window if (site_packages / name).exists()]
        if leftovers:
            raise RuntimeError(f"Kira Terminal must not hold {leftovers}")


def _compile_bytecode(folders: list[Path]) -> None:
    """Precompile with a CPython 3.12 of the build machine (same bytecode as 3.12.x on Windows)."""
    python = sys.executable if sys.version_info[:2] == (3, 12) else shutil.which("python3.12")
    if not python:
        print("No Python 3.12 on the build machine: Kira compiles its modules at first start.")
        return
    # Some third-party files are examples for other Python versions; compileall reports them only.
    subprocess.run([python, "-I", "-m", "compileall", "-q", "-j", "0", *map(str, folders)],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=False)


# ---- resources of the branded Kira executable

def _version_node(key: str, value: bytes, value_words: int, text: bool,
                  children: list[bytes]) -> bytes:
    body = struct.pack("<HHH", 0, value_words, 1 if text else 0) + (key + "\0").encode("utf-16-le")
    body += b"\0" * (-len(body) % 4) + value
    for child in children:
        body += b"\0" * (-len(body) % 4) + child
    return struct.pack("<H", len(body)) + body[2:]


def version_resource(file_version: str, product_version: str, strings: dict[str, str]) -> bytes:
    """A VS_VERSIONINFO resource (language neutral, Unicode) with these string fields."""
    def numbers(text: str) -> tuple[int, int]:
        parts = [int(part) for part in (text.split(".") + ["0", "0", "0"])[:4]]
        return (parts[0] << 16) | parts[1], (parts[2] << 16) | parts[3]

    file_ms, file_ls = numbers(file_version)
    product_ms, product_ls = numbers(product_version)
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x00010000, file_ms, file_ls, product_ms, product_ls,
                        0x3F, 0, 0x00040004, 1, 0, 0, 0)
    table = [_version_node(key, (value + "\0").encode("utf-16-le"), len(value) + 1, True, [])
             for key, value in strings.items()]
    string_info = _version_node("StringFileInfo", b"", 0, True,
                                [_version_node("000004b0", b"", 0, True, table)])
    var_info = _version_node("VarFileInfo", b"", 0, True,
                             [_version_node("Translation", struct.pack("<HH", 0, 1200), 4, False, [])])
    return _version_node("VS_VERSION_INFO", fixed, len(fixed), False, [string_info, var_info])


def _pe_layout(data: bytes | bytearray) -> dict[str, int]:
    if data[:2] != b"MZ":
        raise RuntimeError("not a Windows executable")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise RuntimeError("no PE header")
    machine, sections, _, _, _, optional_size, _ = struct.unpack_from("<HHIIIHH", data, pe + 4)
    optional = pe + 24
    magic = struct.unpack_from("<H", data, optional)[0]
    return {"pe": pe, "machine": machine, "sections": sections, "optional": optional,
            "optional_size": optional_size, "magic": magic,
            "directories": optional + (112 if magic == 0x20B else 96),
            "table": optional + optional_size}


def pe_resources(data: bytes | bytearray) -> dict[int, list[tuple[int, int, bytes]]]:
    """Every ordinal resource of a PE image as type -> [(name, language, data)]."""
    layout = _pe_layout(data)
    resource_rva, resource_size = struct.unpack_from("<II", data, layout["directories"] + 2 * 8)
    sections = [struct.unpack_from("<IIII", data, layout["table"] + 40 * i + 8)
                for i in range(layout["sections"])]

    def offset(rva: int) -> int:
        for virtual_size, address, raw_size, raw_offset in sections:
            if address <= rva < address + max(virtual_size, raw_size):
                return raw_offset + rva - address
        raise RuntimeError("Resource address outside every section")

    found: dict[int, list[tuple[int, int, bytes]]] = {}
    if not (resource_rva and resource_size):
        return found
    base = offset(resource_rva)

    def entries(directory: int) -> list[tuple[int, int]]:
        named, ids = struct.unpack_from("<HH", data, base + directory + 12)
        return [struct.unpack_from("<II", data, base + directory + 16 + 8 * i) for i in range(named + ids)]

    for kind, kind_target in entries(0):
        if kind & 0x80000000 or not kind_target & 0x80000000:
            continue
        for name, name_target in entries(kind_target & 0x7FFFFFFF):
            if not name_target & 0x80000000:
                continue
            for language, leaf in entries(name_target & 0x7FFFFFFF):
                if leaf & 0x80000000:
                    continue
                rva, size = struct.unpack_from("<II", data, base + leaf)
                found.setdefault(kind, []).append((name & 0x7FFFFFFF, language,
                                                   bytes(data[offset(rva):offset(rva) + size])))
    return found


def resource_section(resources: dict[int, list[tuple[int, int, bytes]]], rva: int) -> bytes:
    """A .rsrc section image at ``rva`` holding ordinal resources type -> [(name, language, data)]."""
    tree: dict[int, dict[int, dict[int, bytes]]] = {}
    for kind, items in resources.items():
        for name, language, payload in items:
            tree.setdefault(kind, {}).setdefault(name, {})[language] = payload
    position = 16 + 8 * len(tree)
    kind_at: dict[int, int] = {}
    for kind in sorted(tree):
        kind_at[kind] = position
        position += 16 + 8 * len(tree[kind])
    name_at: dict[tuple[int, int], int] = {}
    for kind in sorted(tree):
        for name in sorted(tree[kind]):
            name_at[(kind, name)] = position
            position += 16 + 8 * len(tree[kind][name])
    leaves = [(kind, name, language) for kind in sorted(tree) for name in sorted(tree[kind])
              for language in sorted(tree[kind][name])]
    entry_at = {}
    for leaf in leaves:
        entry_at[leaf] = position
        position += 16
    data_at = {}
    for leaf in leaves:
        position = (position + 7) & ~7
        data_at[leaf] = position
        position += len(tree[leaf[0]][leaf[1]][leaf[2]])
    image = bytearray((position + 7) & ~7)

    def directory(at: int, children: list[tuple[int, int]]) -> None:
        struct.pack_into("<IIHHHH", image, at, 0, 0, 0, 0, 0, len(children))
        for index, (identifier, target) in enumerate(children):
            struct.pack_into("<II", image, at + 16 + 8 * index, identifier, target)

    directory(0, [(kind, 0x80000000 | kind_at[kind]) for kind in sorted(tree)])
    for kind in sorted(tree):
        directory(kind_at[kind], [(name, 0x80000000 | name_at[(kind, name)]) for name in sorted(tree[kind])])
        for name in sorted(tree[kind]):
            directory(name_at[(kind, name)], [(language, entry_at[(kind, name, language)])
                                              for language in sorted(tree[kind][name])])
    for leaf in leaves:
        payload = tree[leaf[0]][leaf[1]][leaf[2]]
        struct.pack_into("<IIII", image, entry_at[leaf], rva + data_at[leaf], len(payload), 0, 0)
        image[data_at[leaf]:data_at[leaf] + len(payload)] = payload
    return bytes(image)


def brand_executable(source: Path, target: Path, ico_path: Path, strings: dict[str, str],
                     file_version: str, product_version: str) -> None:
    """Copy a Windows GUI program with Kira's icon and version information.

    The original resources stay in the file unused; a new section carries the
    icon, the version information and the program's own manifest, and the
    resource directory points to it. Nothing else in the program changes.
    """
    data = bytearray(source.read_bytes())
    layout = _pe_layout(data)
    if layout["magic"] != 0x20B or layout["machine"] != IMAGE_FILE_MACHINE_AMD64:
        raise RuntimeError(f"{source.name} is not an x64 program")
    security = struct.unpack_from("<II", data, layout["directories"] + 4 * 8)
    if any(security):
        raise RuntimeError(f"{source.name} is signed: its signature would no longer match")
    optional, table, count = layout["optional"], layout["table"], layout["sections"]
    section_alignment, file_alignment = struct.unpack_from("<II", data, optional + 32)
    headers_size = struct.unpack_from("<I", data, optional + 60)[0]
    header_at = table + 40 * count
    if header_at + 40 > headers_size or any(data[header_at:header_at + 40]):
        raise RuntimeError(f"{source.name} has no room for another section header")
    end = 0
    raw_end = 0
    for index in range(count):
        virtual_size, address, raw_size, raw_offset = struct.unpack_from("<IIII", data, table + 40 * index + 8)
        end = max(end, address + max(virtual_size, raw_size))
        raw_end = max(raw_end, raw_offset + raw_size)
    if raw_end != len(data):
        raise RuntimeError(f"{source.name} carries data after its last section")

    def align(value: int, alignment: int) -> int:
        return (value + alignment - 1) // alignment * alignment

    manifests = pe_resources(data).get(RT_MANIFEST, [])
    if not manifests:
        raise RuntimeError(f"{source.name} has no manifest")
    ico = ico_path.read_bytes()
    _reserved, kind, frames = struct.unpack_from("<HHH", ico, 0)
    if kind != 1 or not frames:
        raise ValueError(f"Not an icon file: {ico_path}")
    icons: list[tuple[int, int, bytes]] = []
    group = struct.pack("<HHH", 0, 1, frames)
    for index in range(frames):
        width, height, colors, _r, planes, bits, size, offset = struct.unpack_from("<BBBBHHII", ico, 6 + 16 * index)
        icons.append((index + 1, 1033, ico[offset:offset + size]))
        group += struct.pack("<BBBBHHIH", width, height, colors, 0, planes, bits, size, index + 1)
    resources = {
        RT_ICON: icons,
        RT_GROUP_ICON: [(1, 1033, group)],
        RT_VERSION: [(1, 1033, version_resource(file_version, product_version, strings))],
        RT_MANIFEST: manifests,
    }
    rva = align(end, section_alignment)
    section = resource_section(resources, rva)
    raw_offset = align(len(data), file_alignment)
    raw_size = align(len(section), file_alignment)
    struct.pack_into("<8sIIIIIIHHI", data, header_at, b".kira", len(section), rva, raw_size, raw_offset,
                     0, 0, 0, 0, 0x40000040)
    struct.pack_into("<H", data, layout["pe"] + 6, count + 1)
    struct.pack_into("<I", data, optional + 56, align(rva + len(section), section_alignment))
    initialized = struct.unpack_from("<I", data, optional + 8)[0]
    struct.pack_into("<I", data, optional + 8, initialized + raw_size)
    struct.pack_into("<II", data, layout["directories"] + 2 * 8, rva, len(section))
    struct.pack_into("<I", data, optional + 64, 0)  # checksum: not checked for programs
    data.extend(b"\0" * (raw_offset - len(data)))
    data.extend(section + b"\0" * (raw_size - len(section)))
    target.write_bytes(bytes(data))


def installer_properties(executable: Path) -> dict[str, object]:
    """Architecture and resource types of a built program, read from its PE headers.

    Nothing is executed. ``manifest`` is the embedded RT_MANIFEST text, if any.
    """
    data = executable.read_bytes()
    try:
        layout = _pe_layout(data)
        resources = pe_resources(data)
    except (RuntimeError, struct.error) as error:
        raise RuntimeError(f"{executable}: {error}") from error
    manifests = resources.get(RT_MANIFEST, [])
    return {"machine": layout["machine"], "pe32_plus": layout["magic"] == 0x20B,
            "resource_types": sorted(resources),
            "manifest": manifests[0][2].decode("utf-8", "replace") if manifests else None}


def verify_installer(executable: Path) -> None:
    """Refuse a program that Windows would elevate or run as a 32-bit program."""
    properties = installer_properties(executable)
    problems = []
    if properties["machine"] != IMAGE_FILE_MACHINE_AMD64 or not properties["pe32_plus"]:
        problems.append("it is not a 64-bit (PE32+, x64) executable")
    manifest = properties["manifest"]
    if not isinstance(manifest, str) or 'level="asInvoker"' not in manifest:
        problems.append("it has no embedded asInvoker manifest")
    for resource_type, label in ((RT_GROUP_ICON, "icon"), (RT_VERSION, "version information")):
        if resource_type not in properties["resource_types"]:  # type: ignore[operator]
            problems.append(f"it has no {label}")
    if problems:
        raise RuntimeError(f"Windows program {executable.name} is not releasable: " + "; ".join(problems))


def _write_license_texts(folder: Path, edition: str = "desktop") -> dict[str, Path]:
    """The license page text per language: a short note, then Kira's MIT license."""
    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
    paths = {}
    preambles = LICENSE_PREAMBLE if edition == "desktop" else LICENSE_PREAMBLE_TERMINAL
    for language, preamble in preambles.items():
        path = folder / f"license-{language}.txt"
        # UTF-8 with a byte order mark: what NSIS reads as Unicode text.
        path.write_bytes(b"\xef\xbb\xbf" + (preamble + "\r\n\r\n" + license_text).encode("utf-8"))
        paths[language] = path
    return paths


def _find_makensis() -> list[str]:
    command = os.environ.get("MAKENSIS") or shutil.which("makensis")
    if not command:
        raise RuntimeError("makensis (NSIS 3.08 or newer) is required: sudo apt-get install nsis")
    return [command]


def place_edition(stage_dir: Path, edition: str = "desktop") -> None:
    """The «edition» file next to launch_kira.pyw; Kira Terminal alone keeps only `kira`."""
    if edition == "terminal":
        for name in WINDOW_COMMANDS:
            (stage_dir / name).unlink()
    # The single word the application reads to know which edition it is.
    (stage_dir / "edition").write_text(edition, encoding="ascii")


def edition_requirements(target: Path, edition: str = "desktop") -> None:
    """The runtime lock for this edition: Kira Terminal leaves out what only the window needs."""
    _export_requirements(target)
    if edition == "terminal":
        builder = deb_builder()
        builder.edition_requirements(builder.EDITIONS["terminal"], target, target)


def _stage_payload(stage_dir: Path, work_dir: Path, ico_path: Path, version: str,
                   edition: str = "desktop") -> None:
    downloads = REPO_ROOT / "build" / "downloads"
    runtime = stage_dir / "runtime"
    product = PRODUCTS[edition]
    _stage_python(runtime, fetch_python_archive(downloads))
    requirements = stage_dir / "requirements.lock.txt"
    edition_requirements(requirements, edition)
    _install_wheels(requirements, runtime / "Lib" / "site-packages", edition)
    # The venv layout of Windows: the programs in Scripts\ with the interpreter DLLs, the
    # pyvenv.cfg the installer writes in runtime\ (its folder is only known then). That
    # keeps sys.prefix on runtime\ and leaves out the user's own site-packages.
    scripts = runtime / "Scripts"
    scripts.mkdir()
    for name in ("python.exe", "pythonw.exe", "python312.dll", "python3.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copy2(runtime / name, scripts / name)
    # The same program name in both editions (launch_kira.pyw and the installer look for it).
    brand_executable(runtime / "pythonw.exe", scripts / "KiraDesktop.exe", ico_path,
                     {"CompanyName": "Kira Desktop", "FileDescription": product,
                      "ProductName": product, "ProductVersion": version,
                      "FileVersion": WINDOWS_PYTHON, "InternalName": "KiraDesktop",
                      "OriginalFilename": "KiraDesktop.exe",
                      "LegalCopyright": "Python: Copyright (c) Python Software Foundation. "
                                        f"{product}: MIT License.",
                      "Comments": f"Python {WINDOWS_PYTHON} (pythonw) with the {product} icon"},
                     WINDOWS_PYTHON, version)

    app = stage_dir / "app"
    _sync_tree(REPO_ROOT / "src", app / "src")
    for meta in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(REPO_ROOT / meta, app / meta)
    shutil.copy2(ico_path, app / "src" / "kira" / "ui" / "assets" / "kira.ico")
    shutil.copy2(SETUP_HELPER, app / "kira_setup.py")
    _compile_bytecode([runtime / "Lib", app / "src"])

    shutil.copy2(ico_path, stage_dir / "kira.ico")
    _write_launchers(stage_dir, "", python="runtime\\Scripts\\python.exe")
    place_edition(stage_dir, edition)
    _stage_uv(stage_dir, fetch_uv_archive(downloads))
    shutil.copytree(REPO_ROOT / "packaging" / "licenses", stage_dir / "licenses",
                    ignore=shutil.ignore_patterns(*deb_builder().license_patterns(edition, "windows")))
    shutil.copy2(runtime / "LICENSE.txt", stage_dir / "licenses" / "Python-LICENSE.txt")
    # The native libraries in that Python (OpenSSL, SQLite, libffi, XZ, bzip2, zlib, expat,
    # mpdecimal), taken from the full archive of the same python-build-standalone release.
    for text in sorted((WINDOWS_PACKAGING / "python-licenses").glob("LICENSE.*.txt")):
        shutil.copy2(text, stage_dir / "licenses" / f"Python-{text.name}")


def _installed_length(stage_dir: Path, path: Path) -> int:
    relative = path.relative_to(stage_dir).as_posix()
    top = relative.split("/", 1)[0]
    extra = len(".new") if top in ("runtime", "app") else 0
    return 1 + len(relative) + extra


def longest_installed_path(stage_dir: Path) -> int:
    """Length of the longest path under the installation folder, counting the separator
    and the ".new" suffix of the folders an update unpacks first."""
    return max((_installed_length(stage_dir, path) for path in stage_dir.rglob("*")), default=0)


def drop_long_bytecode(stage_dir: Path) -> list[str]:
    """Remove the precompiled .pyc files whose path would leave less than MIN_INSTALL_ROOM
    characters for the installation folder (deep type modules of the anthropic library).
    Python compiles those few modules in memory when they are imported."""
    limit = WINDOWS_MAX_PATH - MIN_INSTALL_ROOM
    dropped = []
    for path in sorted(stage_dir.rglob("*.pyc")):
        if _installed_length(stage_dir, path) > limit:
            dropped.append(path.relative_to(stage_dir).as_posix())
            path.unlink()
    return dropped


def makensis_command(version: str, stage_dir: Path, work_dir: Path, output_exe: Path,
                     signed_uninstaller: Path | None = None, edition: str = "desktop") -> list[str]:
    licenses = {language: work_dir / "nsis" / f"license-{language}.txt" for language in ("it", "en")}
    room = WINDOWS_MAX_PATH - longest_installed_path(stage_dir)
    if room < MIN_INSTALL_ROOM:
        raise RuntimeError(f"Paths inside the installation are too long: only {room} characters "
                           "would be left for the installation folder")
    defines = {
        "VERSION": version, "PYTHON_VERSION": WINDOWS_PYTHON, "STAGE": str(stage_dir),
        "OUTFILE": str(output_exe), "OUTNAME": output_exe.name, "ASSETS": str(WINDOWS_PACKAGING),
        "ICON": str(work_dir / "kira.ico"), "LICENSE_IT": str(licenses["it"]),
        "LICENSE_EN": str(licenses["en"]), "MAX_INSTDIR_LENGTH": str(room), "EDITION": edition,
    }
    if signed_uninstaller is not None:
        defines["SIGNED_UNINSTALLER"] = str(signed_uninstaller)
    else:
        defines["UNINSTALLER_EXPORT"] = str(work_dir / "uninstaller" / uninstaller_name(edition))
    return [*_find_makensis(), "-V2", "-INPUTCHARSET", "UTF8",
            *(f"-D{key}={value}" for key, value in defines.items()), str(NSIS_SCRIPT)]


def installer_work_dir(edition: str = "desktop") -> Path:
    return REPO_ROOT / "build" / ("windows-installer" if edition == "desktop" else f"windows-installer-{edition}")


def _build_windows_installer(output_exe: Path, *, signed_uninstaller: Path | None = None,
                             edition: str = "desktop") -> Path:
    """Build kira-desktop_<version>_windows_amd64_setup.exe (or kira-terminal_…) with NSIS.

    Without ``signed_uninstaller`` the payload is staged from scratch and the
    uninstaller NSIS generates is also left in build/windows-installer/uninstaller/
    (build/windows-installer-terminal/ for Kira Terminal) for signing. With it, the
    staged payload is reused and that (signed) uninstaller is the one the installer writes.
    """
    version = _read_version()
    work_dir = installer_work_dir(edition)
    stage_dir = work_dir / "stage"
    ico_path = work_dir / "kira.ico"
    if signed_uninstaller is None:
        if work_dir.exists():
            shutil.rmtree(work_dir)
        stage_dir.mkdir(parents=True)
        (work_dir / "nsis").mkdir()
        (work_dir / "uninstaller").mkdir()
        shutil.copy2(WINDOWS_ICON, ico_path)
        _stage_payload(stage_dir, work_dir, ico_path, version, edition)
        dropped = drop_long_bytecode(stage_dir)
        if dropped:
            print(f"Left out {len(dropped)} precompiled files with too long a path; "
                  "Python compiles those modules when they are imported.")
        _write_license_texts(work_dir / "nsis", edition)
    elif not (stage_dir / "runtime" / "Scripts" / "KiraDesktop.exe").is_file():
        raise RuntimeError("Build the installer once without --signed-uninstaller first")
    else:
        signed_uninstaller = signed_uninstaller.resolve()
        if not signed_uninstaller.is_file():
            raise RuntimeError(f"{signed_uninstaller} does not exist")
    output_exe = output_exe.resolve()
    output_exe.parent.mkdir(parents=True, exist_ok=True)
    output_exe.unlink(missing_ok=True)
    subprocess.run(makensis_command(version, stage_dir, work_dir, output_exe, signed_uninstaller, edition),
                   cwd=REPO_ROOT, stdin=subprocess.DEVNULL, check=True)
    verify_installer(output_exe)
    if signed_uninstaller is None:
        verify_installer(work_dir / "uninstaller" / uninstaller_name(edition))
    return output_exe


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync and build native Windows Kira Desktop.")
    parser.add_argument("--no-shortcuts", action="store_true", help="Skip creating Desktop and Start Menu shortcuts.")
    parser.add_argument("--package", action="store_true", help="Build standalone dist/kira-desktop_<version>_windows_amd64_setup.exe installer "
                        "(published as kira-desktop_windows_amd64_setup.exe).")
    parser.add_argument("--edition", choices=EDITIONS, default="desktop",
                        help="With --package: terminal builds kira-terminal_<version>_windows_amd64_setup.exe "
                             "(published as kira-terminal_windows_amd64_setup.exe).")
    parser.add_argument("--output", type=Path, default=None, help="Custom output path for --package.")
    parser.add_argument("--signed-uninstaller", type=Path, default=None,
                        help="With --package: rebuild from the staged payload with this signed uninstaller.")
    args = parser.parse_args()

    if args.package:
        version = _read_version()
        out_path = args.output or (REPO_ROOT / "dist" / f"{package_name(args.edition)}_{version}_windows_amd64_setup.exe")
        built = _build_windows_installer(out_path, signed_uninstaller=args.signed_uninstaller,
                                         edition=args.edition)
        print(f"Installer Windows generato: {built} ({built.stat().st_size} byte)")
        return 0

    localappdata, appdata, desktop = _detect_windows_user_dirs()
    install_dir = localappdata / "Programs" / "Kira Desktop"
    app_dir = install_dir / "app"
    install_dir.mkdir(parents=True, exist_ok=True)
    app_dir.mkdir(parents=True, exist_ok=True)

    win_python = install_dir / "venv" / "Scripts" / "python.exe"
    if win_python.is_file() and (app_dir / "src").is_dir():
        print("[0/4] Arresto di un eventuale servizio Windows inattivo prima della sincronizzazione ...")
        win_src = _to_windows_path(app_dir / "src")
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            subprocess.run(
                [
                    str(win_python),
                    "-I",
                    "-c",
                    "import os, sys; "
                    "[os.environ.pop(k, None) for k in ('WAYLAND_DISPLAY','DISPLAY','WSL_DISTRO_NAME','WSL_INTEROP')]; "
                    f"sys.path.insert(0, r'{win_src}'); "
                    "from kira.cli import main; raise SystemExit(main(['stop-service']))",
                ],
                stdin=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )

    print(f"[1/4] Sincronizzazione sorgenti in {app_dir} ...")
    copied = _sync_tree(REPO_ROOT / "src", app_dir / "src")
    for meta in ("pyproject.toml", "README.md", "LICENSE"):
        src_meta = REPO_ROOT / meta
        if src_meta.is_file():
            shutil.copy2(src_meta, app_dir / meta)
    print(f"      File aggiornati: {copied}")

    print("[2/4] Generazione icona nativa Windows (kira.ico), eseguibile KiraDesktop.exe e launcher ...")
    _write_ico_from_png(ICON_PNG, install_dir / "kira.ico")
    _write_ico_from_png(ICON_PNG, app_dir / "src" / "kira" / "ui" / "assets" / "kira.ico")
    _build_branded_executable(install_dir)
    wsl_repo_win = _to_windows_path(REPO_ROOT)
    _write_launchers(install_dir, wsl_repo_win)

    print("[3/4] Compilazione traduzioni Qt (.qm) e verifica motore browser su Windows ...")
    win_python = install_dir / "venv" / "Scripts" / "python.exe"
    if win_python.is_file():
        subprocess.run(
            [
                str(win_python),
                "-c",
                "import kira; from kira.ui.language_catalog import load_catalog, native_labels; "
                "from kira.ui.translation_compiler import compiled_catalog; "
                "p = compiled_catalog('en', load_catalog('en'), native_labels('en')); "
                "print('      Traduzione compilata:', p); "
                "from kira.domain.paths import Paths; "
                "from kira.tools.browser import engine_available; "
                "from kira.tools.browser_install import install_browser; "
                "paths = Paths.from_env(); "
                "avail = engine_available(paths.data / 'browser-engine'); "
                "print('      Motore browser isolato già presente:', avail); "
                "rc = 0 if avail else install_browser(paths); "
                "print('      Stato installazione browser:', rc, 'disponibile:', engine_available(paths.data / 'browser-engine'))",
            ],
            stdin=subprocess.DEVNULL,
            check=True,
        )

    if not args.no_shortcuts:
        print("[4/4] Creazione collegamenti su Desktop e Menu Start di Windows ...")
        _create_windows_shortcuts(install_dir, desktop, appdata)
    print("Completato! Kira Desktop per Windows è pronto.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
