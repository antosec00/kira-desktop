"""Kira Tune: a short trial of configurations close to the plan, and the memory of the fastest.

The plan (``plan.py``) is an estimate. Kira Tune starts llama-server with 3-4 nearby
configurations (a couple of expert layers more or less on the GPU, another micro-batch),
measures each with the function it is given, keeps the fastest and remembers it in the
Kira profile for that model on that computer. A remembered configuration is reused only
while it still passes the RAM check with the memory free *now*.

This module never starts a process itself: Kira Local passes ``trial.measure_launch``,
which starts llama-server for each candidate, and the tests pass stand-ins.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any

from kira.domain.paths import Paths
from kira.local_engine.gguf import GgufHeader
from kira.local_engine.machine import HardwareProfile
from kira.local_engine.plan import Estimate, LoadPlan, ModelLayout, PlanNote, with_overrides
from kira.local_engine.supervisor import ModelLaunch

TUNE_FORMAT = 1
MOE_STEP = 2
# The plan already chooses 512 or 1024: the trial tries the other one first, then 256.
UBATCH_ALTERNATIVES = (1024, 512, 256)
MAX_CANDIDATES = 4
# A candidate may exceed the VRAM budget by this much. None: the trial must not eat into the
# 1 GiB the plan leaves free for the desktop, the browser and Kira's window.
TUNE_SLACK = 0
# Differences within this share are measurement noise: they do not change the choice.
NEAR_SHARE = 0.03
DEFAULT_TRIAL_SECONDS = 150.0
MAX_STORE_BYTES = 256 * 1024
MAX_RECORDS = 64


@dataclass(frozen=True)
class TuneCandidate:
    label: str
    """``plan``, ``more_experts_on_gpu``, ``fewer_experts_on_gpu`` or ``ubatch_<n>``."""
    launch: ModelLaunch
    estimate: Estimate

    @property
    def n_cpu_moe(self) -> int | None:
        return self.launch.n_cpu_moe

    @property
    def ubatch(self) -> int:
        return self.estimate.ubatch


def _fits(est: Estimate) -> bool:
    return est.fits_ram and not est.commit_blocked and est.vram_needed <= est.vram_budget + TUNE_SLACK


def candidates(plan: LoadPlan, layout: ModelLayout, hardware: HardwareProfile, *,
               max_count: int = MAX_CANDIDATES) -> list[TuneCandidate]:
    """The plan first, then nearby configurations that still pass the RAM check."""
    if not plan.can_start:
        return []
    found = [TuneCandidate("plan", plan.launch, plan.estimate)]
    seen = {(plan.launch.n_cpu_moe, plan.estimate.ubatch)}

    def add(label: str, n_cpu_moe: int | None, ubatch: int | None) -> bool:
        est, launch = with_overrides(plan, layout, hardware, n_cpu_moe=n_cpu_moe, ubatch=ubatch)
        key = (launch.n_cpu_moe, est.ubatch)
        if key in seen or not _fits(est):
            return False
        seen.add(key)
        found.append(TuneCandidate(label, launch, est))
        return True

    base = plan.launch.n_cpu_moe
    full = plan.estimate.gpu_layers == layout.block_count and plan.estimate.vram_budget > 0
    if layout.is_moe and base is not None and full:
        if base > 0:
            add("more_experts_on_gpu", max(0, base - MOE_STEP), None)
        if base < layout.block_count:
            add("fewer_experts_on_gpu", min(layout.block_count, base + MOE_STEP), None)
    for ubatch in UBATCH_ALTERNATIVES:
        if len(found) >= max_count:
            break
        if ubatch == plan.estimate.ubatch:
            continue
        # The compute buffer grows with the micro-batch: take the fewest RAM experts that fit.
        moe_options: Sequence[int | None] = [None]
        if layout.is_moe and base is not None and full:
            moe_options = range(layout.block_count + 1)
        for n_cpu_moe in moe_options:
            if add(f"ubatch_{ubatch}", n_cpu_moe, ubatch):
                break
    return found[:max_count]


@dataclass(frozen=True)
class Measurement:
    ok: bool
    generation_tps: float = 0.0
    prompt_tps: float = 0.0
    seconds: float = 0.0
    error: str | None = None
    """A stable code when not ok: ``out_of_memory``, ``start_failed``, ``timeout``, ``measure_failed``."""
    vram_peak: int | None = None
    ram_peak: int | None = None


Measure = Callable[[TuneCandidate], Awaitable[Measurement]]


@dataclass(frozen=True)
class TuneResult:
    best: TuneCandidate | None
    best_measurement: Measurement | None
    results: tuple[tuple[TuneCandidate, Measurement], ...]
    stopped_early: bool = False


def really_faster(new: Measurement, old: Measurement) -> bool:
    """More than 3% faster at writing, or as fast (within 3%) and more than 3% faster at reading."""
    if new.generation_tps > old.generation_tps * (1 + NEAR_SHARE):
        return True
    return (new.generation_tps >= old.generation_tps * (1 - NEAR_SHARE)
            and new.prompt_tps > old.prompt_tps * (1 + NEAR_SHARE))


def choose_best(results: Sequence[tuple[TuneCandidate, Measurement]]
                ) -> tuple[TuneCandidate, Measurement] | None:
    """The first measured candidate (the plan), replaced only by one that is really faster.

    Writing speed comes first; reading speed decides between configurations that write
    equally fast. Differences within 3% are noise, so the plan is kept when nothing is
    really faster and the speeds shown before and after never get worse.
    """
    ok = [(candidate, measured) for candidate, measured in results
          if measured.ok and measured.generation_tps > 0]
    if not ok:
        return None
    best = ok[0]
    for item in ok[1:]:
        if really_faster(item[1], best[1]):
            best = item
    return best


async def run_tune(trial: Sequence[TuneCandidate], measure: Measure, *,
                   budget_seconds: float = DEFAULT_TRIAL_SECONDS,
                   clock: Callable[[], float] = time.monotonic) -> TuneResult:
    """Measure the candidates in order and keep the fastest.

    The plan is always measured; later candidates are skipped when the average time so
    far says the trial would end after ``budget_seconds``. A failing candidate (out of
    memory, crash) is recorded and the trial goes on.
    """
    started = clock()
    results: list[tuple[TuneCandidate, Measurement]] = []
    stopped = False
    for index, candidate in enumerate(trial):
        if index:
            elapsed = clock() - started
            if elapsed + elapsed / index > budget_seconds:
                stopped = True
                break
        began = clock()
        try:
            measured = await measure(candidate)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one broken configuration must not end the trial
            measured = Measurement(ok=False, error="measure_failed")
        if not measured.seconds:
            measured = replace(measured, seconds=clock() - began)
        results.append((candidate, measured))
    best = choose_best(results)
    return TuneResult(best[0] if best else None, best[1] if best else None, tuple(results), stopped)


# -- what Kira remembers --------------------------------------------------------------------
def model_fingerprint(headers: Sequence[GgufHeader], sizes: Sequence[int] = (),
                      digests: Sequence[str] = ()) -> str:
    """Ollama's blob digests when known, otherwise header facts and file sizes."""
    if digests:
        text = "|".join(digests)
    else:
        main = headers[0]
        text = "|".join([str(main.architecture), str(main.name), str(main.file_type),
                         *(str(header.tensor_count) for header in headers), *(str(size) for size in sizes)])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class TuneRecord:
    """The fastest configuration measured for one model, computer, engine build and context."""
    model: str
    machine: str
    engine: str
    context: int
    n_cpu_moe: int | None
    ubatch: int
    gpu_layers: int
    generation_tps: float
    prompt_tps: float
    label: str
    tuned_at: str

    @property
    def key(self) -> str:
        return record_key(self.model, self.machine, self.engine, self.context)

    def to_dict(self) -> dict[str, Any]:
        return {"model": self.model, "machine": self.machine, "engine": self.engine, "context": self.context,
                "n_cpu_moe": self.n_cpu_moe, "ubatch": self.ubatch, "gpu_layers": self.gpu_layers,
                "generation_tps": round(self.generation_tps, 2), "prompt_tps": round(self.prompt_tps, 2),
                "label": self.label, "tuned_at": self.tuned_at}

    @classmethod
    def from_dict(cls, data: Any) -> TuneRecord | None:
        if not isinstance(data, dict):
            return None
        try:
            n_cpu_moe = data.get("n_cpu_moe")
            record = cls(str(data["model"]), str(data["machine"]), str(data["engine"]), int(data["context"]),
                         None if n_cpu_moe is None else int(n_cpu_moe), int(data["ubatch"]),
                         int(data["gpu_layers"]), float(data["generation_tps"]), float(data["prompt_tps"]),
                         str(data.get("label", "")), str(data.get("tuned_at", "")))
        except (KeyError, TypeError, ValueError):
            return None
        if record.context <= 0 or record.ubatch <= 0 or record.gpu_layers < 0 or (
                record.n_cpu_moe is not None and record.n_cpu_moe < 0):
            return None
        return record

    @classmethod
    def from_result(cls, result: TuneResult, *, model: str, machine: str, engine: str,
                    now: datetime | None = None) -> TuneRecord | None:
        if result.best is None or result.best_measurement is None:
            return None
        best, measured = result.best, result.best_measurement
        return cls(model, machine, engine, best.estimate.context, best.launch.n_cpu_moe, best.ubatch,
                   best.estimate.gpu_layers, measured.generation_tps, measured.prompt_tps, best.label,
                   (now or datetime.now(UTC)).isoformat(timespec="seconds"))


def record_key(model: str, machine: str, engine: str, context: int) -> str:
    return f"{model}:{machine}:{engine}:{context}"


def default_store_path(paths: Paths) -> Path:
    return paths.data / "local-engine" / "tune.json"


class TuneStore:
    """``{"format": 1, "records": [...]}`` in the Kira profile; a broken file is ignored."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> list[TuneRecord]:
        try:
            if self.path.stat().st_size > MAX_STORE_BYTES:
                return []
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, dict) or data.get("format") != TUNE_FORMAT:
            return []
        records = data.get("records")
        if not isinstance(records, list):
            return []
        return [record for item in records if (record := TuneRecord.from_dict(item))]

    def get(self, model: str, machine: str, engine: str, context: int) -> TuneRecord | None:
        key = record_key(model, machine, engine, context)
        return next((record for record in self.load() if record.key == key), None)

    def put(self, record: TuneRecord) -> None:
        records = [item for item in self.load() if item.key != record.key] + [record]
        records = sorted(records, key=lambda item: item.tuned_at)[-MAX_RECORDS:]
        self._write({"format": TUNE_FORMAT, "records": [item.to_dict() for item in records]})

    def forget(self, model: str, machine: str | None = None) -> int:
        """Drop the records of a model (on this machine only, if given): «tune again»."""
        records = self.load()
        kept = [item for item in records
                if not (item.model == model and (machine is None or item.machine == machine))]
        if len(kept) != len(records):
            self._write({"format": TUNE_FORMAT, "records": [item.to_dict() for item in kept]})
        return len(records) - len(kept)

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(temporary, self.path)


def apply_record(plan: LoadPlan, layout: ModelLayout, hardware: HardwareProfile,
                 record: TuneRecord | None) -> LoadPlan:
    """The plan with the remembered configuration, if it is for this context and still safe.

    The RAM check is repeated with the memory free now; a configuration that no longer
    passes it, or that would exceed today's VRAM budget beyond the trial's slack, is ignored.
    """
    if record is None or not plan.can_start or record.context != plan.context:
        return plan
    if record.gpu_layers != plan.estimate.gpu_layers:
        return plan
    est, launch = with_overrides(plan, layout, hardware, n_cpu_moe=record.n_cpu_moe, ubatch=record.ubatch)
    if not _fits(est):
        return replace(plan, warnings=plan.warnings + (PlanNote("tuned_config_skipped"),))
    note = PlanNote("tuned_config", {"tuned_at": record.tuned_at, "label": record.label})
    return replace(plan, launch=launch, estimate=est, warnings=plan.warnings + (note,))
