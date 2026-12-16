"""Kira Terminal alone: the real service and ``kira`` with PySide6, shiboken6 and playwright missing.

A computer with only Kira Terminal has none of the window's libraries. Here they cannot
be imported (tests/fixtures/without_window.py): the service starts, imports a picture,
refuses the picture editor in one sentence, and a real turn with a scripted
OpenAI-compatible provider runs Kira's tools; ``kira doctor``, ``kira rpc`` and
``kira stop-service`` work, and the window's ways in say that they belong to Kira Desktop.
"""

from __future__ import annotations

import asyncio
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from kira.client import Client
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from test_ui_support import isolated_service_environment, stop_service

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the service's socket is Linux's here")

FIXTURES = Path(__file__).parent / "fixtures"
WITHOUT_WINDOW = FIXTURES / "without_window.py"
ENDPOINT = FIXTURES / "fake_openai_endpoint.py"
PAGE = '<a href="/contatto">Contatti</a>\n<a href="/">Home</a>\n'
MARK = "KIRA-WINDOW-MODULES:"


async def _request(paths: Paths, method: str, params: dict | None = None):
    # This test runs with the window's libraries (Kira Desktop): the service is the other edition.
    client = Client(paths)
    try:
        await client.connect(same_installation=False)
        return await client.request(method, params or {})
    finally:
        await client.close()


def call(paths: Paths, method: str, params: dict | None = None):
    return asyncio.run(_request(paths, method, params))


def window_modules(stderr: str) -> list[str]:
    """The window's modules the process loaded, from the line the fixture writes at exit."""
    lines = [line for line in stderr.splitlines() if line.startswith(MARK)]
    assert lines, stderr
    return json.loads(lines[-1][len(MARK):])


def kira(alone: dict, *arguments: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(WITHOUT_WINDOW), "kira", *arguments], cwd=alone["project"],
                          env=alone["env"], capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


@pytest.fixture
def alone(tmp_path, monkeypatch):
    home = tmp_path / "home"
    environment = isolated_service_environment(monkeypatch, home)
    environment.pop("KIRA_EDITION", None)  # the missing libraries alone make this Kira Terminal
    project = tmp_path / "sito"
    project.mkdir()
    (project / "contatti.html").write_text(PAGE)
    endpoint = subprocess.Popen([sys.executable, "-I", str(ENDPOINT), "0"], stdout=subprocess.PIPE, text=True)
    line = endpoint.stdout.readline() if endpoint.stdout else ""
    port = int(line.rsplit(":", 1)[1])
    log_path = tmp_path / "service.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen([sys.executable, "-I", str(WITHOUT_WINDOW), "service"], env=environment,
                                   stdout=log, stderr=log)
        paths = Paths.from_env()
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    call(paths, "hello")
                    break
                except (OSError, ConnectionError, KiraError):
                    if time.monotonic() > deadline or process.poll() is not None:
                        raise AssertionError(log_path.read_text(errors="replace")) from None
                    time.sleep(0.1)
            call(paths, "settings.update", {"openai_compatible_enabled": True})
            call(paths, "backend.account", {"backend": "openai_compatible", "action": "configure",
                                            "url": f"http://127.0.0.1:{port}/v1", "api_key": ""})
            call(paths, "project.create", {"name": "sito", "root": str(project), "instructions": "",
                                           "permission": "trusted_host"})
            yield {"paths": paths, "env": environment, "project": project, "process": process, "log": log_path,
                   "tmp": tmp_path}
        finally:
            if process.poll() is None:
                stop_service(process)
            endpoint.terminate()
            endpoint.wait(timeout=10)


def test_kira_terminal_alone_works_without_the_window_libraries(alone):
    paths = alone["paths"]
    hello = call(paths, "hello")
    assert hello["edition"] == "terminal" and hello["root"]
    capabilities = hello["capabilities"]
    assert capabilities["image_editor"] is False and capabilities["embedded_browser"] is False
    assert capabilities["ambient_spotlight"] is False and capabilities["interactive_canvas"] is False

    # Pictures are read without Qt: a phone photo is attached, the editor belongs to Kira Desktop.
    photo = alone["tmp"] / "foto.jpg"
    buffer = io.BytesIO()
    Image.new("RGB", (1200, 800), (200, 120, 40)).save(buffer, "JPEG", quality=90)
    photo.write_bytes(buffer.getvalue())
    attachment = call(paths, "attachment.import", {"path": str(photo)})["attachment"]
    assert (attachment["width"], attachment["height"]) == (1200, 800)
    with pytest.raises(KiraError) as refused:
        call(paths, "image_edit.prepare", {"session_id": "s", "source": attachment["id"], "tool": "describe"})
    assert refused.value.code == "DESKTOP_ONLY"

    # A real turn: the provider's code, Kira's tools on the files, the answer.
    result = kira(alone, "-p", "Sistema il link con gli strumenti", "--json",
                  "--modello", "openai_compatible:modello-finto", timeout=120)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["ok"] and data["state"] == "completed"
    assert [tool["tool"] for tool in data["tools"]] == ["Lettura del file", "Scrittura del file",
                                                       "Cerca i link nella pagina"]
    assert 'href="/contatti.html"' in (alone["project"] / "contatti.html").read_text()
    assert window_modules(result.stderr) == []
    assert "Traceback" not in result.stderr

    doctor = kira(alone, "doctor")
    assert doctor.returncode == 0, doctor.stderr
    report = json.loads(doctor.stdout)
    assert report["service"]["edition"] == "terminal"
    assert report["openai_compatible"]["available"] is True
    assert window_modules(doctor.stderr) == []

    rpc = kira(alone, "rpc", "hello")
    assert rpc.returncode == 0 and json.loads(rpc.stdout)["edition"] == "terminal"
    # A key saved from Kira Terminal alone stays in a file only this user can read.
    call(paths, "settings.update", {"claude_api_enabled": True})
    saved = kira(alone, "rpc", "backend.account", json.dumps({
        "backend": "claude_api", "action": "configure", "api_key": "chiave-finta-di-prova"}))
    assert saved.returncode == 0, saved.stderr
    assert "chiave-finta-di-prova" not in saved.stdout
    key_files = [path for path in Path(alone["env"]["KIRA_HOME"]).rglob("account.json")
                 if "chiave-finta-di-prova" in path.read_text()]
    assert key_files and all(path.stat().st_mode & 0o777 == 0o600 for path in key_files)

    # The window's ways in: one sentence each, no trace, nothing of Qt loaded.
    for arguments in (["--finestra"], ["--spotlight"], ["--background"], ["spotlight"], ["browser-install"]):
        refused_run = kira(alone, *arguments)
        assert refused_run.returncode == 2, (arguments, refused_run.stderr)
        assert "solo in Kira Desktop" in refused_run.stderr and "Traceback" not in refused_run.stderr
        assert window_modules(refused_run.stderr) == []

    # kira update stops the service the same way, after a backup, before installing.
    from kira.terminal import update

    assert asyncio.run(update._stop_service(paths)) == ""
    alone["process"].wait(timeout=30)
    assert list(paths.data.rglob("kira-backup-*.sqlite3"))
    stopped = kira(alone, "stop-service")
    assert stopped.returncode == 0, stopped.stderr
    assert json.loads(stopped.stdout)["running"] is False
    assert window_modules(alone["log"].read_text(errors="replace")) == []
    assert "Traceback" not in alone["log"].read_text(errors="replace")
