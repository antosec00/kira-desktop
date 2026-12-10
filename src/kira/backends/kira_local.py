"""The "Kira Local (preview)" provider: llama-server downloaded, started and stopped by Kira.

:class:`KiraLocal` lives in the service and owns at most one llama-server process:

* **Engine.** On first use it downloads the pinned llama.cpp build for this computer from
  GitHub into the Kira profile (``install``), reporting progress as ``backend.notice``
  events with ``source: "kira_local"``; stopping the turn cancels the download. Before the
  first start of each service session it checks the SHA-256 of every engine file and
  refuses a modified engine (``LOCAL_ENGINE_MODIFIED``), which Settings can reinstall.
* **Models.** The models Ollama keeps on disk, listed even when Ollama is stopped, reused
  through hard links (``ollama_models``). The context is the chat's "Requested context",
  else the Modelfile ``num_ctx``.
* **One server at a time.** A turn reuses the running server when the model and the
  requested context are the same, and restarts it otherwise; a different model is refused
  while another chat's request is still in flight.
* **Kira Tune's plan.** Before each start Kira stops its own llama-server, measures the
  free VRAM and RAM (``machine.probe_machine``) and asks ``launch.launch_for`` for the plan,
  with the configuration Kira Tune remembered. If the plan says «do not start» the turn fails
  with ``LOCAL_PLAN_REFUSED`` and the numbers (``phase: refused`` notice, ``outcome.plan``):
  running out of RAM would make the computer swap and freeze. Warnings travel in the
  ``start`` and ``ready`` notices; the first successful start of a model suggests the trial once.
* **Kira Tune's trial** (``tune``): started from Settings, only while no chat uses Kira Local;
  it measures 3-4 nearby configurations (``trial.measure_launch``), keeps the fastest
  (``tune.run_tune``) and remembers it. It can be cancelled; chats wait for it.
* **Stop.** After ``kira_local_idle_minutes`` without requests (10 by default, like
  Ollama's keep-alive), when Kira Local is turned off, and when the service closes. The
  process is also bound to the service (Job Object, parent-death signal).

:class:`KiraLocalBackend` is the OpenAI-compatible endpoint backend pointed at that server:
tools, compaction ("Context and memory") and the window from ``/props`` work the same.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
import contextlib
import json
import os
from pathlib import Path
import threading
import time
from typing import Any

import httpx

from kira.backends.ollama import cancellable
from kira.backends.openai_endpoint import ENDPOINT_CAPABILITIES, SERVER_WINDOW, OpenAIEndpointBackend
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.paths import Paths
from kira.local_engine import LocalEngineError
from kira.local_engine import install as engine_install
from kira.local_engine.builds import VARIANTS, Variant
from kira.local_engine.hardware import GpuProbe, choose_variant, current_system, probe_gpus
from kira.local_engine.install import InstalledEngine, Progress, WriteSettings
from kira.local_engine.launch import (DEFAULT_CONTEXT, DEFAULT_SOURCE, LocalPlanRefused, PlannedLaunch, launch_for,
                                      planned_context)
from kira.local_engine.machine import HardwareProfile, probe_machine
from kira.local_engine.ollama_models import OllamaModel, link_model, list_models, load_model, models_dir
from kira.local_engine.supervisor import LlamaServer, default_log_path
from kira.local_engine.trial import default_trial_log_path, measure_launch
from kira.local_engine.tune import (DEFAULT_TRIAL_SECONDS, Measurement, TuneCandidate, TuneRecord, TuneStore,
                                    candidates, default_store_path, run_tune)

BACKEND = "kira_local"
LABEL = "Kira Local (preview)"
DEFAULT_IDLE_MINUTES = 10
MAX_IDLE_MINUTES = 1440
IDLE_CHECK_SECONDS = 15.0
PROGRESS_INTERVAL = 1.0
MAX_DISCOVERED = 64
#: A stable identity for tool-probe records: the real port changes at every start.
ENDPOINT_ID = "http://127.0.0.1/v1"
OFF_MESSAGE = "Kira Local (preview) is off: turn it on in Settings → Connections"
TUNE_RUNNING_MESSAGE = ("Kira Tune is measuring this PC with Kira Local; send the message again when it "
                        "finishes, or cancel it in Settings → Connections → Kira Local")
#: Kira Local's own small memory in the profile: the last model started, the trial suggestions shown.
MEMORY_FILE = "kira-local.json"
MAX_HINTED = 64

Notify = Callable[[Json], Awaitable[None]]
LaunchBuilder = Callable[..., PlannedLaunch]
MachineProbe = Callable[[Path | None], HardwareProfile]


async def _quiet(_payload: Json) -> None:
    return None


def _mb(value: int) -> str:
    return f"{value / 1_000_000:.0f}"


class KiraLocal:
    """The service's single llama-server: engine, start, reuse, idle stop and shutdown."""

    def __init__(self, paths: Paths, settings: Callable[[], Json], *, roots: list[Path] | None = None,
                 probe: Callable[[], GpuProbe] = probe_gpus,
                 variant_for: Callable[[GpuProbe], Variant] = choose_variant,
                 system: str | None = None, machine: MachineProbe = probe_machine) -> None:
        self.paths = paths
        self._settings = settings
        self.roots = roots
        self._probe = probe
        self._variant_for = variant_for
        self.system = system or current_system()
        self.launch_builder: LaunchBuilder = launch_for
        self._machine = machine
        self.store = TuneStore(default_store_path(paths))
        self.tune_budget = DEFAULT_TRIAL_SECONDS
        self.install_settings: WriteSettings | None = None
        self.install_client: Callable[[], httpx.Client] | None = None
        self.server_options: dict[str, Any] = {}
        self.idle_check = IDLE_CHECK_SECONDS
        self.probes: dict[str, bool] = {}
        self._lock = asyncio.Lock()
        self._server: LlamaServer | None = None
        self._identity: tuple[Any, ...] | None = None
        self._model: str | None = None
        self._planned: PlannedLaunch | None = None
        self._plan_info: Json | None = None
        self._tune_task: asyncio.Task[None] | None = None
        self._tune: Json | None = None
        self._trial_server: LlamaServer | None = None
        self._verified: set[str] = set()
        self._gpus: GpuProbe | None = None
        self._idle_task: asyncio.Task[None] | None = None
        self._installing: threading.Event | None = None
        self._install_done: asyncio.Event | None = None
        self._closed = False

    # -- settings -----------------------------------------------------------------------
    def enabled(self) -> bool:
        return self._settings().get("kira_local_enabled") is True

    def idle_after(self) -> float:
        minutes = self._settings().get("kira_local_idle_minutes", DEFAULT_IDLE_MINUTES)
        if type(minutes) is not int or not 1 <= minutes <= MAX_IDLE_MINUTES:
            minutes = DEFAULT_IDLE_MINUTES
        return minutes * 60.0

    def prepare(self) -> None:
        """Admission check: Kira Local is a preview that must be turned on first."""
        if not self.enabled():
            raise KiraError("UNAVAILABLE", OFF_MESSAGE)

    @property
    def server(self) -> LlamaServer | None:
        return self._server if self._server is not None and self._server.running else None

    @property
    def model_name(self) -> str | None:
        """The Ollama name of the model the running server has loaded."""
        return self._model if self.server is not None else None

    # -- hardware and engine ---------------------------------------------------------------
    async def gpus(self) -> GpuProbe:
        if self._gpus is None:
            self._gpus = await asyncio.to_thread(self._probe)
        return self._gpus

    async def variant(self) -> Variant:
        return self._variant_for(await self.gpus())

    async def _wait_install(self) -> None:
        """A cancelled download ends in its worker thread; wait for it before the next one."""
        if self._install_done is not None:
            await self._install_done.wait()

    async def _install(self, variant: Variant, notify: Notify) -> InstalledEngine:
        loop = asyncio.get_running_loop()
        stop = threading.Event()
        finished = asyncio.Event()
        queue: asyncio.Queue[Progress | None] = asyncio.Queue()
        last: list[Any] = [0.0, ""]

        def progress(event: Progress) -> None:
            now = time.monotonic()
            if event.phase == last[1] and now - last[0] < PROGRESS_INTERVAL and event.done < event.total:
                return
            last[0], last[1] = now, event.phase
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def work() -> InstalledEngine:
            client = self.install_client() if self.install_client else None
            try:
                return engine_install.install_engine(self.paths, variant, progress=progress, cancel=stop,
                                                     settings=self.install_settings, force=True, client=client)
            finally:
                if client is not None:
                    client.close()
                loop.call_soon_threadsafe(finished.set)
                loop.call_soon_threadsafe(queue.put_nowait, None)

        async def pump() -> None:
            while (event := await queue.get()) is not None:
                if event.phase in ("download", "extract"):
                    await notify(self._progress(event, variant))

        self._installing, self._install_done = stop, finished
        await notify({"message": f"Kira Local: downloading the llama.cpp {variant.build} engine "
                                 f"({variant.accelerator}, {_mb(variant.download_bytes)} MB) from GitHub",
                      "source": BACKEND, "phase": "download", "done": 0, "total": variant.download_bytes,
                      "accelerator": variant.accelerator, "build": variant.build})
        pumping = asyncio.create_task(pump())
        try:
            engine = await asyncio.to_thread(work)
            await pumping
            return engine
        except BaseException:
            stop.set()
            pumping.cancel()
            raise
        finally:
            self._installing = None

    @staticmethod
    def _progress(event: Progress, variant: Variant) -> Json:
        verb = "downloading" if event.phase == "download" else "extracting"
        return {"message": f"Kira Local: {verb} the llama.cpp engine ({_mb(event.done)} of {_mb(event.total)} MB)",
                "source": BACKEND, "phase": event.phase, "done": event.done, "total": event.total,
                "accelerator": variant.accelerator, "build": variant.build}

    async def _engine(self, notify: Notify) -> InstalledEngine:
        await self._wait_install()
        variant = await self.variant()
        engine = await asyncio.to_thread(engine_install.installed_engine, self.paths)
        if engine is None or (engine.build, engine.variant) != (variant.build, variant.id) or not engine.server(
                self.system).is_file():
            await self._stop_server()
            engine = await self._install(variant, notify)
            # Its files were hashed while it was installed.
            self._verified.add(engine.directory.name)
        if engine.directory.name not in self._verified:
            await notify({"message": "Kira Local: checking the engine files", "source": BACKEND,
                          "phase": "verify"})
            await asyncio.to_thread(engine_install.verify_engine, self.paths, engine)
            self._verified.add(engine.directory.name)
        return engine

    # -- models --------------------------------------------------------------------------
    async def load(self, name: str) -> OllamaModel:
        return await asyncio.to_thread(load_model, name, self.roots)

    async def models(self) -> list[OllamaModel]:
        """The Ollama models on disk that llama-server can load; the others are left out."""
        def read() -> list[OllamaModel]:
            found: list[OllamaModel] = []
            for name in list_models(self.roots):
                with contextlib.suppress(LocalEngineError, OSError, ValueError):
                    found.append(load_model(name, self.roots))
                if len(found) >= MAX_DISCOVERED:
                    break
            return found

        return await asyncio.to_thread(read)

    # -- the server ------------------------------------------------------------------------
    @contextlib.asynccontextmanager
    async def use(self, name: str, requested_ctx: int | None = None, *,
                  notify: Notify = _quiet) -> AsyncIterator[LlamaServer]:
        """The running server for ``name``, started if needed and marked busy while in use."""
        if self.tuning:
            raise LocalEngineError("LOCAL_TUNE_RUNNING", TUNE_RUNNING_MESSAGE)
        async with self._lock:
            server = await self._ensure(name, requested_ctx, notify)
            usage = server.use()
            await usage.__aenter__()
        try:
            yield server
        finally:
            await usage.__aexit__(None, None, None)

    async def _ensure(self, name: str, requested_ctx: int | None, notify: Notify) -> LlamaServer:
        if self._closed:
            raise LocalEngineError("LOCAL_ENGINE_NOT_RUNNING", "Kira is closing")
        if not self.enabled():
            raise LocalEngineError("LOCAL_DISABLED", OFF_MESSAGE)
        model = await self.load(name)
        engine = await self._engine(notify)
        linked = await asyncio.to_thread(link_model, model, self.paths)
        accelerator = self._accelerator(engine)
        identity = (str(engine.server(self.system)), engine.build, model.name,
                    tuple(layer.digest for layer in model.layers), requested_ctx, accelerator)
        current = self.server
        if current is not None and self._identity == identity:
            return current
        if current is not None and current.in_use:
            raise LocalEngineError("LOCAL_ENGINE_BUSY",
                                   f"Kira Local is answering another chat with {self._model}; send this "
                                   "message again when it finishes")
        # The free memory is measured with Kira's own llama-server stopped: its VRAM and RAM
        # would otherwise count as used by other programs.
        await self._stop_server()
        planned = await self._plan(model, linked, requested_ctx, accelerator, engine.build)
        plan = planned.plan.to_dict()
        if not planned.can_start:
            refused = LocalPlanRefused(model.name, plan)
            await notify({"message": str(refused), "source": BACKEND, "phase": "refused", "model": model.name,
                          "plan": plan})
            raise refused
        launch = planned.launch
        await notify({"message": f"Kira Local: starting llama-server with {model.name}", "source": BACKEND,
                      "phase": "start", "model": model.name, "context_window": launch.ctx_size,
                      "warnings": plan["warnings"], "plan": plan})
        server = LlamaServer(engine.server(self.system), launch, log_path=default_log_path(self.paths),
                             **self.server_options)
        await server.start()  # on the event loop thread: the process is bound to it
        self._server, self._identity, self._model, self._planned = server, identity, model.name, planned
        self._watch_idle()
        hint = await asyncio.to_thread(self._remember_start, model.name, requested_ctx, planned)
        await notify({"message": f"Kira Local: {model.name} is ready", "source": BACKEND, "phase": "ready",
                      "model": model.name, "context_window": server.n_ctx, "warnings": plan["warnings"],
                      "tuned": planned.record is not None, "tune_hint": hint})
        return server

    @staticmethod
    def _accelerator(engine: InstalledEngine) -> str:
        known = VARIANTS.get(engine.variant)
        return known.accelerator if known else "cpu"

    async def _plan(self, model: OllamaModel, linked: Any, requested_ctx: int | None, accelerator: str,
                    build: str, *, remembered: bool = True) -> PlannedLaunch:
        """Measure the hardware now (Kira's server must be stopped) and plan the launch."""
        hardware = await asyncio.to_thread(self._machine, linked.directory)
        planned = await asyncio.to_thread(self.launch_builder, model, linked, hardware, requested_ctx,
                                          accelerator=accelerator, store=self.store if remembered else None,
                                          engine=build)
        self._plan_info = {"model": model.name, "refused": not planned.can_start, "tuned": planned.record is not None,
                           "plan": planned.plan.to_dict()}
        return planned

    # -- Kira Local's memory -------------------------------------------------------------------
    def _memory_path(self) -> Path:
        return self.paths.data / "local-engine" / MEMORY_FILE

    def _read_memory(self) -> Json:
        try:
            path = self._memory_path()
            if path.stat().st_size > 64 * 1024:
                return {}
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_memory(self, data: Json) -> None:
        path = self._memory_path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        os.replace(temporary, path)

    def _remember_start(self, name: str, requested_ctx: int | None, planned: PlannedLaunch) -> bool:
        """Remember the last model started; True the first time an untuned model starts (the suggestion)."""
        memory = self._read_memory()
        hinted = [item for item in memory.get("hinted", []) if isinstance(item, str)]
        hint = planned.record is None and planned.model_key not in hinted
        if hint:
            hinted = (hinted + [planned.model_key])[-MAX_HINTED:]
        memory.update(last={"model": name, "requested_context": requested_ctx}, hinted=hinted)
        with contextlib.suppress(OSError):
            self._write_memory(memory)
        return hint

    def last_model(self) -> Json | None:
        last = self._read_memory().get("last")
        if not isinstance(last, dict) or not isinstance(last.get("model"), str):
            return None
        requested = last.get("requested_context")
        return {"model": last["model"],
                "requested_context": requested if type(requested) is int and requested > 0 else None}

    def _watch_idle(self) -> None:
        if self._idle_task is None or self._idle_task.done():
            self._idle_task = asyncio.create_task(self._idle_loop(), name="kira-local-idle")

    async def _idle_loop(self) -> None:
        while True:
            await asyncio.sleep(self.idle_check)
            async with self._lock:
                server = self._server
                if server is None:
                    return
                if not server.running or await server.stop_if_idle(self.idle_after()):
                    await self._stop_server()
                    return

    async def _stop_server(self) -> bool:
        server, self._server, self._identity, self._model = self._server, None, None, None
        if server is None:
            return False
        await server.stop()
        return True

    async def stop(self) -> bool:
        """Stop the server now (Settings, Kira Local turned off); a request in flight is refused.

        A running Kira Tune trial is cancelled first.
        """
        if self._server is not None and self._server.running and self._server.in_use:
            raise LocalEngineError("LOCAL_ENGINE_BUSY", "Kira Local is answering a request; stop it first")
        await self.cancel_tune()
        async with self._lock:
            if self._server is not None and self._server.running and self._server.in_use:
                raise LocalEngineError("LOCAL_ENGINE_BUSY", "Kira Local is answering a request; stop it first")
            return await self._stop_server()

    async def reinstall(self) -> Json:
        """Stop the server and remove the engine: the next message downloads it again."""
        if self.tuning:
            raise LocalEngineError("LOCAL_TUNE_RUNNING", "Kira Tune is measuring this PC; cancel it first")
        async with self._lock:
            if self._server is not None and self._server.in_use:
                raise LocalEngineError("LOCAL_ENGINE_BUSY", "Kira Local is answering a request; stop it first")
            await self._wait_install()
            await self._stop_server()
            await asyncio.to_thread(engine_install.remove_engine, self.paths)
            self._verified.clear()
        return await self.status()

    async def status(self) -> Json:
        engine = await asyncio.to_thread(engine_install.installed_engine, self.paths)
        result: Json = {"enabled": self.enabled(), "idle_minutes": int(self.idle_after() // 60),
                        "engine_dir": str(engine_install.engine_dir(self.paths)),
                        "models_dir": str(models_dir(self.paths)),
                        "engine": None if engine is None else {
                            "build": engine.build, "variant": engine.variant,
                            "verified": engine.directory.name in self._verified},
                        "running": None}
        try:
            variant = await self.variant()
        except LocalEngineError as exc:
            result.update(supported=False, error=str(exc))
        else:
            result.update(supported=True, download={"build": variant.build, "variant": variant.id,
                                                     "accelerator": variant.accelerator,
                                                     "bytes": variant.download_bytes})
        server = self.server
        if server is not None:
            result["running"] = {"model": self._model, "context_window": server.n_ctx, "in_use": server.in_use}
        result["plan"] = self._plan_info
        result["tune"] = dict(self._tune) if self._tune else None
        result["last_model"] = await asyncio.to_thread(self.last_model)
        return result

    # -- Kira Tune's trial ------------------------------------------------------------------------
    @property
    def tuning(self) -> bool:
        return self._tune_task is not None and not self._tune_task.done()

    async def start_tune(self, name: str | None = None, requested_ctx: int | None = None) -> Json:
        """Start the trial for ``name`` (default: the last model started) in the background."""
        if self._closed:
            raise LocalEngineError("LOCAL_ENGINE_NOT_RUNNING", "Kira is closing")
        if not self.enabled():
            raise LocalEngineError("LOCAL_DISABLED", OFF_MESSAGE)
        if self.tuning:
            raise LocalEngineError("LOCAL_TUNE_RUNNING", "Kira Tune is already measuring this PC")
        if name is None:
            last = await asyncio.to_thread(self.last_model)
            if last is None:
                raise LocalEngineError("LOCAL_TUNE_NO_MODEL", "Start a Kira Local model in a chat first: "
                                                              "Kira Tune optimizes the last model started")
            name, requested_ctx = last["model"], last["requested_context"]
        if self._server is not None and self._server.running and self._server.in_use:
            raise LocalEngineError("LOCAL_ENGINE_BUSY", "A chat is using Kira Local: start Kira Tune when it "
                                                        "finishes")
        if self._installing is not None:
            raise LocalEngineError("LOCAL_ENGINE_BUSY", "Kira Local is downloading its engine")
        self._tune = {"state": "running", "model": name, "requested_context": requested_ctx, "step": 0,
                      "total": 0, "current": None, "results": [], "before": None, "after": None,
                      "error": None, "error_code": None}
        self._tune_task = asyncio.create_task(self._run_tune(name, requested_ctx), name="kira-tune")
        return await self.status()

    async def cancel_tune(self) -> bool:
        task = self._tune_task
        if task is None or task.done():
            return False
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    def _tune_update(self, **values: Any) -> None:
        if self._tune is not None:
            self._tune.update(values)

    async def _run_tune(self, name: str, requested_ctx: int | None) -> None:
        try:
            async with self._lock:
                await self._tune_locked(name, requested_ctx)
        except asyncio.CancelledError:
            self._tune_update(state="cancelled", current=None)
            raise
        except LocalEngineError as exc:
            self._tune_update(state="failed", current=None, error=str(exc), error_code=exc.code,
                              plan=getattr(exc, "plan", None))
        except Exception as exc:  # noqa: BLE001 - the trial must end in a readable state
            self._tune_update(state="failed", current=None, error=f"Kira Tune failed: {exc}"[:400],
                              error_code="LOCAL_TUNE_FAILED")

    async def _tune_locked(self, name: str, requested_ctx: int | None) -> None:
        if self._server is not None and self._server.running and self._server.in_use:
            raise LocalEngineError("LOCAL_ENGINE_BUSY", "A chat is using Kira Local: start Kira Tune when it finishes")
        if await asyncio.to_thread(engine_install.installed_engine, self.paths) is None:
            raise LocalEngineError("LOCAL_ENGINE_MISSING", "The Kira Local engine is not installed: send a message "
                                                           "to a Kira Local model first")
        model = await self.load(name)
        engine = await self._engine(_quiet)
        linked = await asyncio.to_thread(link_model, model, self.paths)
        # Measured with Kira's own server stopped, like every start.
        await self._stop_server()
        planned = await self._plan(model, linked, requested_ctx, self._accelerator(engine), engine.build,
                                   remembered=False)
        if not planned.can_start:
            raise LocalPlanRefused(model.name, planned.plan.to_dict())
        trial = candidates(planned.plan, planned.layout, planned.hardware)
        self._tune_update(total=len(trial), context=planned.plan.context)
        server_path = engine.server(self.system)

        def track(server: LlamaServer | None) -> None:
            self._trial_server = server

        async def measure(candidate: TuneCandidate) -> Measurement:
            self._tune_update(step=len(self._tune["results"]) + 1 if self._tune else 1, current=candidate.label)
            measured = await measure_launch(server_path, candidate, log_path=default_trial_log_path(self.paths),
                                            server_options=self.server_options, track=track)
            if self._tune is not None:
                self._tune["results"].append({
                    "label": candidate.label, "n_cpu_moe": candidate.n_cpu_moe, "ubatch": candidate.ubatch,
                    "ok": measured.ok, "generation_tps": round(measured.generation_tps, 2),
                    "prompt_tps": round(measured.prompt_tps, 2), "error": measured.error})
            return measured

        result = await run_tune(trial, measure, budget_seconds=self.tune_budget)
        record = TuneRecord.from_result(result, model=planned.model_key, machine=planned.hardware.fingerprint(),
                                        engine=engine.build)
        speeds = {candidate.label: measured for candidate, measured in result.results}
        plan_measured = speeds.get("plan")
        before = ({"generation_tps": round(plan_measured.generation_tps, 2),
                   "prompt_tps": round(plan_measured.prompt_tps, 2)} if plan_measured and plan_measured.ok else None)
        if record is None:
            raise LocalEngineError("LOCAL_TUNE_FAILED", "Kira Tune could not measure any configuration: see "
                                                        "kira-tune.log in the Kira profile")
        await asyncio.to_thread(self.store.put, record)
        self._tune_update(state="done", current=None, before=before, stopped_early=result.stopped_early,
                          after={"label": record.label, "generation_tps": round(record.generation_tps, 2),
                                 "prompt_tps": round(record.prompt_tps, 2), "n_cpu_moe": record.n_cpu_moe,
                                 "ubatch": record.ubatch})
    async def close(self) -> None:
        """Service shutdown: cancel a download, stop the server; nothing is left running."""
        self._closed = True
        if self._installing is not None:
            self._installing.set()
        await self.cancel_tune()
        if self._idle_task is not None:
            self._idle_task.cancel()
            await asyncio.gather(self._idle_task, return_exceptions=True)
        await self._stop_server()
        if self._install_done is not None:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._install_done.wait(), 30)

    def kill(self) -> None:
        """Synchronous last resort for interpreter shutdown paths."""
        if self._server is not None:
            self._server.kill()
        if self._trial_server is not None:
            self._trial_server.kill()


def requested_context(settings: Json) -> int | None:
    value = settings.get("num_ctx")
    return value if type(value) is int and value > 0 else None


class KiraLocalBackend(OpenAIEndpointBackend):
    """Chat Completions to the llama-server that :class:`KiraLocal` runs for this turn."""

    def __init__(self, local: KiraLocal, *, client: httpx.AsyncClient | None = None) -> None:
        self.llama: LlamaServer | None = None
        super().__init__(ENDPOINT_ID, self._llama_key, backend=BACKEND, label=LABEL, client=client)
        self.local = local

    def _llama_key(self) -> str:
        return self.llama.api_key if self.llama is not None else ""

    def _bind(self, server: LlamaServer) -> None:
        self.llama = server
        self.client.base_url = httpx.URL(server.base_url + "/v1")
        self._catalog_loaded_at = 0.0

    def _root(self) -> str:
        return self.llama.base_url if self.llama is not None else super()._root()

    def configured_window(self) -> tuple[int, str]:
        if self.llama is not None and self.llama.n_ctx:
            return self.llama.n_ctx, SERVER_WINDOW
        return DEFAULT_CONTEXT, DEFAULT_SOURCE

    def _remember_probe(self, model: str, passed: bool) -> bool:
        self.local.probes[model] = passed
        return super()._remember_probe(model, passed)

    @staticmethod
    def _notifier(ctx: RunContext) -> Notify:
        async def notify(payload: Json) -> None:
            await ctx.emit("backend.notice", payload)
        return notify

    @contextlib.asynccontextmanager
    async def _serving(self, ctx: RunContext) -> AsyncIterator[LlamaServer]:
        async with self.local.use(ctx.model, requested_context(ctx.settings), notify=self._notifier(ctx)) as server:
            self._bind(server)
            yield server

    async def discover(self, *, force: bool = False) -> Json:
        base: Json = {"capabilities": ENDPOINT_CAPABILITIES, "endpoint": BACKEND,
                      "account": {"connected": True, "enabled": self.local.enabled()}}
        if not self.local.enabled():
            return {**base, "available": False, "models": [], "error_code": "UNAVAILABLE", "error": OFF_MESSAGE}
        try:
            found = await self.local.models()
        except (LocalEngineError, OSError) as exc:
            return {**base, "available": False, "models": [], "error_code": "PROVIDER_UNAVAILABLE",
                    "error": f"{LABEL}: {exc}"[:400]}
        running = self.local.server
        models: list[Json] = []
        for model in found:
            window, source = planned_context(model)
            if running is not None and self.local.model_name == model.name and running.n_ctx:
                window, source = running.n_ctx, SERVER_WINDOW
            passed = self.local.probes.get(model.name)
            probe = "not_run" if passed is None else "passed" if passed else "failed"
            vision = model.projector is not None
            trained = model.main.context_length
            models.append({
                "id": model.name, "name": model.name,
                "capabilities": {**ENDPOINT_CAPABILITIES, "tools": probe == "passed", "images": vision},
                "tools_metadata": probe != "failed", "tools_verified": probe == "passed", "tool_probe": probe,
                "context_window": window, "context_window_source": source,
                **({"trained_context_window": trained} if isinstance(trained, int) and trained > 0 else {}),
                "supported_reasoning_efforts": [],
                "size_bytes": model.total_bytes, "architecture": model.main.architecture,
            })
        return {**base, "available": True, "models": models}

    async def run(self, ctx: RunContext) -> Json:
        try:
            return await cancellable(self._run_local(ctx), ctx.cancel)
        except asyncio.CancelledError:
            if not ctx.cancel.is_set():
                raise
            await ctx.emit("backend.notice", {"message": "Kira Local: stopped by the user", "source": BACKEND,
                                              "phase": "cancelled"})
            return {"state": "cancelled", "outcome": {"scope": "client_stream_closed",
                                                      "remote_generation_termination_confirmed": False}}
        except LocalEngineError as exc:
            outcome: Json = {"error_code": exc.code}
            if isinstance(exc, LocalPlanRefused):
                outcome["plan"] = exc.plan
            return {"state": "failed", "error": f"{LABEL}: {exc}", "outcome": outcome}

    async def _run_local(self, ctx: RunContext) -> Json:
        async with self._serving(ctx):
            return await super().run(ctx)

    async def compact_context(self, ctx: RunContext) -> Json:
        """Manual compaction ("Compact now") needs the model running, like a turn."""
        async with self._serving(ctx):
            return await super().compact_context(ctx)
