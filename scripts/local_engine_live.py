#!/usr/bin/env python3
"""A light live check of Kira Local's engine pieces, outside the automated tests.

``linux``: installs the pinned Linux x64 CPU build (a few tens of MB) into a disposable
Kira profile under ``--work``, starts llama-server with a tiny GGUF model on the CPU
(``--threads 2``), sends one short chat, stops it and checks that no process is left. Tiny
models cannot use tools, so the chat is plain text. ``--fetch-model`` downloads the pinned
SmolLM2-135M-Instruct Q4_0 (92 MB, SHA-256 checked) into ``--work/models``; ``--model``
uses another small GGUF instead. Nothing is written to the repository::

    .venv/bin/python scripts/local_engine_live.py linux --work ~/kira-local-check --fetch-model

``provider``: the whole Kira Local provider path, headless: an in-process Kira service with
Kira Local turned on, a synthetic Ollama models folder that hard-links the tiny GGUF, the
engine installed by the provider on the first turn (``--archive`` serves an already
downloaded Linux CPU archive from 127.0.0.1, so nothing is fetched from the internet), one
chat turn without tools on the CPU with ``--threads 2``, then the service closes and no
llama-server may be left::

    .venv/bin/python scripts/local_engine_live.py provider --work ~/kira-local-check \
        --model ~/kira-local-check/models/SmolLM2-135M-Instruct-Q4_0.gguf \
        --archive ~/downloads/llama-b13120-bin-ubuntu-x64.tar.gz

``windows-job``: only the Windows Job Object, with dummy child processes and no
llama-server. A stand-in service puts a child in a kill-on-close job and is then terminated
as in a crash: the child must end with it. From WSL, with the Windows Python of the app::

    PY="/mnt/c/Users/<user>/AppData/Local/Programs/Kira Desktop/venv/Scripts/python.exe"
    "$PY" -B "$(wslpath -w scripts/local_engine_live.py)" windows-job
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

TINY_MODEL = ("https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/main/"
              "SmolLM2-135M-Instruct-Q4_0.gguf")
TINY_SIZE = 91893088
TINY_SHA256 = "bcc3af2849ad6095af57e9b5cd43775256efdc66e306acb529172f92d0c04b03"


def _fetch_model(directory: Path) -> Path:
    target = directory / "SmolLM2-135M-Instruct-Q4_0.gguf"
    if target.is_file() and target.stat().st_size == TINY_SIZE:
        return target
    directory.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    digest = hashlib.sha256()
    with urllib.request.urlopen(TINY_MODEL, timeout=60) as response, open(partial, "wb") as stream:
        while chunk := response.read(1024 * 1024):
            digest.update(chunk)
            stream.write(chunk)
    if partial.stat().st_size != TINY_SIZE or digest.hexdigest() != TINY_SHA256:
        partial.unlink()
        raise SystemExit("The tiny model does not match its SHA-256")
    partial.replace(target)
    return target


def _processes_from(directory: Path) -> list[int]:
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if Path(os.readlink(entry / "exe")).is_relative_to(directory):
                    found.append(int(entry.name))
            except OSError:
                continue
    return found


async def _linux(args: argparse.Namespace) -> int:
    import httpx

    from kira.domain.paths import Paths
    from kira.local_engine.builds import VARIANTS
    from kira.local_engine.gguf import read_header
    from kira.local_engine.install import Progress, install_engine
    from kira.local_engine.supervisor import LlamaServer, ModelLaunch, default_log_path

    work = Path(args.work).expanduser().absolute()
    paths = Paths(*(work / "kira-home" / part for part in ("config", "data", "state", "runtime")))
    model = Path(args.model).expanduser() if args.model else _fetch_model(work / "models") if args.fetch_model else None
    if model is None:
        raise SystemExit("Pass --model PATH or --fetch-model")
    print("model header:", json.dumps(read_header(model, with_tensors=False).summary()))
    shown = [-1]

    def progress(event: Progress) -> None:
        step = int(event.done * 10 / max(event.total, 1))
        if event.phase == "done" or step != shown[0]:
            shown[0] = step
            print(f"  {event.phase} {event.asset or ''} {event.done}/{event.total}")

    started = time.monotonic()
    engine = await asyncio.to_thread(install_engine, paths, VARIANTS["linux-cpu-x64"], progress=progress)
    print(f"engine: {engine.directory} ({time.monotonic() - started:.1f} s)")
    server = LlamaServer(engine.server("linux"),
                         ModelLaunch(model, ctx_size=2048, n_gpu_layers=0, threads=2, alias="kira-local-live"),
                         log_path=default_log_path(paths), startup_timeout=180)
    started = time.monotonic()
    await server.start()
    pid = server.pid
    try:
        print(f"ready in {time.monotonic() - started:.1f} s on {server.base_url}, n_ctx={server.n_ctx}, "
              f"build={server.props.get('build_info')}")
        async with server.use(), httpx.AsyncClient(base_url=server.base_url, trust_env=False, timeout=120) as client:
            refused = await client.post("/v1/chat/completions", json={})
            answer = await client.post("/v1/chat/completions",
                                       headers={"Authorization": f"Bearer {server.api_key}"},
                                       json={"messages": [{"role": "user", "content": "Say hello in one short sentence."}],
                                             "max_tokens": 32, "temperature": 0})
        print("without key:", refused.status_code)
        print("chat:", answer.status_code, json.dumps(answer.json()["choices"][0]["message"]["content"]))
        print("timings:", json.dumps(answer.json().get("timings", {})))
    finally:
        await server.stop()
    left = _processes_from(engine.directory)
    print(f"stopped: pid {pid} running={server.running}; processes left from the engine folder: {left}")
    print("log:", default_log_path(paths))
    return 0 if not left and not server.running else 1


def _serve_file(path: Path) -> tuple[Any, str]:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    data = path.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server API
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: Any) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/{path.name}"


async def _provider(args: argparse.Namespace) -> int:
    from dataclasses import replace

    from kira.backends.kira_local import BACKEND, KiraLocal
    from kira.domain.paths import Paths
    from kira.local_engine.builds import VARIANTS, Asset
    from kira.local_engine.hardware import GpuProbe
    from kira.local_engine.launch import launch_for
    from kira.local_engine.ollama_models import MODEL_MEDIA, PARAMS_MEDIA
    from kira.service.server import Service

    work = Path(args.work).expanduser().absolute()
    paths = Paths(*(work / "kira-home" / part for part in ("config", "data", "state", "runtime")))
    model = Path(args.model).expanduser().absolute()
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    # A synthetic Ollama folder: a manifest, a params blob and a hard link to the GGUF.
    root = work / "ollama" / "models"
    blobs = root / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    weights = blobs / f"sha256-{digest}"
    if not weights.exists():
        os.link(model, weights)
    params = json.dumps({"num_ctx": 2048}).encode()
    params_digest = hashlib.sha256(params).hexdigest()
    (blobs / f"sha256-{params_digest}").write_bytes(params)
    manifest = root / "manifests-v2" / "ollama.com" / "library" / "kira-live-tiny" / "latest"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"layers": [{"mediaType": MODEL_MEDIA, "digest": f"sha256:{digest}"},
                                               {"mediaType": PARAMS_MEDIA, "digest": f"sha256:{params_digest}"}]}))
    variant = VARIANTS["linux-cpu-x64"]
    httpd = None
    if args.archive:
        archive = Path(args.archive).expanduser()
        httpd, url = _serve_file(archive)
        (pinned,) = variant.assets
        variant = replace(variant, assets=(Asset(pinned.name, url, pinned.size, pinned.sha256),))
    service = Service(paths)
    local = KiraLocal(paths, service.settings, roots=[root], probe=GpuProbe, variant_for=lambda _probe: variant,
                      system="linux")

    def two_threads(*args, **options):
        # Kira Tune's plan, kept light on a computer that may be in use.
        planned = launch_for(*args, **options)
        return replace(planned, launch=replace(planned.launch, threads=2))

    local.launch_builder = two_threads
    local.server_options = {"startup_timeout": 180}
    service.kira_local = local
    pids: list[int] = []
    ok = False
    await service.start()
    try:
        await service.dispatch("settings.update", {"kira_local_enabled": True})
        listed = await service.dispatch("backend.discover", {"backend": BACKEND})
        print("models:", [(row["id"], row["context_window"], row["context_window_source"])
                          for row in listed["models"]])
        (work / "project").mkdir(exist_ok=True)
        project = (await service.dispatch("project.create", {"name": "Kira Local live", "root": str(work / "project")}))[
            "project"]
        session = (await service.dispatch("session.create", {"project_id": project["id"], "backend": BACKEND,
                                                             "model": "kira-live-tiny", "settings": {"tools": False}}))[
            "session"]
        started = time.monotonic()
        result = await service.dispatch("run.start", {"session_id": session["id"], "request_id": f"live-{time.time_ns()}",
                                                      "prompt": "Say hello in one short sentence."})
        task = service.tasks.get(result["run"]["id"])
        if task:
            await asyncio.wait_for(asyncio.shield(task), 600)
        run = service.store.one("runs", result["run"]["id"])
        events = service.store.events(run["id"])["events"]
        notices = [event["payload"] for event in events if event["type"] == "backend.notice"
                   and event["payload"].get("source") == BACKEND]
        phases = []
        for notice in notices:
            if not phases or phases[-1] != notice["phase"]:
                phases.append(notice["phase"])
        text = "".join(event["payload"].get("content", "") for event in events if event["type"] == "message.completed")
        print(f"turn: {run['state']} in {time.monotonic() - started:.1f} s; phases: {phases}")
        print("answer:", json.dumps(text[:300]), run.get("error") or "")
        server = local.server
        if server is not None:
            pids.append(server.pid or 0)
            print(f"llama-server pid {server.pid}, n_ctx={server.n_ctx}, threads={server.launch.threads}")
        ok = run["state"] == "completed" and bool(text.strip())
    finally:
        await service.close()
        if httpd is not None:
            httpd.shutdown()
    left = _processes_from(paths.data)
    print(f"service closed; processes left from the profile: {left}")
    print("log:", paths.state / "local-engine" / "llama-server.log")
    return 0 if ok and not left else 1


def _windows_alive(pid: int) -> bool:
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED
    if not handle:
        return False
    try:
        return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
    finally:
        kernel32.CloseHandle(handle)


def _dummy_child() -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                            creationflags=subprocess.CREATE_NO_WINDOW)  # type: ignore[attr-defined]


def _windows_job_service() -> int:
    from kira.local_engine.winjob import KillOnCloseJob
    job = KillOnCloseJob()
    child = _dummy_child()
    job.assign(int(child._handle))  # type: ignore[attr-defined]
    print(child.pid, flush=True)
    time.sleep(120)
    return 0


def _wait_gone(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while _windows_alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def _windows_job() -> int:
    from kira.local_engine.winjob import KillOnCloseJob
    ok = True
    job = KillOnCloseJob()
    child = _dummy_child()
    job.assign(int(child._handle))  # type: ignore[attr-defined]
    alive = _windows_alive(child.pid)
    job.close()
    closed = _wait_gone(child.pid, 5)
    print(f"closing the job: child alive before={alive}, ended after={closed}")
    ok &= alive and closed
    service = subprocess.Popen([sys.executable, "-B", __file__, "windows-job-service"], stdout=subprocess.PIPE,
                               text=True, creationflags=subprocess.CREATE_NO_WINDOW)  # type: ignore[attr-defined]
    try:
        pid = int((service.stdout.readline() if service.stdout else "0").strip() or 0)
        alive = bool(pid) and _windows_alive(pid)
        service.kill()  # TerminateProcess: the stand-in service "crashes"
        service.wait(10)
        ended = bool(pid) and _wait_gone(pid, 5)
        print(f"service crash: child pid {pid} alive before={alive}, ended with the service={ended}")
        ok &= alive and ended
    finally:
        if service.poll() is None:
            service.kill()
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    linux = commands.add_parser("linux")
    linux.add_argument("--work", required=True, help="disposable folder outside the repository")
    linux.add_argument("--model")
    linux.add_argument("--fetch-model", action="store_true")
    provider = commands.add_parser("provider")
    provider.add_argument("--work", required=True, help="disposable folder outside the repository")
    provider.add_argument("--model", required=True, help="a tiny GGUF on the same disk as --work")
    provider.add_argument("--archive", help="the pinned Linux CPU archive, already downloaded")
    commands.add_parser("windows-job")
    commands.add_parser("windows-job-service")
    args = parser.parse_args()
    if args.command == "linux":
        if not sys.platform.startswith("linux"):
            raise SystemExit("The linux check runs on Linux")
        return asyncio.run(_linux(args))
    if args.command == "provider":
        if not sys.platform.startswith("linux"):
            raise SystemExit("The provider check runs on Linux")
        return asyncio.run(_provider(args))
    if sys.platform != "win32":
        raise SystemExit("The Job Object check runs with a Windows Python")
    return _windows_job() if args.command == "windows-job" else _windows_job_service()


if __name__ == "__main__":
    raise SystemExit(main())
