"""Mount a preview, install a fresh copy, then test only that copy after eject."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time


def fingerprint(app: Path) -> str:
    result = hashlib.sha256()
    for path in sorted(app.rglob("*")):
        result.update(str(path.relative_to(app)).encode())
        if path.is_symlink():
            result.update(os.readlink(path).encode())
        elif path.is_file():
            with path.open("rb") as stream:
                result.update(hashlib.file_digest(stream, "sha256").digest())
    return result.hexdigest()


def isolated_environment(root: Path) -> dict[str, str]:
    for name in ("home", "tmp", "codex", "gcloud", "invalid"):
        (root / name).mkdir()
    # Deliberately point Python at an empty folder. Both native entry points
    # must ignore it and use only code carried inside the application.
    return {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(root / "home"), "CFFIXED_USER_HOME": str(root / "home"),
        "TMPDIR": str(root / "tmp"), "KIRA_HOME": str(root / "profile"),
        "CLOUDSDK_CONFIG": str(root / "gcloud"), "CODEX_HOME": str(root / "codex"),
        "PYTHONHOME": str(root / "invalid"), "PYTHONPATH": str(root / "invalid"),
        "KIRA_NETWORK": "local", "KIRA_CLOUD_PORTAL_URL": "http://127.0.0.1:9",
        "KIRA_CLOUD_GATEWAY_URL": "http://127.0.0.1:9", "LANG": "it_IT.UTF-8",
        "QT_QPA_PLATFORM": "cocoa", "QT_QUICK_BACKEND": "software",
    }


async def exercise(app: Path, version: str) -> None:
    """Runs with the copied app's private interpreter, outside the source tree."""
    resources = app / "Contents/Resources"
    assert Path(sys.prefix).resolve() == (resources / "python").resolve()
    assert Path(sys.executable).resolve() == (app / "Contents/MacOS/kira-python").resolve()
    assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site
    assert all(Path(path).resolve().is_relative_to(app) for path in sys.path)
    sys.path.insert(0, str(resources / "lib"))

    import sqlite3
    import ssl

    import kira
    import playwright
    import wasmtime
    from PIL import Image
    from PySide6.QtCore import qVersion

    from kira.client import Client
    from kira.domain import edition, ui_instance
    from kira.domain.paths import Paths
    from kira.ui.releases import macos_package, ubuntu_version

    for module in (kira, playwright, wasmtime, Image):
        assert Path(module.__file__).resolve().is_relative_to(resources)
    assert edition.window_available() and edition.browser_available()
    assert macos_package() and ubuntu_version() == "macos"
    assert edition.installation().root == resources
    assert kira.__version__ == version
    print("Private runtime", sys.version.split()[0], "Qt", qVersion(), "SQLite",
          sqlite3.sqlite_version, ssl.OPENSSL_VERSION, flush=True)
    exe = app / "Contents/MacOS/Kira Desktop"
    paths = Paths.from_env()
    synthetic = Path.cwd() / "Project"
    synthetic.mkdir()
    project_id = None
    for attempt in range(2):
        client = Client(paths)
        window = subprocess.Popen([exe], stdin=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 85
            while time.monotonic() < deadline:
                if window.poll() is not None:
                    raise RuntimeError(f"Kira stopped early with status {window.returncode}")
                if paths.socket.exists() and ui_instance.request(paths, ui_instance.PING, 1) == "ok":
                    break
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError("The installed window and service did not start")
            hello = await client.connect()
            assert hello["root"] == str(resources) and hello["app_version"] == version
            assert hello["edition"] == "desktop" and hello["process_started"]
            for _ in range(100):
                if (await client.request("service.clients"))["clients"]["window"] == 1:
                    break
                await asyncio.sleep(0.2)
            else:
                raise RuntimeError("Cocoa window did not connect to its bundled service")
            if not attempt:
                project = (await client.request("project.create", {
                    "name": "Fixture", "root": str(synthetic)}))["project"]
                project_id = project["id"]
                # A second launch has to activate this window and return.
                subprocess.run([exe], timeout=20, check=True)
            else:
                projects = (await client.request("project.list"))["projects"]
                assert project_id and any(p["id"] == project_id for p in projects)
            await client.close()
            assert ui_instance.request(paths, ui_instance.QUIT, 5) == "ok"
            assert window.wait(timeout=45) == 0
            assert not paths.socket.exists()
            print(f"Installed launch {attempt + 1}, service IPC and clean shutdown passed", flush=True)
        finally:
            await client.close()
            if window.poll() is None:
                window.terminate()
                window.wait(timeout=8)


def capture(app: Path, target: Path) -> None:
    """Capture only the packaged first window. Never access a real user's desktop."""
    sys.path.insert(0, str(app / "Contents/Resources/lib"))
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from kira.cli import stop_service
    from kira.ui.app import create_engine
    from kira.ui.controller import Workspace

    qt = QApplication(["Kira Desktop"])
    QQuickStyle.setStyle("Basic")
    view = Workspace()
    engine = create_engine(view)
    window = engine.rootObjects()[0]
    window.resize(1280, 800)
    window.show()
    view.start()
    try:
        for _ in range(500):
            QTest.qWait(100)
            if view.connected:
                break
        assert view.connected, "Preview profile could not connect to the bundled service"
        QTest.qWait(1600)
        assert window.grabWindow().save(str(target))
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        view.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qt.processEvents()
        asyncio.run(stop_service())


def verify(dmg: Path) -> None:
    from build_macos import APP, IDENTIFIER, MINIMUM, VERSION, digest, run

    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise RuntimeError("Verify on Apple Silicon")
    with tempfile.TemporaryDirectory(prefix="kira.", dir="/private/tmp") as tmp:
        root = Path(tmp).resolve()
        mount = root / "volume"
        installed = root / "Test macOS à" / "Applications"
        installed.mkdir(parents=True)
        app = installed.resolve(strict=True) / (APP + ".app")
        mount.mkdir()
        run("hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, dmg)
        try:
            assert (mount / "Applications").readlink() == Path("/Applications")
            assert (mount / ".DS_Store").is_file() and (mount / ".background.tiff").is_file()
            run("codesign", "--verify", "--deep", "--strict", mount / app.name)
            run("ditto", mount / app.name, app)
        finally:
            run("hdiutil", "detach", mount)
        info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        assert info["CFBundleShortVersionString"] == VERSION
        assert info["CFBundleIdentifier"] == IDENTIFIER
        assert info["LSMinimumSystemVersion"] == MINIMUM
        assert (app / "Contents/Resources/Kira.icns").read_bytes()[:4] == b"icns"
        exe = app / "Contents/MacOS" / info["CFBundleExecutable"]
        helper = exe.with_name("kira-python")
        for binary in (exe, helper):
            assert subprocess.check_output(["lipo", "-archs", binary], text=True).strip() == "arm64"
        run("codesign", "--verify", "--deep", "--strict", app)
        assert not (app / "Contents/Resources/python/lib/python3.12/test").exists()
        assert not any(app.rglob("__pycache__"))
        assert not any(app.rglob("*.pyc"))
        original = fingerprint(app)
        env = isolated_environment(root)
        for args, product in [([], APP), (["--kira-entry=terminal"], "Kira Terminal")]:
            result = subprocess.check_output([exe, *args, "--version"], env=env, cwd=root,
                                             timeout=30, text=True)
            assert result.strip() == f"{product} {VERSION}", result
        probe = root / "check.py"
        shutil.copyfile(__file__, probe)
        subprocess.run([helper, "-I", probe, "exercise", app, VERSION], cwd=root,
                       env=env, timeout=330, check=True)
        env["KIRA_HOME"] = str(root / "empty-profile")
        subprocess.run([helper, "-I", probe, "capture", app, dmg.with_suffix(".png")], cwd=root,
                       env=env, timeout=95, check=True)
        assert original == fingerprint(app), "Launching modified the installed bundle"
        run("codesign", "--verify", "--deep", "--strict", app)
        report = {"version": VERSION, "macos": platform.mac_ver()[0], "arch": platform.machine(),
                  "sha256": digest(dmg), "size": dmg.stat().st_size, "launches": 2,
                  "bundle_unchanged": True, "signing": "ad hoc"}
        dmg.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        verify(Path(sys.argv[1]).resolve(strict=True))
    elif sys.argv[1] == "exercise":
        asyncio.run(exercise(Path(sys.argv[2]), sys.argv[3]))
    elif sys.argv[1] == "capture":
        capture(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise SystemExit("Expected a disk image")
