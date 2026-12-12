"""Kira Local (preview) through the service: engine, start, reuse, idle stop, shutdown, errors.

llama-server is the stand-in of ``tests/fixtures/fake_llama_server.py`` behind a fake
installed engine; the Ollama models are synthetic GGUF headers in a temporary folder and the
hardware profile Kira Tune plans with is injected. No real model, GPU, Ollama or network
service is used: the only download is served by a local test server.
"""

import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import struct
import sys
import tarfile
import tempfile
import threading

import pytest
import pytest_asyncio

from kira.backends.kira_local import BACKEND, KiraLocal, KiraLocalBackend
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.providers import IN_PROCESS_BACKENDS, LOCAL_MODEL_BACKENDS, WEB_BACKENDS
from kira.local_engine import install
from kira.local_engine.builds import LLAMA_CPP_BUILD, VARIANTS, Asset, Variant
from kira.local_engine.hardware import GpuProbe
from kira.local_engine.install import WriteSettings
from kira.local_engine.machine import GIB, DiskInfo, HardwareProfile
from kira.local_engine.ollama_models import MODEL_MEDIA, PARAMS_MEDIA
from kira.local_engine.tune import TuneStore
from kira.service.server import Service

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process supervision")

FAKE = Path(__file__).parent / "fixtures" / "fake_llama_server.py"
CPU = VARIANTS["linux-cpu-x64"]


def profile(ram_total_gib: float = 64, available_gib: float | None = 48, cores: int = 4) -> HardwareProfile:
    """This computer as Kira Tune sees it (the CPU engine plans without GPUs)."""
    return HardwareProfile("linux", (), int(ram_total_gib * GIB),
                           None if available_gib is None else int(available_gib * GIB), cores, cores * 2,
                           DiskInfo("ssd", "nvme"))


# Fixtures -----------------------------------------------------------------------------


def _string(text: str) -> bytes:
    data = text.encode()
    return struct.pack("<Q", len(data)) + data


def _gguf(metadata: dict, tensors: list[str]) -> bytes:
    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(metadata))
    for key, value in metadata.items():
        body = _string(value) if isinstance(value, str) else struct.pack("<I", value)
        out += _string(key) + struct.pack("<I", 8 if isinstance(value, str) else 4) + body
    for name in tensors:
        out += _string(name) + struct.pack("<I", 2) + struct.pack("<QQ", 16, 4) + struct.pack("<IQ", 8, 0)
    return out + b"\0" * 64


def ollama_root(base: Path) -> Path:
    """Two models: ``alpha`` (num_ctx 65536 in its Modelfile) and ``beta`` (no num_ctx)."""
    root = base / "ollama" / "models"
    (root / "blobs").mkdir(parents=True)
    for index, (name, params) in enumerate((("alpha", b'{"num_ctx":65536}'), ("beta", b"{}"))):
        weights = _gguf({"general.architecture": "llama", "llama.block_count": 4,
                         "llama.context_length": 131072, "general.name": name}, ["blk.0.attn_q.weight"])
        weights_digest, params_digest = f"{index}" * 64, f"{index + 5}" * 64
        (root / "blobs" / f"sha256-{weights_digest}").write_bytes(weights)
        (root / "blobs" / f"sha256-{params_digest}").write_bytes(params)
        manifest = root / "manifests-v2" / "ollama.com" / "library" / name / "latest"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"layers": [
            {"mediaType": MODEL_MEDIA, "digest": f"sha256:{weights_digest}"},
            {"mediaType": PARAMS_MEDIA, "digest": f"sha256:{params_digest}"}]}))
    return root


def fake_engine(paths: Paths) -> Path:
    """An installed engine whose llama-server is the stand-in, with its recorded SHA-256."""
    root = install.engine_dir(paths)
    folder = root / CPU.folder
    folder.mkdir(parents=True)
    server = folder / "llama-server"
    server.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{FAKE}" "$@"\n')
    server.chmod(0o755)
    (folder / "libllama.so").write_bytes(b"library")
    files = install.digest_tree(folder)
    (root / "current.json").write_text(json.dumps({"build": CPU.build, "variant": CPU.id, "folder": CPU.folder,
                                                   "files": files}))
    return folder


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state not in ("Z", "X")


def llama_processes(folder: Path) -> list[int]:
    """Live stand-in servers whose model lies under ``folder`` (the profile's data)."""
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                command = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                continue
            if str(FAKE) in command and str(folder) in command and alive(int(entry.name)):
                found.append(int(entry.name))
    return found


@pytest_asyncio.fixture
async def kira(tmp_path, monkeypatch):
    with tempfile.TemporaryDirectory(prefix="kira-local-") as folder:
        services = []
        requests = tmp_path / "requests.jsonl"
        launches = tmp_path / "launches.jsonl"
        monkeypatch.setenv("FAKE_LLAMA_REQUESTS", str(requests))
        monkeypatch.setenv("FAKE_LLAMA_LAUNCHES", str(launches))

        async def start(*, engine=True, enabled=True, variant=CPU, settings=None, machine=None):
            base = Path(folder) / str(len(services))
            paths = Paths(*(base / name for name in ("config", "data", "state", "runtime")))
            service = Service(paths)
            local = KiraLocal(paths, service.settings, roots=[ollama_root(base)], probe=GpuProbe,
                              variant_for=lambda _probe: variant, system="linux",
                              machine=machine or (lambda _path: profile()))
            local.server_options = {"poll_interval": 0.05, "stop_timeout": 5.0}
            local.idle_check = 0.05
            service.kira_local = local
            services.append(service)
            await service.start()
            if engine:
                fake_engine(paths)
            if enabled or settings:
                await service.dispatch("settings.update", {"kira_local_enabled": enabled, **(settings or {})})
            project = (await service.dispatch("project.create", {"name": "Kira Local", "root": str(tmp_path)}))[
                "project"]
            return service, project

        start.requests = requests
        start.launches = launches
        yield start
        for service in services:
            await service.close()


async def new_chat(service, project, model="alpha", **settings):
    return (await service.dispatch("session.create", {"project_id": project["id"], "backend": BACKEND,
                                                      "model": model, "settings": {"tools": True, **settings}}))[
        "session"]


async def turn(service, session, index, text="say hello", *, wait=True):
    result = await service.dispatch("run.start", {"session_id": session["id"], "request_id": f"turn-{index}",
                                                  "prompt": f"Request {index}: {text}"})
    task = service.tasks.get(result["run"]["id"])
    if task and wait:
        await asyncio.wait_for(asyncio.shield(task), 60)
    return service.store.one("runs", result["run"]["id"])


def events(service, run_id, kind):
    return [event["payload"] for event in service.store.events(run_id)["events"] if event["type"] == kind]


def phases(service, run_id):
    return [payload.get("phase") for payload in events(service, run_id, "backend.notice")
            if payload.get("source") == BACKEND]


def assistant_text(service, run_id):
    return "".join(payload.get("content", "") for payload in events(service, run_id, "message.completed"))


# Registration and settings -----------------------------------------------------------------


def test_registered_as_a_local_in_process_provider_with_kira_tools():
    assert BACKEND in IN_PROCESS_BACKENDS and BACKEND in WEB_BACKENDS and BACKEND in LOCAL_MODEL_BACKENDS


async def test_off_by_default_and_refused_until_turned_on(kira):
    service, project = await kira(enabled=False)
    assert service.settings()["kira_local_enabled"] is False
    assert service.settings()["kira_local_idle_minutes"] == 10
    with pytest.raises(KiraError, match="Settings → Connections"):
        await new_chat(service, project)
    discovered = await service.dispatch("backend.discover", {"backend": BACKEND})
    assert discovered["available"] is False and discovered["models"] == []
    with pytest.raises(KiraError):
        await service.dispatch("settings.update", {"kira_local_enabled": "yes"})
    with pytest.raises(KiraError):
        await service.dispatch("settings.update", {"kira_local_idle_minutes": 0})


async def test_the_models_on_disk_are_listed_with_their_modelfile_context(kira):
    service, project = await kira()
    discovered = await service.dispatch("backend.discover", {"backend": BACKEND})
    assert discovered["available"] is True
    models = {model["id"]: model for model in discovered["models"]}
    assert sorted(models) == ["alpha", "beta"]
    assert (models["alpha"]["context_window"], models["alpha"]["context_window_source"]) == (
        65536, "ollama_modelfile")
    assert (models["beta"]["context_window"], models["beta"]["context_window_source"]) == (
        16384, "kira_local_default")
    assert models["alpha"]["tools_metadata"] is True and models["alpha"]["tool_probe"] == "not_run"
    with pytest.raises(KiraError, match="does not support"):
        await new_chat(service, project, think=True)
    status = await service.dispatch("backend.account", {"backend": BACKEND, "action": "status"})
    assert status["enabled"] is True and status["running"] is None
    assert status["engine"] == {"build": LLAMA_CPP_BUILD, "variant": CPU.id, "verified": False}
    assert status["download"]["bytes"] == CPU.download_bytes


# The server's life ------------------------------------------------------------------------


async def test_the_first_turn_starts_llama_server_and_chat_and_tools_work(kira):
    service, project = await kira()
    session = await new_chat(service, project)
    completed = await turn(service, session, 0)
    assert completed["state"] == "completed", completed["error"]
    assert assistant_text(service, completed["id"]) == "Hello from alpha"
    assert phases(service, completed["id"])[:3] == ["verify", "start", "ready"]
    server = service.kira_local.server
    assert server is not None and alive(server.pid)
    assert server.launch.ctx_size == 65536 and server.launch.alias == "alpha"
    assert (server.launch.n_gpu_layers, server.launch.n_cpu_moe) == (0, None)  # CPU engine: no GPU
    # The tool probe passed, then the chat request carried Kira's tools.
    sent = [json.loads(line) for line in kira.requests.read_text().splitlines()]
    assert sent[0]["tools"] == ["kira_probe"] and "read_file" in sent[-1]["tools"]
    assert all(request["model"] == "alpha" for request in sent)
    # "Context and memory": Kira's compaction, with the window that llama-server reports.
    status = events(service, completed["id"], "context.status")[-1]
    assert status["context_window"] == 65536 and status["capacity_source"] == "endpoint_server"
    snapshot = await service.dispatch("session.context", {"project_id": project["id"], "session_id": session["id"]})
    assert snapshot["mode"] == "automatic_kira"
    discovered = await service.dispatch("backend.discover", {"backend": BACKEND})
    alpha = next(model for model in discovered["models"] if model["id"] == "alpha")
    assert alpha["tool_probe"] == "passed" and alpha["context_window_source"] == "endpoint_server"


async def test_the_server_is_reused_and_restarted_when_the_model_or_context_changes(kira):
    service, project = await kira()
    alpha = await new_chat(service, project)
    assert (await turn(service, alpha, 0))["state"] == "completed"
    first = service.kira_local.server.pid
    assert (await turn(service, alpha, 1))["state"] == "completed"
    assert service.kira_local.server.pid == first
    beta = await new_chat(service, project, model="beta")
    completed = await turn(service, beta, 2)
    assert completed["state"] == "completed", completed["error"]
    assert assistant_text(service, completed["id"]) == "Hello from beta"
    second = service.kira_local.server.pid
    assert second != first and not alive(first)
    # The chat's "Requested context" changes the launch: one more restart.
    await service.dispatch("session.configure", {"project_id": project["id"], "session_id": beta["id"],
                                                 "model": "beta", "num_ctx": 32768})
    assert (await turn(service, beta, 3))["state"] == "completed"
    assert service.kira_local.server.launch.ctx_size == 32768 and not alive(second)
    assert len(llama_processes(service.paths.data)) == 1


async def test_llama_server_stops_after_the_idle_time(kira):
    service, project = await kira()
    service.kira_local.idle_after = lambda: 0.3
    session = await new_chat(service, project)
    assert (await turn(service, session, 0))["state"] == "completed"
    pid = service.kira_local.server.pid
    for _ in range(100):
        if service.kira_local.server is None and not alive(pid):
            break
        await asyncio.sleep(0.05)
    assert service.kira_local.server is None and not alive(pid)
    # The next turn starts it again.
    assert (await turn(service, session, 1))["state"] == "completed"
    assert service.kira_local.server is not None


async def test_turning_kira_local_off_stops_it(kira):
    service, project = await kira()
    session = await new_chat(service, project)
    assert (await turn(service, session, 0))["state"] == "completed"
    pid = service.kira_local.server.pid
    await service.dispatch("settings.update", {"kira_local_enabled": False})
    assert service.kira_local.server is None and not alive(pid)


async def test_closing_the_service_leaves_no_process(kira):
    service, project = await kira()
    session = await new_chat(service, project)
    assert (await turn(service, session, 0))["state"] == "completed"
    pid = service.kira_local.server.pid
    assert llama_processes(service.paths.data) == [pid]
    await service.close()
    assert not alive(pid) and llama_processes(service.paths.data) == []


# The engine ------------------------------------------------------------------------------------


async def test_a_modified_engine_is_refused_and_can_be_reinstalled(kira):
    service, project = await kira()
    folder = install.engine_dir(service.paths) / CPU.folder
    (folder / "libllama.so").write_bytes(b"tampered")
    session = await new_chat(service, project)
    failed = await turn(service, session, 0)
    assert failed["state"] == "failed" and "modified" in failed["error"] and "Reinstall" in failed["error"]
    state = events(service, failed["id"], "run.state")[-1]
    assert state["outcome"] == {"error_code": "LOCAL_ENGINE_MODIFIED"}
    assert service.kira_local.server is None and llama_processes(service.paths.data) == []
    status = await service.dispatch("backend.account", {"backend": BACKEND, "action": "reinstall"})
    assert status["engine"] is None and not folder.exists()


class _Slow(BaseHTTPRequestHandler):
    data = b""

    def do_GET(self):  # noqa: N802 - http.server API
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.data)))
        self.end_headers()
        self.wfile.write(self.data)

    def log_message(self, *args):
        pass


@pytest.fixture
def archive_server():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        payload = os.urandom(200_000)
        info = tarfile.TarInfo("llama-server")
        info.size, info.mode = len(payload), 0o755
        archive.addfile(info, io.BytesIO(payload))
    data = buffer.getvalue()
    handler = type("Slow", (_Slow,), {"data": data})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/llama.tar.gz"
    try:
        yield Variant("linux-cpu-x64", "linux", "cpu", (Asset("llama.tar.gz", url, len(data),
                                                              hashlib.sha256(data).hexdigest()),))
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(5)


async def test_the_engine_download_shows_progress_and_can_be_cancelled(kira, archive_server):
    service, project = await kira(engine=False, variant=archive_server)
    # Slow, gentle writes, so that the turn is stopped in the middle of the download.
    service.kira_local.install_settings = WriteSettings(bytes_per_second=20_000, sync_every=8192, chunk_size=4096)
    session = await new_chat(service, project)
    started = await turn(service, session, 0, wait=False)
    for _ in range(200):
        if "download" in phases(service, started["id"])[1:]:
            break
        await asyncio.sleep(0.05)
    progress = [payload for payload in events(service, started["id"], "backend.notice")
                if payload.get("phase") == "download"]
    assert progress[0]["total"] == archive_server.download_bytes and progress[-1]["done"] > 0
    await service.dispatch("run.cancel", {"run_id": started["id"]})
    task = service.tasks.get(started["id"])
    if task:
        await asyncio.wait_for(asyncio.shield(task), 30)
    cancelled = service.store.one("runs", started["id"])
    assert cancelled["state"] == "cancelled"
    assert "cancelled" in phases(service, started["id"])
    await asyncio.wait_for(service.kira_local._install_done.wait(), 10)
    assert install.installed_engine(service.paths) is None
    assert [entry.name for entry in install.engine_dir(service.paths).iterdir()] == []


async def test_the_engine_is_downloaded_and_verified_on_the_first_turn(kira, archive_server):
    service, project = await kira(engine=False, variant=archive_server)
    service.kira_local.install_settings = WriteSettings(bytes_per_second=None, sync_every=1 << 20)
    session = await new_chat(service, project)
    finished = await turn(service, session, 0)
    # The archive's llama-server is random bytes: it is installed, then fails to start.
    assert finished["state"] == "failed"
    assert {"download", "extract", "start"} <= set(phases(service, finished["id"]))
    engine = install.installed_engine(service.paths)
    assert engine is not None
    install.verify_engine(service.paths, engine)


async def test_backend_reports_a_disabled_provider_in_discover(tmp_path):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    local = KiraLocal(paths, lambda: {"kira_local_enabled": False}, roots=[], probe=GpuProbe)
    backend = KiraLocalBackend(local)
    try:
        result = await backend.discover()
    finally:
        await backend.close()
    assert result["available"] is False and "Settings" in result["error"]


# Kira Tune's plan at every start -------------------------------------------------------------


def launches(kira) -> list[dict]:
    path = kira.launches
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def notice(service, run_id, phase):
    return next(payload for payload in events(service, run_id, "backend.notice")
                if payload.get("source") == BACKEND and payload.get("phase") == phase)


async def account(service, action, **params):
    return await service.dispatch("backend.account", {"backend": BACKEND, "action": action, **params})


async def test_the_plan_starts_llama_server_with_the_memory_measured_while_it_is_stopped(kira):
    measured = []
    holder = {}

    def machine(path):
        # Which of Kira's llama-servers were running while the free memory was measured.
        measured.append((path, llama_processes(holder["service"].paths.data)))
        return profile(cores=6)

    service, project = await kira(machine=machine)
    holder["service"] = service
    alpha = await new_chat(service, project)
    completed = await turn(service, alpha, 0)
    assert completed["state"] == "completed", completed["error"]
    launch = launches(kira)[-1]
    assert (launch["threads"], launch["fit"], launch["ubatch"], launch["batch"], launch["n_gpu_layers"],
            launch["ctx"]) == ("6", "off", "512", "2048", "0", "65536")
    assert len(measured) == 1 and measured[0][1] == [] and service.paths.data in measured[0][0].parents
    start = notice(service, completed["id"], "start")
    assert start["plan"]["can_start"] is True and start["plan"]["threads"] == 6
    assert start["plan"]["ram"]["available"] == 48 * GIB and {"code": "cpu_only"} in start["warnings"]
    # The same model and context: the server is reused, nothing is measured again.
    assert (await turn(service, alpha, 1))["state"] == "completed"
    first = service.kira_local.server.pid
    assert len(measured) == 1
    # Another model: Kira's server is stopped first, then the memory is measured.
    beta = await new_chat(service, project, model="beta")
    assert (await turn(service, beta, 2))["state"] == "completed"
    assert len(measured) == 2 and measured[1][1] == [] and not alive(first)
    status = await account(service, "status")
    assert status["plan"]["model"] == "beta" and status["plan"]["refused"] is False
    assert status["last_model"] == {"model": "beta", "requested_context": None}


async def test_a_start_that_would_exhaust_the_ram_is_refused_with_the_numbers_and_alternatives(kira):
    from kira.ui.kira_local import plan_summary_text, progress_text
    from kira.ui.run_errors import run_error_presentation

    # 16 GB of RAM, 8 free: 131072 tokens of context would need more than that.
    service, project = await kira(machine=lambda _path: profile(16, 8))
    session = await new_chat(service, project, model="beta")
    await service.dispatch("session.configure", {"project_id": project["id"], "session_id": session["id"],
                                                 "model": "beta", "num_ctx": 131072})
    failed = await turn(service, session, 0)
    assert failed["state"] == "failed"
    assert "did not start beta" in failed["error"] and "GB of RAM" in failed["error"]
    outcome = events(service, failed["id"], "run.state")[-1]["outcome"]
    plan = outcome["plan"]
    assert outcome["error_code"] == "LOCAL_PLAN_REFUSED" and plan["can_start"] is False
    blocker = plan["blockers"][0]
    assert blocker["code"] == "ram_insufficient" and blocker["available"] == 8 * GIB
    assert blocker["needed"] > blocker["available"] and blocker["missing"] == blocker["needed"] - blocker["available"]
    assert {"code": "reduce_context", "context": 65536} in plan["alternatives"]
    assert "close_programs" in [note["code"] for note in plan["alternatives"]]
    # Nothing was started.
    assert launches(kira) == [] and service.kira_local.server is None
    assert llama_processes(service.paths.data) == []
    # The KIRA LOCAL row and the error card explain it with the numbers and what to do.
    refused = notice(service, failed["id"], "refused")
    assert refused["plan"] == plan
    text = progress_text(refused)
    assert "non ha avviato beta" in text and "8,0 GB" in text and "65536" in text and "chiudere programmi" in text
    card = run_error_presentation({**failed, "outcome": outcome}, "", fallback_model="beta")
    assert card["summary"] == text
    status = await account(service, "status")
    assert status["plan"]["refused"] is True and plan_summary_text(status["plan"]) == text
    # With the Modelfile's context (16384 by default) the same model starts.
    await service.dispatch("session.configure", {"project_id": project["id"], "session_id": session["id"],
                                                 "model": "beta", "num_ctx": 0})
    assert (await turn(service, session, 1))["state"] == "completed"


async def test_plan_warnings_reach_the_kira_local_row_and_settings_and_the_trial_is_suggested_once(kira):
    from kira.ui.kira_local import plan_summary_text, progress_text

    # 64 GB with 14 free: the reserve (15%) leaves only about 1 GB of margin.
    service, project = await kira(machine=lambda _path: profile(64, 14))
    session = await new_chat(service, project)
    completed = await turn(service, session, 0)
    assert completed["state"] == "completed", completed["error"]
    start, ready = notice(service, completed["id"], "start"), notice(service, completed["id"], "ready")
    assert "ram_tight" in [note["code"] for note in start["warnings"]] and ready["warnings"] == start["warnings"]
    assert "RAM al limite" in progress_text(start) and "RAM al limite" in progress_text(ready)
    assert ready["tune_hint"] is True and ready["tuned"] is False
    assert "Ottimizza per questo PC" in progress_text(ready)
    status = await account(service, "status")
    summary = plan_summary_text(status["plan"])
    assert "Ultimo piano per alpha" in summary and "RAM al limite" in summary
    # The suggestion is shown once per model.
    await account(service, "stop")
    again = await turn(service, session, 1)
    assert notice(service, again["id"], "ready")["tune_hint"] is False


# Kira Tune's trial ------------------------------------------------------------------------------


async def tune_finished(service, seconds=30.0):
    for _ in range(int(seconds / 0.05)):
        status = await account(service, "status")
        if status["tune"] and status["tune"]["state"] != "running":
            return status
        await asyncio.sleep(0.05)
    raise AssertionError("Kira Tune did not finish")


async def test_kira_tune_measures_nearby_configurations_and_the_next_start_reuses_the_fastest(kira, monkeypatch):
    from kira.ui.kira_local import progress_text, tune_text

    # The stand-in reports these speeds (prompt, generation) for each micro-batch; 256 runs out of memory.
    monkeypatch.setenv("FAKE_LLAMA_SPEEDS", json.dumps({"None/512": [150, 20], "None/1024": [210, 26],
                                                        "None/256": "oom"}))
    service, project = await kira()
    with pytest.raises(KiraError) as error:
        await account(service, "tune")
    assert error.value.code == "LOCAL_TUNE_NO_MODEL"
    session = await new_chat(service, project)
    assert (await turn(service, session, 0))["state"] == "completed"
    chat = service.kira_local.server.pid
    started = await account(service, "tune")
    assert started["tune"]["state"] == "running" and started["tune"]["model"] == "alpha"
    tune = (await tune_finished(service))["tune"]
    assert tune["state"] == "done", tune
    assert [(row["label"], row["ok"], row["error"]) for row in tune["results"]] == [
        ("plan", True, None), ("ubatch_1024", True, None), ("ubatch_256", False, "out_of_memory")]
    assert tune["before"] == {"generation_tps": 20.0, "prompt_tps": 150.0}
    assert tune["after"]["label"] == "ubatch_1024" and tune["after"]["generation_tps"] == 26.0
    # The chat's server was stopped first; every trial server was stopped after its measure.
    assert not alive(chat) and service.kira_local.server is None and llama_processes(service.paths.data) == []
    assert [launch["ubatch"] for launch in launches(kira)[-3:]] == ["512", "1024", "256"]
    (record,) = TuneStore(service.paths.data / "local-engine" / "tune.json").load()
    assert (record.ubatch, record.context, record.label) == (1024, 65536, "ubatch_1024")
    text = tune_text(tune)
    assert "Prima: 20,0 token/s" in text and "Ora: 26,0 token/s" in text and "65536" in text
    # The next start uses the remembered configuration, and says so.
    completed = await turn(service, session, 1)
    assert completed["state"] == "completed", completed["error"]
    assert launches(kira)[-1]["ubatch"] == "1024" and service.kira_local.server.launch.ubatch_size == 1024
    ready = notice(service, completed["id"], "ready")
    assert ready["tuned"] is True and ready["tune_hint"] is False
    assert "tuned_config" in [note["code"] for note in ready["warnings"]]
    assert "Kira Tune" in progress_text(ready)


async def test_kira_tune_waits_for_chats_and_can_be_cancelled(kira, monkeypatch):
    service, project = await kira()
    session = await new_chat(service, project)
    assert (await turn(service, session, 0))["state"] == "completed"
    # A chat is receiving an answer: the trial does not start.
    async with service.kira_local.use("alpha"):
        with pytest.raises(KiraError) as error:
            await account(service, "tune")
        assert error.value.code == "LOCAL_ENGINE_BUSY"
    # A trial whose llama-server never gets ready.
    monkeypatch.setenv("FAKE_LLAMA_LOAD_SECONDS", "inf")
    assert (await account(service, "tune"))["tune"]["state"] == "running"
    for _ in range(200):
        if service.kira_local._trial_server is not None and llama_processes(service.paths.data):
            break
        await asyncio.sleep(0.05)
    trial = llama_processes(service.paths.data)
    assert len(trial) == 1
    # Meanwhile chats are told to wait.
    waiting = await turn(service, session, 1)
    assert waiting["state"] == "failed"
    assert events(service, waiting["id"], "run.state")[-1]["outcome"]["error_code"] == "LOCAL_TUNE_RUNNING"
    with pytest.raises(KiraError) as error:
        await account(service, "tune")
    assert error.value.code == "LOCAL_TUNE_RUNNING"
    status = await account(service, "tune_cancel")
    assert status["tune"]["state"] == "cancelled" and not alive(trial[0])
    assert llama_processes(service.paths.data) == []
    assert TuneStore(service.paths.data / "local-engine" / "tune.json").load() == []
    monkeypatch.setenv("FAKE_LLAMA_LOAD_SECONDS", "0")
    assert (await turn(service, session, 2))["state"] == "completed"


async def test_closing_the_service_cancels_a_running_trial(kira, monkeypatch):
    service, project = await kira()
    session = await new_chat(service, project)
    assert (await turn(service, session, 0))["state"] == "completed"
    monkeypatch.setenv("FAKE_LLAMA_LOAD_SECONDS", "inf")
    await account(service, "tune")
    for _ in range(200):
        if llama_processes(service.paths.data):
            break
        await asyncio.sleep(0.05)
    assert llama_processes(service.paths.data)
    await service.close()
    assert llama_processes(service.paths.data) == [] and not service.kira_local.tuning


# Texts ----------------------------------------------------------------------------------------


def _english_catalog() -> dict:
    catalog = {}
    for path in (Path(__file__).parents[1] / "src/kira/ui/translations/en").glob("*.json"):
        catalog.update(json.loads(path.read_text(encoding="utf-8")))
    return catalog


def test_every_engine_error_code_has_an_italian_and_english_explanation():
    import re

    from kira.ui.run_errors import run_error_presentation
    from kira.ui.service_errors import error_summary, local_engine_error_summary

    source = "\n".join(path.read_text() for path in (Path(__file__).parents[1] / "src/kira").rglob("*.py")
                       if "local_engine" in path.parts or path.name == "kira_local.py")
    codes = set(re.findall(r'"((?:LOCAL|OLLAMA|GGUF)_[A-Z_]+)"', source)) - {"OLLAMA_MODELS"}
    assert {"LOCAL_ENGINE_MODIFIED", "LOCAL_ENGINE_CANCELLED", "LOCAL_DISABLED", "GGUF_INVALID"} <= codes
    english = _english_catalog()
    for code in codes:
        summary = local_engine_error_summary(code)
        assert summary and error_summary(code) == summary and summary in english, code
    card = run_error_presentation({"id": "r", "state": "failed", "error": "Kira Local (preview): modified",
                                   "outcome": {"error_code": "LOCAL_ENGINE_MODIFIED"}}, "")
    assert card["summary"] == local_engine_error_summary("LOCAL_ENGINE_MODIFIED")
    assert "Reinstallalo" in card["summary"] and card["errorPreview"] == "Kira Local (preview): modified"


def test_progress_notices_read_as_one_translated_line():
    from kira.ui.kira_local import progress_text

    english = _english_catalog()
    texts = [progress_text({"phase": "download", "done": 12_000_000, "total": 377_000_000}),
             progress_text({"phase": "verify"}),
             progress_text({"phase": "start", "model": "qwen4-35b-iq2s", "context_window": 65536}),
             progress_text({"phase": "cancelled"})]
    assert texts[0] == ("Kira Local: scarico il motore llama.cpp da GitHub (12 di 377 MB). "
                        "Premi Ferma per annullare.")
    assert "qwen4-35b-iq2s" in texts[2] and "65536" in texts[2]
    templates = [key for key in english if key.startswith("Kira Local: ")]
    assert len(templates) >= 6


def test_plan_and_tune_texts_are_translated_and_read_well():
    import ast

    from kira.ui import kira_local as texts

    english = _english_catalog()
    sources = []
    for module in ("src/kira/ui/kira_local.py", "src/kira/ui/service_errors.py"):
        tree = ast.parse((Path(__file__).parents[1] / module).read_text(encoding="utf-8"))
        sources += [node.args[0].value for node in ast.walk(tree) if isinstance(node, ast.Call)
                    and getattr(node.func, "id", "") == "tr" and node.args and isinstance(node.args[0], ast.Constant)]
    assert len(sources) > 40
    assert [source for source in sources if source not in english] == []
    warnings = [{"code": "context_reduced", "requested": 262144, "context": 65536},
                {"code": "projector_in_ram", "bytes": 900 * 1024 * 1024},
                {"code": "partial_offload", "gpu_layers": 30, "layers": 41},
                {"code": "experts_in_ram", "layers": 12, "bytes": 3 * GIB}, {"code": "lookup_tables_in_ram"}]
    lines = texts.plan_warnings_text(warnings)
    assert len(lines) == 3  # experts and look-up tables in RAM are the plan working as intended
    assert "da 262144 a 65536" in lines[0] and "0,9 GB" in lines[1] and "30 strati su 41" in lines[2]
    start = texts.progress_text({"phase": "start", "model": "qwen4-35b-iq2s", "context_window": 65536,
                                 "warnings": warnings})
    assert start.startswith("Kira Local: avvio llama-server con qwen4-35b-iq2s") and "proiettore" in start
    assert texts.tune_text({"state": "running", "model": "m", "step": 2, "total": 4}).startswith(
        "Kira Tune prova la configurazione 2 di 4")
    assert "annullata" in texts.tune_text({"state": "cancelled"})
    # Prompt cache and commit limit: the sentences carry the numbers.
    memory = texts.plan_warnings_text([
        {"code": "prompt_cache_reduced", "cache_ram": 0, "default": 8 * GIB},
        {"code": "prompt_cache_reduced", "cache_ram": 2 * GIB, "default": 8 * GIB},
        {"code": "commit_page_file_grows", "needed": 16 * GIB, "available": 12 * GIB, "missing": 4 * GIB},
        {"code": "commit_over_limit", "needed": 16 * GIB, "available": 12 * GIB, "missing": 4 * GIB}])
    assert "Cache delle chat spenta" in memory[0] and "ridotta a 2,0 GB (di solito 8,0 GB)" in memory[1]
    assert "allargherà il file di paging" in memory[2] and "16,0 GB" in memory[2] and "12,0 GB" in memory[2]
    assert "non sa se Windows può allargare" in memory[3]
    refused = texts.refusal_text("qwen", {
        "commit": {"reserve": 2 * GIB}, "ram": {"resident": 6 * GIB, "reserve": 4 * GIB, "available": 12 * GIB},
        "blockers": [{"code": "commit_insufficient", "needed": 16 * GIB, "available": 11 * GIB, "missing": 5 * GIB}],
        "alternatives": [{"code": "page_file_larger", "size": 5 * GIB}, {"code": "free_commit", "free": 5 * GIB}]})
    assert "Windows non può riservargli abbastanza memoria" in refused and "16,0 GB" in refused
    assert "file di paging, o allargarlo di almeno 5,0 GB" in refused and "liberare almeno 5,0 GB di memoria" in refused
    assert "per non bloccare il PC" not in refused
