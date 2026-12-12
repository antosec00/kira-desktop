"""Start, watch and stop one llama-server process for the Kira service.

* It listens only on 127.0.0.1, on a free random port, without the web interface, with
  ``--jinja`` (needed for tool calls) and never with ``--slot-save-path``.
* A new key is generated with ``secrets`` at every start and passed through
  ``LLAMA_API_KEY`` (supported by the pinned build), so it never appears on the command
  line; inherited ``LLAMA_*`` variables are removed. The key is never written to the log.
* The process is bound to the service: a kill-on-close Job Object on Windows; a new session
  and ``PR_SET_PDEATHSIG`` on Linux. ``start()`` must run on the service's long-lived event
  loop thread, because Linux delivers the parent-death signal when the *thread* that
  started the child ends.
* ``start()`` waits for ``/health`` (503 while loading, 200 when ready), checks the key and
  reads the real context from ``/props``. If the process dies first the error carries the
  last lines of its log, which is kept in a size-limited file in the Kira profile.
* ``stop()`` is graceful first (SIGTERM to the process group on Linux), then forced.
  On Windows the process has no console to receive a break, so it is terminated: llama-server
  keeps no state that needs saving.
* Idle handling is only an interface here (``use()``, ``touch()``, ``idle_seconds()``,
  ``stop_if_idle()``); the timer belongs to the caller.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator
import contextlib
import ctypes
import ctypes.util
from dataclasses import dataclass, field
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any

import httpx

from kira.domain.paths import Paths
from kira.local_engine import LocalEngineError

HOST = "127.0.0.1"
LOG_LIMIT = 2 * 1024 * 1024
TAIL_LINES = 30
_PR_SET_PDEATHSIG = 1
_BIND_ERRORS = ("couldn't bind", "could not bind", "address already in use", "failed to bind")


@dataclass(frozen=True)
class ModelLaunch:
    """What llama-server loads and how; ``model`` is the first piece of a split model."""
    model: Path
    ctx_size: int | None = None
    n_gpu_layers: int | str | None = None
    """A number of layers, ``auto`` or ``all``; None leaves llama.cpp's default."""
    n_cpu_moe: int | None = None
    threads: int | None = None
    override_tensor: tuple[str, ...] = ()
    """``<tensor regex>=<buffer type>`` rules, for example ``per_layer_token_embd=CPU``."""
    mmproj: Path | None = None
    alias: str | None = None
    cache_type: str = "q8_0"
    flash_attn: str = "on"
    parallel: int = 1
    ubatch_size: int | None = None
    """Physical micro-batch (``--ubatch-size``); None leaves llama.cpp's 512."""
    batch_size: int | None = None
    """Logical batch (``--batch-size``); None leaves llama.cpp's 2048."""
    mmproj_offload: bool = True
    """False keeps the image projector in RAM (``--no-mmproj-offload``): vision still works, more slowly,
    and the VRAM it frees holds more expert layers."""
    fit: str | None = "off"
    """llama.cpp's own ``--fit`` (``on`` by default in b13120): it would re-measure the free memory and
    change unset values before loading. Kira's plan sets them, so it is off; None leaves the default."""
    cache_ram_mib: int | None = None
    """The prompt cache's limit in MiB (``--cache-ram``, 0 turns it off); None leaves llama.cpp's 8192."""
    ctx_checkpoints: int | None = None
    """Context checkpoints per slot (``--ctx-checkpoints``); None leaves llama.cpp's 32."""
    extra: tuple[str, ...] = field(default=())
    """Further vetted options from Kira's own plans; never user free text."""


_FORBIDDEN = ("--slot-save-path", "--host", "--port", "--api-key", "--api-key-file", "--webui", "--ui",
              "--connect", "--connect-code", "--tools", "--mcp-servers-config", "--mcp-servers-json",
              "--ui-mcp-proxy", "--webui-mcp-proxy", "--props", "--model", "-m", "--hf-repo", "-hf",
              "--fit", "-fit", "--cache-ram", "-cram", "--ctx-checkpoints", "--swa-checkpoints")


def build_command(server: Path, launch: ModelLaunch, port: int) -> list[str]:
    command = [str(server), "--model", str(launch.model), "--host", HOST, "--port", str(port),
               "--no-webui", "--jinja", "--offline", "--parallel", str(launch.parallel),
               "--cache-type-k", launch.cache_type, "--cache-type-v", launch.cache_type,
               "--flash-attn", launch.flash_attn]
    if launch.ctx_size is not None:
        command += ["--ctx-size", str(int(launch.ctx_size))]
    if launch.n_gpu_layers is not None:
        layers = launch.n_gpu_layers
        if isinstance(layers, str) and layers not in ("auto", "all"):
            raise ValueError("n_gpu_layers must be a number, 'auto' or 'all'")
        command += ["--n-gpu-layers", str(layers)]
    if launch.n_cpu_moe is not None:
        command += ["--n-cpu-moe", str(int(launch.n_cpu_moe))]
    if launch.threads is not None:
        command += ["--threads", str(int(launch.threads))]
    if launch.override_tensor:
        command += ["--override-tensor", ",".join(launch.override_tensor)]
    if launch.ubatch_size is not None:
        command += ["--ubatch-size", str(int(launch.ubatch_size))]
    if launch.batch_size is not None:
        command += ["--batch-size", str(int(launch.batch_size))]
    if launch.fit is not None:
        if launch.fit not in ("on", "off"):
            raise ValueError("fit must be 'on' or 'off'")
        command += ["--fit", launch.fit]
    if launch.cache_ram_mib is not None:
        if launch.cache_ram_mib < 0:
            raise ValueError("cache_ram_mib must not be negative: -1 would mean no limit")
        command += ["--cache-ram", str(int(launch.cache_ram_mib))]
    if launch.ctx_checkpoints is not None:
        command += ["--ctx-checkpoints", str(int(launch.ctx_checkpoints))]
    if launch.mmproj is not None:
        command += ["--mmproj", str(launch.mmproj)]
        if not launch.mmproj_offload:
            command.append("--no-mmproj-offload")
    if launch.alias:
        command += ["--alias", launch.alias]
    for option in launch.extra:
        if option.split("=", 1)[0] in _FORBIDDEN:
            raise ValueError(f"{option} is managed by the supervisor")
    return command + list(launch.extra)


def server_environment(api_key: str, base: dict[str, str] | None = None) -> dict[str, str]:
    """The child's environment: no inherited ``LLAMA_*`` settings, Kira's key only."""
    env = {key: value for key, value in (os.environ if base is None else base).items()
           if not key.upper().startswith("LLAMA_")}
    env["LLAMA_API_KEY"] = api_key
    return env


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((HOST, 0))
        return int(probe.getsockname()[1])


def default_log_path(paths: Paths) -> Path:
    return paths.state / "local-engine" / "llama-server.log"


class _Log:
    """A size-limited log file (one previous generation) plus the last lines in memory."""

    def __init__(self, path: Path, limit: int, secret: str):
        self.path = path
        self.previous = path.with_name(path.stem + ".previous" + path.suffix)
        self.limit = limit
        self.secret = secret
        self.tail: deque[str] = deque(maxlen=TAIL_LINES)
        self.lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.exists():
            os.replace(path, self.previous)
        self.stream = open(path, "ab")
        self.size = 0

    def write(self, line: str) -> None:
        if self.secret:
            line = line.replace(self.secret, "[redacted]")
        with self.lock:
            self.tail.append(line.rstrip("\r\n"))
            data = (line if line.endswith("\n") else line + "\n").encode("utf-8", errors="replace")
            if self.size + len(data) > self.limit:
                self.stream.close()
                os.replace(self.path, self.previous)
                self.stream = open(self.path, "ab")
                self.size = 0
            self.stream.write(data)
            self.stream.flush()
            self.size += len(data)

    def pump(self, pipe: Any) -> None:
        try:
            for raw in iter(pipe.readline, b""):
                self.write(raw.decode("utf-8", errors="replace"))
        except (OSError, ValueError):
            pass

    def last_lines(self, count: int = 12) -> str:
        with self.lock:
            return "\n".join(list(self.tail)[-count:])

    def close(self) -> None:
        with self.lock:
            self.stream.close()


def _death_signal_hook() -> Any:
    """A pre-exec hook asking Linux to SIGKILL the child when the starting thread ends."""
    if not sys.platform.startswith("linux"):
        return None
    libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
    prctl = libc.prctl
    parent = os.getpid()

    def hook() -> None:  # runs in the child between fork and exec: keep it minimal
        prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
        if os.getppid() != parent:  # the service already ended before the hook ran
            os._exit(1)

    return hook


class LlamaServer:
    """One supervised llama-server process. Not reusable after ``stop()``."""

    def __init__(self, server: Path, launch: ModelLaunch, *, log_path: Path, log_limit: int = LOG_LIMIT,
                 startup_timeout: float = 600.0, stop_timeout: float = 10.0, poll_interval: float = 0.25,
                 port_attempts: int = 3):
        self.server = server
        self.launch = launch
        self.log_path = log_path
        self.log_limit = log_limit
        self.startup_timeout = startup_timeout
        self.stop_timeout = stop_timeout
        self.poll_interval = poll_interval
        self.port_attempts = port_attempts
        self._key = ""
        self.port: int | None = None
        self.props: dict[str, Any] = {}
        self.process: subprocess.Popen[bytes] | None = None
        self._job: Any = None
        self._log: _Log | None = None
        self._pump: threading.Thread | None = None
        self._last_used = time.monotonic()
        self._busy = 0

    def __repr__(self) -> str:  # never shows the key
        return f"LlamaServer(port={self.port}, pid={self.pid}, running={self.running})"

    # -- what the provider needs -------------------------------------------------------
    @property
    def base_url(self) -> str:
        if self.port is None:
            raise LocalEngineError("LOCAL_ENGINE_NOT_RUNNING", "Kira Local is not running")
        return f"http://{HOST}:{self.port}"

    @property
    def api_key(self) -> str:
        """The key for ``Authorization: Bearer``; hand it to the HTTP client only."""
        return self._key

    @property
    def n_ctx(self) -> int | None:
        """The context per request that llama-server really allocated (from ``/props``)."""
        settings = self.props.get("default_generation_settings")
        value = settings.get("n_ctx") if isinstance(settings, dict) else None
        return value if isinstance(value, int) and value > 0 else None

    @property
    def pid(self) -> int | None:
        return self.process.pid if self.process else None

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def last_log_lines(self, count: int = 12) -> str:
        return self._log.last_lines(count) if self._log else ""

    # -- start ---------------------------------------------------------------------------
    async def start(self) -> None:
        if self.process is not None:
            raise LocalEngineError("LOCAL_ENGINE_STATE", "This llama-server was already started")
        if not self.server.is_file():
            raise LocalEngineError("LOCAL_ENGINE_MISSING", "The Kira Local engine is not installed")
        if not self.launch.model.is_file():
            raise LocalEngineError("LOCAL_MODEL_MISSING", f"The model file is missing: {self.launch.model.name}")
        for attempt in range(self.port_attempts):
            self._key = secrets.token_urlsafe(32)
            self.port = free_port()
            self._spawn()
            try:
                await self._wait_ready()
                self.touch()
                return
            except _PortTaken:
                await self._reap()
                self.process = None
                if attempt + 1 == self.port_attempts:
                    raise LocalEngineError("LOCAL_ENGINE_START_FAILED",
                                           "llama-server could not find a free local port") from None
            except BaseException:
                await self.stop()
                raise

    def _spawn(self) -> None:
        command = build_command(self.server, self.launch, int(self.port or 0))
        if self._log:
            self._log.close()
        self._log = _Log(self.log_path, self.log_limit, self._key)
        self._log.write("Kira Local: " + " ".join(command))
        options: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
                                   "stderr": subprocess.STDOUT, "cwd": str(self.server.parent),
                                   "env": server_environment(self._key)}
        if sys.platform == "win32":
            options["creationflags"] = (subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
                                        | subprocess.CREATE_NEW_PROCESS_GROUP)  # type: ignore[attr-defined]
            from kira.local_engine.winjob import KillOnCloseJob
            self._job = KillOnCloseJob()
        else:
            options["start_new_session"] = True
            hook = _death_signal_hook()
            if hook:
                options["preexec_fn"] = hook
        try:
            self.process = subprocess.Popen(command, **options)
        except OSError as exc:
            if self._job:
                self._job.close()
                self._job = None
            raise LocalEngineError("LOCAL_ENGINE_START_FAILED", f"Cannot start llama-server: {exc}") from exc
        if self._job:
            try:
                self._job.assign(int(self.process._handle))  # type: ignore[attr-defined]
            except OSError:
                self.process.kill()
                raise
        self._pump = threading.Thread(target=self._log.pump, args=(self.process.stdout,),
                                      name="llama-server-log", daemon=True)
        self._pump.start()

    async def _wait_ready(self) -> None:
        deadline = time.monotonic() + self.startup_timeout
        headers = {"Authorization": f"Bearer {self._key}"}
        async with httpx.AsyncClient(base_url=self.base_url, timeout=5.0, trust_env=False) as client:
            while True:
                if self.process is None or self.process.poll() is not None:
                    await self._raise_exit()
                try:
                    health = await client.get("/health")
                    if health.status_code == 200:
                        break
                    if health.status_code != 503:
                        raise LocalEngineError("LOCAL_ENGINE_START_FAILED",
                                               f"llama-server answered /health with HTTP {health.status_code}")
                except httpx.TransportError:
                    pass
                if time.monotonic() > deadline:
                    raise LocalEngineError("LOCAL_ENGINE_START_TIMEOUT",
                                           f"llama-server was not ready within {self.startup_timeout:.0f} seconds."
                                           + self._tail_suffix())
                await asyncio.sleep(self.poll_interval)
            open_models = await client.get("/v1/models")
            if open_models.status_code != 401:
                raise LocalEngineError("LOCAL_ENGINE_START_FAILED",
                                       "llama-server accepted requests without Kira's key; it was stopped")
            props = await client.get("/props", headers=headers)
            if props.status_code != 200:
                raise LocalEngineError("LOCAL_ENGINE_START_FAILED",
                                       f"llama-server refused Kira's key (HTTP {props.status_code})")
            data = props.json()
            self.props = data if isinstance(data, dict) else {}

    async def _raise_exit(self) -> None:
        await self._drain()
        code = self.process.returncode if self.process else None
        tail = self.last_log_lines(40).lower()
        if any(marker in tail for marker in _BIND_ERRORS):
            raise _PortTaken()
        raise LocalEngineError("LOCAL_ENGINE_START_FAILED",
                               f"llama-server stopped while starting (exit code {code})." + self._tail_suffix())

    def _tail_suffix(self) -> str:
        tail = self.last_log_lines()
        return f" Last lines of its log:\n{tail}" if tail else ""

    async def _drain(self) -> None:
        if self._pump is not None:
            await asyncio.to_thread(self._pump.join, 2.0)

    # -- use and idle ----------------------------------------------------------------------
    def touch(self) -> None:
        self._last_used = time.monotonic()

    @contextlib.asynccontextmanager
    async def use(self) -> AsyncIterator[LlamaServer]:
        """Mark a request in flight: an idle stop never interrupts it."""
        self._busy += 1
        self.touch()
        try:
            yield self
        finally:
            self._busy -= 1
            self.touch()

    @property
    def in_use(self) -> bool:
        """Whether a request is in flight (inside ``use()``)."""
        return self._busy > 0

    def idle_seconds(self, now: float | None = None) -> float:
        if self._busy:
            return 0.0
        return max(0.0, (time.monotonic() if now is None else now) - self._last_used)

    async def stop_if_idle(self, idle_after: float, now: float | None = None) -> bool:
        """Stop when unused for ``idle_after`` seconds; returns whether it stopped."""
        if not self.running or self.idle_seconds(now) < idle_after:
            return False
        await self.stop()
        return True

    # -- stop ------------------------------------------------------------------------------
    async def stop(self, timeout: float | None = None) -> None:
        process = self.process
        if process is not None and process.poll() is None:
            limit = self.stop_timeout if timeout is None else timeout
            self._signal(process, graceful=True)
            if not await self._wait_exit(process, limit):
                self._signal(process, graceful=False)
                await self._wait_exit(process, 5.0)
        await self._reap()

    def kill(self) -> None:
        """Synchronous last resort, for interpreter shutdown paths."""
        if self.process is not None and self.process.poll() is None:
            self._signal(self.process, graceful=False)
        if self._job:
            self._job.close()
            self._job = None

    def _signal(self, process: subprocess.Popen[bytes], graceful: bool) -> None:
        try:
            if sys.platform == "win32":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGTERM if graceful else signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    @staticmethod
    async def _wait_exit(process: subprocess.Popen[bytes], timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while process.poll() is None:
            if time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    async def _reap(self) -> None:
        if self._job:
            self._job.close()
            self._job = None
        await self._drain()
        if self.process is not None and self.process.stdout:
            self.process.stdout.close()
        if self._log:
            self._log.close()
        self.port = None if not self.running else self.port


class _PortTaken(Exception):
    pass
