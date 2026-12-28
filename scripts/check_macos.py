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


def check_access(root: Path) -> None:
    """Check OS refusals and file boundaries using only a disposable tree."""
    from kira.domain.contracts import KiraError
    from kira.tools.filesystem import FileTools

    project = root / "Boundaries"
    project.mkdir()
    blocked = project / "Private"
    blocked.mkdir()
    (blocked / "sample.txt").write_text("private")
    outside = root / "outside.txt"
    outside.write_text("unchanged")
    (project / "link").symlink_to(outside)
    tools = FileTools(project)
    tools.write_file({"path": "notes.txt", "content": "temporary"})
    assert tools.read_file({"path": "notes.txt"})["content"] == "temporary"
    blocked.chmod(0)
    try:
        for name in ("Private/sample.txt", "../outside.txt", "link"):
            try:
                tools.read_file({"path": name})
            except (KiraError, PermissionError):
                pass
            else:
                raise AssertionError(f"Unexpected access to {name}")
        for name in ("Private/new.txt", "../new.txt", ".git/config"):
            try:
                tools.write_file({"path": name, "content": "denied"})
            except (KiraError, PermissionError):
                pass
            else:
                raise AssertionError(f"Unexpected write to {name}")
    finally:
        blocked.chmod(0o700)
    assert not (root / "new.txt").exists() and not (blocked / "new.txt").exists()
    assert outside.read_text() == "unchanged"
    assert not (project / ".git").exists()
    print("File access: OS denial, project scope, symlink and Git checks passed", flush=True)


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
    check_access(Path.cwd())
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
                if sys.platform == "darwin":
                    from kira.domain.macos_hardware import ram_total_bytes, physical_cores

                    readings = await client.request("system.resources")
                    memory = readings["memory"]["total_bytes"]
                    assert memory and memory == ram_total_bytes()
                    assert all(g["memory_total_bytes"] is None for g in readings["gpus"])
                    rows = (await client.request("desktop.actions", {"project_id": project_id}))["actions"]
                    actions = {row["id"]: row["available"] for row in rows}
                    assert actions["project.folder"] and actions["project.terminal"]
                    assert "screenshot.capture" not in actions
                    (Path.cwd() / "native.json").write_text(json.dumps({
                        "memory_bytes": memory, "physical_cores": physical_cores(),
                        "actions": actions, "access_checks": True}))
                    print("Native catalog and hardware reporting passed", flush=True)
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


async def public_checks(app: Path, destination: Path) -> None:
    """Optional read-only HTTPS checks in a fresh process with no personal account."""
    from kira.backends.kira_cloud import KiraCloudAccount, KiraCloudBackend, portal_url

    if os.environ.get("KIRA_MAC_PUBLIC_CHECK") != "1" or portal_url() != "https://kiradesktop.com":
        raise RuntimeError("The public check must be requested explicitly")
    if not Path(sys.executable).resolve().is_relative_to(app):
        raise RuntimeError("Use the bundled interpreter")
    with tempfile.TemporaryDirectory(prefix="public-") as directory:
        account = KiraCloudAccount(Path(directory) / "unused")
        backend = KiraCloudBackend(account)
        try:
            if account.connected or account.token:
                raise RuntimeError("This check cannot use an account")
            checked = {}
            for name, path in (("registry", "/api/health"), ("estimates", "/api/catalog-estimates"),
                               ("gateway", "/health")):
                for attempt in range(2):
                    try:
                        if name == "gateway":
                            response = await backend.client.get(
                                "https://cloud.kiradesktop.com/health",
                                headers=account.headers(auth=False), timeout=12.0)
                        else:
                            response = await account._portal("GET", path, auth=False)
                        response.raise_for_status()
                        data = response.json()
                        ok = isinstance(data, dict) and data.get("ok") is True
                        if name == "registry":
                            ok = ok and data.get("status") == "operational"
                        if name == "estimates":
                            ok = (ok and isinstance(data.get("day"), str)
                                  and isinstance(data.get("models"), dict) and bool(data["models"])
                                  and isinstance(data.get("eco"), list) and len(data["eco"]) == 2)
                        if not ok:
                            raise ValueError("Invalid public service response")
                        checked[name] = response.status_code
                        print("Public HTTPS", name, response.status_code, flush=True)
                        break
                    except Exception as error:
                        # Keep response bodies and server identifiers out of the report.
                        print("Public HTTPS", name, type(error).__name__, flush=True)
                        if attempt == 1:
                            checked[name] = None
                        else:
                            await asyncio.sleep(3)
            assert not account.path.exists()
            destination.write_text(json.dumps(checked))
        finally:
            await backend.close()
            await account.close()


def interact(view, engine, window, target: Path) -> dict[str, object]:
    """Exercise controls through Qt events on Kira's own isolated window."""
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtGui import QFontDatabase, QInputMethodEvent
    from PySide6.QtTest import QTest

    def find(root, name):
        if root.objectName() == name:
            return root
        for child in root.childItems():
            if child.isVisible():
                item = find(child, name)
                if item is not None:
                    return item
        return None

    def wait(predicate, detail):
        for _ in range(200):
            QTest.qWait(50)
            if predicate():
                return
        raise RuntimeError(f"Window check timed out at {detail}")

    def control(name):
        wait(lambda: find(window.contentItem(), name) is not None, name)
        return find(window.contentItem(), name)

    def click(name):
        item = control(name)
        wait(lambda: item.isEnabled() and item.width() > 0 and item.height() > 0, name)
        QTest.qWait(160)
        point = item.mapToScene(item.boundingRect().center()).toPoint()
        assert 0 <= point.x() < window.width() and 0 <= point.y() < window.height()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(200)

    def enter(name, value):
        click(name)
        item = control(name)
        assert item.hasActiveFocus()
        event = QInputMethodEvent()
        event.setCommitString(value)
        QCoreApplication.sendEvent(item, event)
        assert item.property("text") == value

    appearance = engine.rootContext().contextProperty("appearance")
    if sys.platform == "darwin":
        system_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
        assert appearance.uiFont.family() == system_font.family()
        assert "⌘" in appearance.shortcutLabel("Ctrl+N")
    window.requestActivate()
    wait(lambda: window.isActive(), "window activation")
    control("providerChoiceSkip")
    wait(lambda: not view.providerChoice.checking and view.providersKnown, "hardware and providers")
    assert not view.enabledBackends
    summary = view.providerChoice.machine
    assert control("providerChoiceRam").property("text") == summary["ram"]
    if sys.platform == "darwin":
        assert any(c.isdigit() for c in summary["ram"])
    assert window.grabWindow().save(str(target))
    click("providerChoiceSkip")
    wait(lambda: find(window.contentItem(), "providerChoiceSkip") is None, "skip onboarding")
    dark = appearance.dark
    click("themeToggle")
    wait(lambda: appearance.dark != dark, "change theme")
    assert window.grabWindow().save(str(target.with_name(target.stem + "-light.png")))
    QTest.keyClick(window, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    search = control("quickActionSearch")
    wait(lambda: search.hasActiveFocus(), "keyboard search")
    QTest.keyClick(window, Qt.Key.Key_A)
    assert search.property("text").lower() == "a"
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait(lambda: find(window.contentItem(), "quickActionSearch") is None, "close action palette")
    click("firstProjectButton")
    enter("projectNameInput", "Kira Mac")
    project = (Path(os.environ["KIRA_HOME"]).parent / "Progetto di prova").resolve()
    project.mkdir()
    enter("projectRootInput", str(project))
    permissions = control("newProjectPermission")
    click("newProjectPermission")
    QTest.keyClick(window, Qt.Key.Key_Home)
    QTest.keyClick(window, Qt.Key.Key_Return)
    QTest.qWait(300)
    assert permissions.property("currentIndex") == 0
    click("createProjectButton")
    wait(lambda: bool(view.project.get("id")), "create read-only project")
    assert view.project["permission"] == "read_only" and view.project["name"] == "Kira Mac"
    assert not list(project.iterdir())
    window.resize(1080, 720)
    QTest.qWait(500)
    assert window.grabWindow().save(str(target.with_name(target.stem + "-project.png")))
    print("Cocoa interaction: onboarding, theme, shortcuts and read-only project passed", flush=True)
    return {"system_font": appearance.uiFont.family(), "theme_switch": True, "keyboard": True,
            "read_only_project": True, "memory": summary["ram"], "graphics": summary["gpu"]}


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
        result = interact(view, engine, window, target)
        (Path.cwd() / "interface.json").write_text(json.dumps(result))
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
        for language in ("it", "en"):
            prompt_file = app / "Contents/Resources" / f"{language}.lproj/InfoPlist.strings"
            descriptions = plistlib.loads(prompt_file.read_bytes())
            assert len(descriptions) == 5 and all(info.get(k) and v for k, v in descriptions.items())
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
        cloud = {}
        if os.environ.get("KIRA_CHECK_PUBLIC_CLOUD") == "1":
            # Never give the interactive profile (or the rest of the tests)
            # network access. Only the explicit, credential-free GET probe.
            public_env = {k: v for k, v in env.items()
                          if k not in {"KIRA_CLOUD_GATEWAY_URL", "KIRA_CLOUD_PORTAL_URL", "KIRA_NETWORK"}}
            public_env.update(KIRA_MAC_PUBLIC_CHECK="1", KIRA_HOME=str(root / "public-only"))
            subprocess.run([helper, "-I", probe, "public", app, root / "public.json"], cwd=root,
                           env=public_env, timeout=110, check=True)
            cloud = json.loads((root / "public.json").read_text())
        assert original == fingerprint(app), "Launching modified the installed bundle"
        run("codesign", "--verify", "--deep", "--strict", app)
        report = {"version": VERSION, "macos": platform.mac_ver()[0], "arch": platform.machine(),
                  "sha256": digest(dmg), "size": dmg.stat().st_size, "launches": 2,
                  "bundle_unchanged": True, "signing": "ad hoc", "cloud": cloud,
                  "interface": json.loads((root / "interface.json").read_text()),
                  "native": json.loads((root / "native.json").read_text())}
        dmg.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        verify(Path(sys.argv[1]).resolve(strict=True))
    elif sys.argv[1] == "exercise":
        asyncio.run(exercise(Path(sys.argv[2]), sys.argv[3]))
    elif sys.argv[1] == "public":
        package = Path(sys.argv[2]).resolve(strict=True)
        sys.path.insert(0, str(package / "Contents/Resources/lib"))
        asyncio.run(public_checks(package, Path(sys.argv[3])))
    elif sys.argv[1] == "capture":
        capture(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise SystemExit("Expected a disk image")
