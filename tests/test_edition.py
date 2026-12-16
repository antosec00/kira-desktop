"""Which Kira runs (Kira Desktop or Kira Terminal alone), from where, and a switch between the two."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import kira
from kira import client as client_module
from kira.client import Client, other_installation
from kira.domain import edition as editions
from kira.domain.edition import DESKTOP, TERMINAL, Installation, detect, installed_launcher, read_edition_file
from kira.domain.paths import Paths
from test_ui_support import isolated_service_environment

SOURCE = Path(kira.__file__).parent
LAUNCHER = Path(__file__).resolve().parents[1] / "packaging" / "launcher.py"


def linux_root(base: Path, name: str, written: str | None) -> Path:
    """An installed Linux layout: <root>/launcher.py, <root>/lib/kira and the edition file."""
    root = base / "opt" / name
    (root / "lib" / "kira").mkdir(parents=True)
    shutil.copy(LAUNCHER, root / "launcher.py")
    if written is not None:
        (root / "edition").write_text(written + "\n")
    return root


def test_an_installation_follows_its_file_whatever_the_libraries(tmp_path, monkeypatch):
    for written in (DESKTOP, TERMINAL):
        root = linux_root(tmp_path / written, "kira", written)
        found = detect(root / "lib" / "kira", environ={"KIRA_EDITION": "desktop" if written == TERMINAL else "terminal"})
        assert found == Installation(written, root.resolve(), True, (root / "launcher.py").resolve(), "file")
    # Windows: <root>/launch_kira.pyw with <root>/app/src/kira.
    root = tmp_path / "win" / "Kira Terminal"
    (root / "app" / "src" / "kira").mkdir(parents=True)
    (root / "launch_kira.pyw").write_text("")
    (root / "edition").write_text("terminal")
    found = detect(root / "app" / "src" / "kira", environ={})
    assert (found.edition, found.root, found.installed, found.launcher) == (TERMINAL, root.resolve(), True, None)


def test_without_the_file_the_libraries_decide_and_a_copy_of_the_sources_may_choose(tmp_path, monkeypatch):
    root = linux_root(tmp_path, "kira-desktop", None)  # a package from before editions
    monkeypatch.setattr(editions, "_importable", lambda name: True)
    assert detect(root / "lib" / "kira", environ={"KIRA_EDITION": "terminal"}).edition == DESKTOP
    monkeypatch.setattr(editions, "_importable", lambda name: name != "playwright")
    assert detect(root / "lib" / "kira", environ={}).edition == TERMINAL
    copy = tmp_path / "checkout" / "src" / "kira"
    copy.mkdir(parents=True)
    found = detect(copy, environ={"KIRA_EDITION": " Desktop\n"})
    assert (found.edition, found.installed, found.source) == (DESKTOP, False, "environment")
    assert detect(copy, environ={"KIRA_EDITION": "phone"}).source == "libraries"


def test_the_edition_file_says_one_word_or_nothing(tmp_path):
    for content, expected in ((b"terminal\n", TERMINAL), (b" DESKTOP ", DESKTOP), (b"server", ""),
                              (b"terminal" + b" " * 64, ""), (b"", "")):
        (tmp_path / "edition").write_bytes(content)
        assert read_edition_file(tmp_path) == expected
    (tmp_path / "edition").unlink()
    assert read_edition_file(tmp_path) == ""


def test_the_edition_file_is_read_only_when_it_is_a_regular_file(tmp_path):
    # Windows PowerShell 5 writes a byte order mark.
    (tmp_path / "edition").write_bytes(b"\xef\xbb\xbfterminal\r\n")
    assert read_edition_file(tmp_path) == TERMINAL
    (tmp_path / "edition").unlink()
    # A FIFO would block the start: it counts as missing, at once.
    if hasattr(os, "mkfifo"):
        os.mkfifo(tmp_path / "edition")
        started = time.monotonic()
        assert read_edition_file(tmp_path) == "" and time.monotonic() - started < 2
        # Not even when something writes «terminal» into it.
        holder = os.open(tmp_path / "edition", os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(holder, b"terminal")
            assert read_edition_file(tmp_path) == ""
        finally:
            os.close(holder)
        (tmp_path / "edition").unlink()
    # A symbolic link, even to a file that says «terminal», is not followed where it can be refused.
    if hasattr(os, "O_NOFOLLOW"):
        (tmp_path / "elsewhere").write_text("terminal", encoding="utf-8")
        (tmp_path / "edition").symlink_to(tmp_path / "elsewhere")
        assert read_edition_file(tmp_path) == ""
        (tmp_path / "edition").unlink()
    (tmp_path / "edition").mkdir()
    assert read_edition_file(tmp_path) == ""


def test_window_features_need_the_edition_and_the_library(monkeypatch):
    monkeypatch.setattr(editions, "edition", lambda: DESKTOP)
    monkeypatch.setattr(editions, "_importable", lambda name: name != "playwright")
    assert editions.window_available() and not editions.browser_available()
    monkeypatch.setattr(editions, "edition", lambda: TERMINAL)
    monkeypatch.setattr(editions, "_importable", lambda name: True)
    assert not editions.window_available() and not editions.browser_available()


def test_the_installed_launcher_is_read_from_the_unit(tmp_path):
    root = linux_root(tmp_path, "kira-terminal", TERMINAL)
    unit = tmp_path / "kira-desktop.service"
    unit.write_text(f"[Service]\nExecStart=/usr/bin/python3 -I {root / 'launcher.py'} service\n")
    assert installed_launcher(unit) == root / "launcher.py"
    wrapper = tmp_path / "kira"
    wrapper.write_text(f"#!/bin/sh\nexec /usr/bin/python3 -I {root / 'launcher.py'} \"$@\"\n")
    unit.write_text(f"[Service]\nExecStart={wrapper} service\n")
    assert installed_launcher(unit) == root / "launcher.py"
    (root / "launcher.py").unlink()
    assert installed_launcher(unit) is None
    assert installed_launcher(tmp_path / "missing.service") is None


def test_a_service_of_another_edition_or_folder_is_another_installation(monkeypatch, tmp_path):
    here = Installation(TERMINAL, tmp_path / "kira-terminal", True, None, "file")
    monkeypatch.setattr(client_module, "installation", lambda: here)
    assert other_installation({"edition": TERMINAL, "root": str(here.root)}) == ""
    assert "desktop" in other_installation({"edition": DESKTOP, "root": str(here.root)})
    assert "folder" in other_installation({"edition": TERMINAL, "root": str(tmp_path / "old")})
    assert other_installation({"app_version": "0.46.0"}) == ""  # from before editions: its version tells


async def test_hello_says_which_kira_runs_the_service(tmp_path):
    from kira.service.server import Service

    paths = Paths(*(tmp_path / key for key in ("config", "data", "state", "runtime")))
    service = Service(paths)
    await service.start()
    try:
        hello = await service.dispatch("hello", {})
    finally:
        await service.close()
    assert hello["edition"] == editions.edition() and hello["root"] == str(editions.installation().root)
    assert hello["capabilities"]["image_editor"] is editions.window_available()


async def _hello(paths: Paths) -> dict:
    probe = Client(paths)
    try:
        return await probe.connect(same_version=False)
    finally:
        await probe.close()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return Path(f"/proc/{pid}").exists() and "zombie" not in Path(f"/proc/{pid}/status").read_text().lower()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Linux packages' layout")
def test_switching_from_kira_desktop_to_kira_terminal_replaces_the_old_service(tmp_path, monkeypatch):
    """Kira Desktop's service runs, its folder is removed, Kira Terminal starts: the old one is replaced."""
    desktop = linux_root(tmp_path, "kira-desktop", DESKTOP)
    terminal = linux_root(tmp_path, "kira-terminal", TERMINAL)
    for root in (desktop, terminal):
        shutil.rmtree(root / "lib" / "kira")
        shutil.copytree(SOURCE, root / "lib" / "kira", ignore=shutil.ignore_patterns("__pycache__"))
    environment = isolated_service_environment(monkeypatch, tmp_path / "home")
    environment.pop("PYTHONPATH", None)
    environment.pop("KIRA_EDITION", None)
    paths = Paths.from_env()
    log = (tmp_path / "desktop-service.log").open("wb")
    old = subprocess.Popen([sys.executable, "-I", str(desktop / "launcher.py"), "service"], env=environment,
                           stdout=log, stderr=log, cwd=tmp_path)
    started: list[int] = []
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                hello = asyncio.run(_hello(paths))
                break
            except (OSError, ConnectionError):
                assert time.monotonic() < deadline and old.poll() is None, (tmp_path / "desktop-service.log").read_text()
                time.sleep(0.1)
        assert (hello["edition"], hello["root"]) == (DESKTOP, str(desktop.resolve()))
        shutil.rmtree(desktop)  # the other package replaced it: its files are gone, its service still runs

        result = subprocess.run([sys.executable, "-I", str(terminal / "launcher.py"), "rpc", "hello"],
                                env=environment, capture_output=True, text=True, timeout=90, cwd=tmp_path)
        assert result.returncode == 0, result.stderr
        hello = json.loads(result.stdout)
        started.append(int(hello["pid"]))
        assert (hello["edition"], hello["root"]) == (TERMINAL, str(terminal.resolve()))
        assert old.wait(timeout=30) is not None and hello["pid"] != old.pid
        stop = subprocess.run([sys.executable, "-I", str(terminal / "launcher.py"), "stop-service"],
                              env=environment, capture_output=True, text=True, timeout=60, cwd=tmp_path)
        assert stop.returncode == 0, stop.stderr
        deadline = time.monotonic() + 30
        while _alive(started[0]) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not _alive(started[0])
    finally:
        log.close()
        if old.poll() is None:
            old.kill()
            old.wait(timeout=10)
        for pid in started:
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)
