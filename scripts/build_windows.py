#!/usr/bin/env python3
"""Build, sync, and install the native Windows distribution of Kira Desktop.

Can be executed either from WSL2 (`uv run python scripts/build_windows.py`) or
natively on Windows (`python scripts/build_windows.py`).
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ICON_PNG = REPO_ROOT / "src" / "kira" / "ui" / "assets" / "kira-mascot.png"

# The uv release the installer carries; its archive is verified before use.
UV_VERSION = "0.12.23"
UV_WINDOWS_ARCHIVE = "uv-x86_64-pc-windows-msvc.zip"
UV_WINDOWS_ARCHIVE_SHA256 = "75d05de6762778c31ee183398de7dd15093fad0ed90b1f236d8205ea5ec00c90"
UV_WINDOWS_ARCHIVE_URL = (f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/"
                          f"{UV_WINDOWS_ARCHIVE}")
UV_LICENSE = REPO_ROOT / "packaging" / "windows" / "uv-LICENSE-MIT.txt"
# The Python of a first install: uv verifies its own downloads of this build.
WINDOWS_PYTHON = "3.12.15"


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


def _write_ico_from_png(png_path: Path, ico_path: Path) -> None:
    """Write a multi-resolution Windows .ico container (16..256 px PNG frames)."""
    png_bytes = png_path.read_bytes()
    if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Not a valid PNG file: {png_path}")
    frames: list[tuple[int, bytes]] = []
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PySide6.QtGui import QImage

        img = QImage(str(png_path))
        if not img.isNull():
            for size in (16, 24, 32, 48, 64, 128, 256):
                scaled = img.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                scaled.save(buf, b"PNG")
                buf.close()
                frames.append((size, bytes(ba.data())))
    except Exception:
        pass

    if not frames:
        width, _height = struct.unpack(">II", png_bytes[16:24])
        frames.append((min(width, 256), png_bytes))

    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    dirents: list[bytes] = []
    payloads: list[bytes] = []
    for size, data in frames:
        dim = 0 if size >= 256 else size
        dirents.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        payloads.append(data)
        offset += len(data)
    ico_path.parent.mkdir(parents=True, exist_ok=True)
    ico_path.write_bytes(header + b"".join(dirents) + b"".join(payloads))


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


def _write_launchers(install_dir: Path, wsl_repo_win_path: str) -> None:
    # A packaged installation follows no development copy. An empty path must
    # not become Path(""), which is the current directory of whoever starts Kira.
    dev_repo = f"Path({wsl_repo_win_path!r})" if wsl_repo_win_path else "None"
    launch_pyw = install_dir / "launch_kira.pyw"
    launch_pyw.write_text(
        f'''"""Native Windows launcher for Kira Desktop with automatic dev-repo sync."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

INSTALL_DIR = Path(__file__).resolve().parent
APP_DIR = INSTALL_DIR / "app"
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


def main() -> int:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Kira.Desktop")
        except Exception:
            pass
    for var in ("WAYLAND_DISPLAY", "DISPLAY", "WSL_DISTRO_NAME", "WSL_INTEROP"):
        os.environ.pop(var, None)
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

    vbs_path = install_dir / "Kira Desktop.vbs"
    vbs_content = (
        'Set fso = CreateObject("Scripting.FileSystemObject")\r\n'
        'baseDir = fso.GetParentFolderName(WScript.ScriptFullName)\r\n'
        'kiraExe = baseDir & "\\venv\\Scripts\\KiraDesktop.exe"\r\n'
        'If Not fso.FileExists(kiraExe) Then\r\n'
        '    kiraExe = baseDir & "\\venv\\Scripts\\pythonw.exe"\r\n'
        'End If\r\n'
        'launcher = baseDir & "\\launch_kira.pyw"\r\n'
        'Set shell = CreateObject("WScript.Shell")\r\n'
        'shell.CurrentDirectory = baseDir\r\n'
        'shell.Run Chr(34) & kiraExe & Chr(34) & " -I " & Chr(34) & launcher & Chr(34), 0, False\r\n'
    )
    vbs_path.write_bytes(vbs_content.encode("ascii"))

    debug_cmd = install_dir / "Kira Desktop (Console).cmd"
    debug_cmd.write_bytes(
        (
            '@echo off\r\n'
            'cd /d "%~dp0"\r\n'
            '"%~dp0venv\\Scripts\\python.exe" -I "%~dp0launch_kira.pyw" %*\r\n'
        ).encode("ascii")
    )

    cli_cmd = install_dir / "kira.cmd"
    cli_cmd.write_bytes(
        (
            '@echo off\r\n'
            '"%~dp0venv\\Scripts\\python.exe" -I "%~dp0launch_kira.pyw" %*\r\n'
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
    return "0.32.4"


def _write_post_install_script(target_dir: Path) -> None:
    (target_dir / "setup_windows_env.py").write_text(
        '''"""Post-install environment setup for Kira Desktop on Windows."""

from __future__ import annotations

import ctypes
import shutil
import struct
import sys
from ctypes import wintypes
from pathlib import Path

INSTALL_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = INSTALL_DIR / "venv" / "Scripts"
ICO_PATH = INSTALL_DIR / "kira.ico"


def patch_kira_executable() -> None:
    base_dir = Path(sys.base_prefix)
    for dll in ("python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        src = base_dir / dll
        dst = SCRIPTS_DIR / dll
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
    kira_exe = SCRIPTS_DIR / "KiraDesktop.exe"
    try:
        shutil.copy2(base_dir / "pythonw.exe", kira_exe)
    except PermissionError:
        return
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

    if not ICO_PATH.is_file():
        return
    ico = ICO_PATH.read_bytes()
    _, _, count = struct.unpack_from("<HHH", ico, 0)
    kernel32 = ctypes.windll.kernel32
    kernel32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    kernel32.BeginUpdateResourceW.restype = wintypes.HANDLE
    kernel32.UpdateResourceW.argtypes = [
        wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.WORD, ctypes.c_void_p, wintypes.DWORD,
    ]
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


def compile_translations() -> None:
    src_dir = str(INSTALL_DIR / "app" / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    try:
        from kira.ui.language_catalog import load_catalog, native_labels
        from kira.ui.translation_compiler import compiled_catalog

        compiled_catalog("en", load_catalog("en"), native_labels("en"))
    except Exception:
        pass


def ensure_browser_engine() -> None:
    src_dir = str(INSTALL_DIR / "app" / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    try:
        from kira.domain.paths import Paths
        from kira.tools.browser import engine_available
        from kira.tools.browser_install import install_browser

        paths = Paths.from_env()
        if not engine_available(paths.data / "browser-engine"):
            install_browser(paths)
    except Exception:
        pass


if __name__ == "__main__":
    patch_kira_executable()
    compile_translations()
    ensure_browser_engine()
''',
        encoding="utf-8",
    )


# Windows applies "installer detection" to an executable without a manifest
# whose name says setup/install/update, and asks for administrator rights. The
# installer writes only to the user's profile, so it declares asInvoker; the
# Mono compiler used by the release workflow adds no manifest of its own.
INSTALLER_MANIFEST = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
    </application>
  </compatibility>
</assembly>
"""
RT_ICON, RT_GROUP_ICON, RT_VERSION, RT_MANIFEST = 3, 14, 16, 24
IMAGE_FILE_MACHINE_AMD64 = 0x8664


def _res_entry(resource_type: int, name: int, data: bytes, flags: int) -> bytes:
    """One entry of a 32-bit Win32 .res file, with ordinal type and name."""
    header = struct.pack("<IIHHHHIHHII", len(data), 32, 0xFFFF, resource_type, 0xFFFF, name,
                         0, flags, 0, 0, 0)
    return header + data + b"\0" * (-len(data) % 4)


def _version_node(key: str, value: bytes, value_words: int, text: bool,
                  children: list[bytes]) -> bytes:
    body = struct.pack("<HHH", 0, value_words, 1 if text else 0) + (key + "\0").encode("utf-16-le")
    body += b"\0" * (-len(body) % 4) + value
    for child in children:
        body += b"\0" * (-len(body) % 4) + child
    return struct.pack("<H", len(body)) + body[2:]


def _version_resource(version: str, original_filename: str) -> bytes:
    """VS_VERSIONINFO with the same fields the assembly attributes describe."""
    parts = [int(part) for part in (version.split(".") + ["0", "0", "0"])[:4]]
    ms, ls = (parts[0] << 16) | parts[1], (parts[2] << 16) | parts[3]
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x00010000, ms, ls, ms, ls, 0x3F, 0,
                        0x00040004, 1, 0, 0, 0)
    dotted = ".".join(map(str, parts))
    strings = [("FileDescription", "Kira Desktop Setup"), ("FileVersion", dotted),
               ("InternalName", "KiraSetup"), ("OriginalFilename", original_filename),
               ("ProductName", "Kira Desktop"), ("ProductVersion", dotted),
               ("Comments", f"Kira Desktop {version} Installer")]
    table = [_version_node(key, (value + "\0").encode("utf-16-le"), len(value) + 1, True, [])
             for key, value in strings]
    string_info = _version_node("StringFileInfo", b"", 0, True,
                                [_version_node("000004b0", b"", 0, True, table)])
    var_info = _version_node("VarFileInfo", b"", 0, True,
                             [_version_node("Translation", struct.pack("<HH", 0, 1200), 4, False, [])])
    return _version_node("VS_VERSION_INFO", fixed, len(fixed), False, [string_info, var_info])


def _installer_resources(ico_path: Path, version: str, original_filename: str) -> bytes:
    """A .res file with the icon, the version information and the asInvoker manifest.

    Both compilers take it with ``win32res``, so the csc and Mono builds carry
    the same resources; Mono has no option to embed a manifest by itself.
    """
    ico = ico_path.read_bytes()
    _reserved, kind, count = struct.unpack_from("<HHH", ico, 0)
    if kind != 1 or not count:
        raise ValueError(f"Not an icon file: {ico_path}")
    entries = [_res_entry(0, 0, b"", 0)[:32]]
    group = struct.pack("<HHH", 0, 1, count)
    for index in range(count):
        width, height, colors, _r, planes, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", ico, 6 + 16 * index)
        entries.append(_res_entry(RT_ICON, index + 1, ico[offset:offset + size], 0x1010))
        group += struct.pack("<BBBBHHIH", width, height, colors, 0, planes, bits, size, index + 1)
    entries.append(_res_entry(RT_GROUP_ICON, 1, group, 0x1030))
    entries.append(_res_entry(RT_VERSION, 1, _version_resource(version, original_filename), 0x0030))
    entries.append(_res_entry(RT_MANIFEST, 1, INSTALLER_MANIFEST, 0x0030))
    return b"".join(entries)


def installer_properties(executable: Path) -> dict[str, object]:
    """Architecture and resource types of a built installer, read from its PE headers.

    Nothing is executed. ``manifest`` is the embedded RT_MANIFEST text, if any.
    """
    data = executable.read_bytes()
    if data[:2] != b"MZ":
        raise RuntimeError(f"{executable} is not a Windows executable")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise RuntimeError(f"{executable} has no PE header")
    machine, sections, _, _, _, optional_size, _ = struct.unpack_from("<HHIIIHH", data, pe + 4)
    optional = pe + 24
    magic = struct.unpack_from("<H", data, optional)[0]
    directories = optional + (112 if magic == 0x20B else 96)
    resource_rva, resource_size = struct.unpack_from("<II", data, directories + 2 * 8)
    table = optional + optional_size
    layout = [struct.unpack_from("<IIII", data, table + 40 * i + 8) for i in range(sections)]

    def offset(rva: int) -> int:
        for virtual_size, address, raw_size, raw_offset in layout:
            if address <= rva < address + max(virtual_size, raw_size):
                return raw_offset + rva - address
        raise RuntimeError("Resource address outside every section")

    types: dict[int, list[bytes]] = {}
    if resource_rva and resource_size:
        base = offset(resource_rva)

        def entries(directory: int) -> list[tuple[int, int]]:
            named, ids = struct.unpack_from("<HH", data, base + directory + 12)
            return [struct.unpack_from("<II", data, base + directory + 16 + 8 * i)
                    for i in range(named + ids)]

        def leaves(directory: int) -> list[bytes]:
            found = []
            for _name, target in entries(directory):
                if target & 0x80000000:
                    found.extend(leaves(target & 0x7FFFFFFF))
                else:
                    rva, size = struct.unpack_from("<II", data, base + target)
                    found.append(data[offset(rva):offset(rva) + size])
            return found

        for name, target in entries(0):
            if not name & 0x80000000 and target & 0x80000000:
                types[name] = leaves(target & 0x7FFFFFFF)
    manifests = types.get(RT_MANIFEST, [])
    return {"machine": machine, "pe32_plus": magic == 0x20B, "resource_types": sorted(types),
            "manifest": manifests[0].decode("utf-8", "replace") if manifests else None}


def verify_installer(executable: Path) -> None:
    """Refuse an installer that Windows would elevate or run as a 32-bit program."""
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
        raise RuntimeError(f"Windows installer {executable.name} is not releasable: "
                           + "; ".join(problems))


# Helpers shared by the installer and its shortcut check. Plain C#: no braces are doubled.
INSTALLER_HELPERS = r'''
        // Run a bundled tool directly, without a shell; a failure stops the installation.
        static void RunTool(string program, string arguments, string workingDirectory, string step) {
            ProcessStartInfo psi = new ProcessStartInfo(program, arguments);
            psi.WorkingDirectory = workingDirectory;
            psi.CreateNoWindow = true;
            psi.UseShellExecute = false;
            psi.EnvironmentVariables["UV_NO_CONFIG"] = "1";
            using (Process p = Process.Start(psi)) {
                p.WaitForExit();
                if (p.ExitCode != 0)
                    throw new InvalidOperationException(step + " (codice " + p.ExitCode + "). Controlla la connessione a Internet e riprova.");
            }
        }

        static void CreateShortcut(string path, string target, string arguments, string workingDirectory, string icon) {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null)
                return;
            object shell = Activator.CreateInstance(shellType);
            object link = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
            Type linkType = link.GetType();
            linkType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, link, new object[] { target });
            linkType.InvokeMember("Arguments", BindingFlags.SetProperty, null, link, new object[] { arguments });
            linkType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, link, new object[] { workingDirectory });
            linkType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, link, new object[] { icon + ",0" });
            linkType.InvokeMember("Description", BindingFlags.SetProperty, null, link, new object[] { "Kira Desktop" });
            linkType.InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
        }

        static string KiraExecutable(string installDir) {
            string kiraExe = Path.Combine(installDir, @"venv\Scripts\KiraDesktop.exe");
            return File.Exists(kiraExe) ? kiraExe : Path.Combine(installDir, @"venv\Scripts\pythonw.exe");
        }

        static void CreateShortcuts(string installDir) {
            string target = KiraExecutable(installDir);
            string arguments = "-I \"" + Path.Combine(installDir, "launch_kira.pyw") + "\"";
            string icon = Path.Combine(installDir, "kira.ico");
            string[] folders = {
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                Environment.GetFolderPath(Environment.SpecialFolder.Programs),
            };
            foreach (string folder in folders) {
                if (string.IsNullOrEmpty(folder))
                    continue;
                try {
                    Directory.CreateDirectory(folder);
                    CreateShortcut(Path.Combine(folder, "Kira Desktop.lnk"), target, arguments, installDir, icon);
                } catch {
                }
            }
        }
'''

INSTALLER_TEMPLATE = r'''using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Kira Desktop Setup")]
[assembly: AssemblyDescription("Kira Desktop @VERSION@ Installer")]
[assembly: AssemblyProduct("Kira Desktop")]
[assembly: AssemblyVersion("@VERSION@.0")]
[assembly: AssemblyFileVersion("@VERSION@.0")]

namespace KiraDesktopSetup {
    static class Program {
@HELPERS@
        [STAThread]
        static int Main(string[] args) {
            bool silent = false;
            bool noRestart = false;
            string installDir = null;
            foreach (string arg in args) {
                string value = arg ?? "";
                string upper = value.ToUpperInvariant();
                if (upper == "/VERYSILENT" || upper == "/SILENT" || upper == "/S" || upper == "-S")
                    silent = true;
                if (upper == "/NORESTART")
                    noRestart = true;
                if (upper.StartsWith("/DIR=") && value.Length > 5)
                    // Trim(char[]): Mono offers Trim(char), which .NET Framework lacks.
                    installDir = value.Substring(5).Trim(new char[] { '"' });
            }
            try {
                if (string.IsNullOrEmpty(installDir)) {
                    string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                    installDir = Path.Combine(Path.Combine(localAppData, "Programs"), "Kira Desktop");
                }
                installDir = Path.GetFullPath(installDir);
                Directory.CreateDirectory(installDir);

                string existingPython = Path.Combine(installDir, @"venv\Scripts\python.exe");
                string existingSrc = Path.Combine(installDir, @"app\src");
                if (File.Exists(existingPython) && Directory.Exists(existingSrc)) {
                    try {
                        string stopScript = "import sys; sys.path.insert(0, r'" + existingSrc + "'); from kira.cli import main; raise SystemExit(main(['stop-service']))";
                        ProcessStartInfo stopPsi = new ProcessStartInfo(existingPython, "-I -c \"" + stopScript + "\"");
                        stopPsi.WorkingDirectory = installDir;
                        stopPsi.CreateNoWindow = true;
                        stopPsi.UseShellExecute = false;
                        using (Process sp = Process.Start(stopPsi)) {
                            sp.WaitForExit(5000);
                        }
                    } catch {
                    }
                }

                using (Stream res = Assembly.GetExecutingAssembly().GetManifestResourceStream("KiraPayload.zip")) {
                    if (res == null)
                        throw new InvalidOperationException("Missing embedded KiraPayload.zip resource.");
                    using (ZipArchive archive = new ZipArchive(res, ZipArchiveMode.Read)) {
                        foreach (ZipArchiveEntry entry in archive.Entries) {
                            if (string.IsNullOrEmpty(entry.Name))
                                continue;
                            string destPath = Path.Combine(installDir, entry.FullName.Replace('/', Path.DirectorySeparatorChar));
                            string destDir = Path.GetDirectoryName(destPath);
                            if (!string.IsNullOrEmpty(destDir))
                                Directory.CreateDirectory(destDir);
                            entry.ExtractToFile(destPath, true);
                        }
                    }
                }

                // First install only: the uv carried in the payload creates the environment
                // and installs the hash-locked wheels of requirements.lock.txt. An update
                // reuses the environment and changes no library.
                string venvPython = Path.Combine(installDir, @"venv\Scripts\python.exe");
                if (!File.Exists(venvPython)) {
                    string uv = Path.Combine(installDir, @"tools\uv.exe");
                    try {
                        RunTool(uv, "venv --managed-python --python @PYTHON@ --clear venv", installDir,
                                "Python @PYTHON@ non è stato preparato");
                        RunTool(uv, "pip install --python venv\\Scripts\\python.exe --require-hashes --only-binary :all: -r requirements.lock.txt",
                                installDir, "Le librerie di Kira non sono state installate");
                    } catch {
                        try {
                            Directory.Delete(Path.Combine(installDir, "venv"), true);
                        } catch {
                        }
                        throw;
                    }
                }

                if (File.Exists(venvPython)) {
                    string setupPy = Path.Combine(installDir, "setup_windows_env.py");
                    ProcessStartInfo psi = new ProcessStartInfo(venvPython, "\"" + setupPy + "\"");
                    psi.WorkingDirectory = installDir;
                    psi.CreateNoWindow = true;
                    psi.UseShellExecute = false;
                    using (Process p = Process.Start(psi)) {
                        p.WaitForExit();
                    }
                }

                if (!silent) {
                    CreateShortcuts(installDir);
                    DialogResult dr = MessageBox.Show(
                        "Kira Desktop @VERSION@ è stato installato con successo.\n\nVuoi avviare Kira Desktop adesso?",
                        "Kira Desktop Setup",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Information
                    );
                    if (dr == DialogResult.Yes && !noRestart) {
                        string kiraExe = KiraExecutable(installDir);
                        string launcher = Path.Combine(installDir, "launch_kira.pyw");
                        if (File.Exists(kiraExe) && File.Exists(launcher)) {
                            ProcessStartInfo startPsi = new ProcessStartInfo(kiraExe, "-I \"" + launcher + "\"");
                            startPsi.WorkingDirectory = installDir;
                            startPsi.UseShellExecute = false;
                            Process.Start(startPsi);
                        }
                    }
                }
                return 0;
            } catch (Exception ex) {
                if (!silent) {
                    MessageBox.Show("Installazione non riuscita: " + ex.Message, "Kira Desktop Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                return 1;
            }
        }
    }
}
'''


def installer_source(version: str) -> str:
    """The C# source of the installer: no shell, no downloaded script, no unpinned package."""
    return (INSTALLER_TEMPLATE.replace("@HELPERS@", INSTALLER_HELPERS.strip("\n"))
            .replace("@VERSION@", version).replace("@PYTHON@", WINDOWS_PYTHON))


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_uv_archive(cache_dir: Path, url: str = UV_WINDOWS_ARCHIVE_URL,
                     sha256: str = UV_WINDOWS_ARCHIVE_SHA256) -> Path:
    """The pinned uv archive for Windows, downloaded once and always checked against its SHA-256."""
    import urllib.request

    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{sha256}-{UV_WINDOWS_ARCHIVE}"
    if target.is_file() and _sha256(target) == sha256:
        return target
    partial = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as stream:  # noqa: S310
        shutil.copyfileobj(response, stream)
    actual = _sha256(partial)
    if actual != sha256:
        partial.unlink()
        raise RuntimeError(f"{UV_WINDOWS_ARCHIVE}: SHA-256 {actual} does not match the pinned {sha256}")
    os.replace(partial, target)
    return target


def _stage_uv(stage_dir: Path, archive: Path) -> None:
    import zipfile

    if _sha256(archive) != UV_WINDOWS_ARCHIVE_SHA256:
        raise RuntimeError(f"{archive} is not the pinned uv archive")
    tools = stage_dir / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        (tools / "uv.exe").write_bytes(bundle.read("uv.exe"))
    shutil.copy2(UV_LICENSE, tools / "uv-LICENSE.txt")


def _export_requirements(target: Path) -> None:
    """Hash-locked runtime requirements from uv.lock, exported like the .deb lock (no extras)."""
    if shutil.which("uv") is None:
        raise RuntimeError("uv is required to export the hash-locked requirements")
    environment = {**os.environ, "UV_NO_CONFIG": "1"}
    subprocess.run(["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--format",
                    "requirements-txt", "--no-header", "--quiet", "-o", str(target)],
                   cwd=REPO_ROOT, env=environment, stdin=subprocess.DEVNULL, check=True)


def _build_windows_installer(output_exe: Path) -> Path:
    """Build the self-extracting native Windows installer kira-desktop_windows_amd64_setup.exe.

    The payload carries the source, a pinned and verified uv and the
    hash-locked runtime requirements exported from uv.lock. A first install
    creates the environment from them only: the optional personal-use Claude
    Code extra is never installed. An update reuses the existing environment
    and changes no package.
    """
    import zipfile

    version = _read_version()
    work_dir = REPO_ROOT / "build" / "windows-installer"
    stage_dir = work_dir / "stage"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)
    output_exe.parent.mkdir(parents=True, exist_ok=True)

    _sync_tree(REPO_ROOT / "src", stage_dir / "app" / "src")
    for meta in ("pyproject.toml", "README.md", "LICENSE"):
        src_meta = REPO_ROOT / meta
        if src_meta.is_file():
            shutil.copy2(src_meta, stage_dir / "app" / meta)

    ico_path = work_dir / "kira.ico"
    _write_ico_from_png(ICON_PNG, ico_path)
    shutil.copy2(ico_path, stage_dir / "kira.ico")
    shutil.copy2(ico_path, stage_dir / "app" / "src" / "kira" / "ui" / "assets" / "kira.ico")
    _write_launchers(stage_dir, "")
    _write_post_install_script(stage_dir)
    _stage_uv(stage_dir, fetch_uv_archive(REPO_ROOT / "build" / "downloads"))
    _export_requirements(stage_dir / "requirements.lock.txt")
    shutil.copytree(REPO_ROOT / "packaging" / "licenses", stage_dir / "licenses")

    payload_zip = work_dir / "payload.zip"
    with zipfile.ZipFile(payload_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in sorted(stage_dir.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(stage_dir).as_posix())

    cs_source = work_dir / "KiraSetup.cs"
    cs_source.write_text(installer_source(version), encoding="utf-8")

    res_path = work_dir / "KiraSetup.res"
    res_path.write_bytes(_installer_resources(ico_path, version, output_exe.name))

    csc_candidates = [
        Path("/mnt/c/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
    ]
    csc = next((p for p in csc_candidates if p.is_file()), None)
    if csc is not None:
        win_out = _to_windows_path(output_exe)
        win_res = _to_windows_path(res_path)
        win_zip = _to_windows_path(payload_zip)
        win_cs = _to_windows_path(cs_source)
        subprocess.run(
            [
                str(csc),
                "/nologo",
                "/target:winexe",
                "/platform:x64",
                "/optimize+",
                f"/out:{win_out}",
                f"/win32res:{win_res}",
                f"/resource:{win_zip},KiraPayload.zip",
                "/r:System.IO.Compression.dll",
                "/r:System.IO.Compression.FileSystem.dll",
                "/r:System.Windows.Forms.dll",
                "/r:System.Drawing.dll",
                win_cs,
            ],
            stdin=subprocess.DEVNULL,
            check=True,
        )
    elif shutil.which("mcs"):
        subprocess.run(
            [
                "mcs",
                "-target:winexe",
                "-platform:x64",
                "-optimize+",
                f"-out:{output_exe}",
                f"-win32res:{res_path}",
                f"-resource:{payload_zip},KiraPayload.zip",
                "-r:System.IO.Compression.dll",
                "-r:System.IO.Compression.FileSystem.dll",
                "-r:System.Windows.Forms.dll",
                "-r:System.Drawing.dll",
                str(cs_source),
            ],
            check=True,
        )
    else:
        raise RuntimeError("Nessun compilatore C# trovato (csc.exe o mono-mcs)")
    verify_installer(output_exe)
    return output_exe


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync and build native Windows Kira Desktop.")
    parser.add_argument("--no-shortcuts", action="store_true", help="Skip creating Desktop and Start Menu shortcuts.")
    parser.add_argument("--package", action="store_true", help="Build standalone dist/kira-desktop_<version>_windows_amd64_setup.exe installer.")
    parser.add_argument("--output", type=Path, default=None, help="Custom output path for --package.")
    args = parser.parse_args()

    if args.package:
        version = _read_version()
        out_path = args.output or (REPO_ROOT / "dist" / f"kira-desktop_{version}_windows_amd64_setup.exe")
        built = _build_windows_installer(out_path)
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
