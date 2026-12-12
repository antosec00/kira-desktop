"""Kira Local for the measurement bench: from an Ollama model name to a measured llama-server.

``bench_local.py --server kira-local --model <Ollama model>`` uses this module to:

1. choose the llama.cpp archive for this computer (``hardware.choose_variant``) and install it
   with the app's own installer, showing the progress;
2. link the Ollama model with hard links (``ollama_models.link_model``);
3. compute Kira Tune's load plan for the requested context (``plan.plan_launch``), with the
   manual overrides of the command line (``--n-cpu-moe``, ``--ubatch-size``, ``--projector``);
4. start llama-server with the plan through the app's supervisor, on 127.0.0.1 with a new key;
5. let ``bench_local`` run the usual scenarios in OpenAI mode;
6. stop the server and put next to the scenarios the plan's estimates and what llama-server
   wrote in its log (compute buffer, KV cache, layers on the GPU, MTP head, the projector's
   place), with the driver's overhead and the VRAM left free at the peak, so the constants at
   the top of ``plan.py`` can be checked against real numbers.

**Where the engine goes.** In the Kira profile, exactly where the app installs it: the CUDA
archives (about 770 MB) are downloaded once and the app finds them. The profile is shared
with an app that may be running Kira Local, so the bench is careful:

* an engine already installed for this build and variant is only verified and run, never
  written to;
* a download happens only when no llama-server is running on the computer and no app
  installation is in progress; a variant forced with ``--engine-variant`` never replaces
  the app's current engine (use ``--kira-home`` with another folder for that);
* the bench never writes Kira Tune's memory (``tune.json``) and keeps its llama-server log
  next to the report, not in the profile; llama-server listens on a free random port.

The model links are the app's own (same folder, same names, same files): they need the
Kira profile on the same disk as Ollama's models, which a folder under WSL would not be.
"""

from __future__ import annotations

import asyncio
import csv
from dataclasses import dataclass, replace
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from kira.domain.paths import Paths  # noqa: E402
from kira.local_engine import LocalEngineError  # noqa: E402
from kira.local_engine import builds, hardware as gpu_hardware, install, machine  # noqa: E402
from kira.local_engine.ollama_models import LinkedModel, OllamaModel, link_model, load_model  # noqa: E402
from kira.local_engine.plan import (COMMIT_RESERVE, DESKTOP_MARGIN, Estimate, LoadPlan, ModelLayout,  # noqa: E402
                                    layout_from_headers, plan_launch, with_overrides)
from kira.local_engine.supervisor import LlamaServer, ModelLaunch, build_command  # noqa: E402

Json = dict[str, Any]
MIB = 1024 * 1024
LOG_LIMIT = 64 * MIB
# Trace level: llama.cpp's memory breakdown and its own --fit projection are logged there.
LOG_VERBOSITY = ("--log-verbosity", "4")
PROJECTOR_MODES = ("plan", "gpu", "ram", "off")
DEFAULT_STARTUP_TIMEOUT = 1200.0
PROGRESS_EVERY = 15.0
SERVER_NAMES = {"llama-server", "llama-server.exe"}
PROJECTOR_PLACES = {"gpu": "sulla GPU", "ram": "in RAM", "off": "non caricato"}


class LocalRefused(RuntimeError):
    """Kira Local was not started; the message tells the person running the bench why."""


# -- llama-server's log ------------------------------------------------------------------------
_PATTERNS = {
    "build": re.compile(r"common_params_print_info: build (\d+) \(([0-9a-f]+)\)"),
    "device": re.compile(r"common_param:\s+- (\S+)\s*: (.+) \((\d+) MiB, (\d+) MiB free\)\s*$"),
    "n_layer": re.compile(r"print_info: (n_layer|n_layer_all)\s+= (\d+)\s*$"),
    "file_size": re.compile(r"print_info: file size\s+= ([\d.]+) (MiB|GiB)"),
    "offload_output": re.compile(r"load_tensors: offloading output layer to GPU"),
    "offloaded": re.compile(r"load_tensors: offloaded (\d+)/(\d+) layers to GPU"),
    "model_buffer": re.compile(r"load_tensors:\s+(\S+) model buffer size =\s+([\d.]+) MiB"),
    "context_start": re.compile(r"llama_context: constructing llama_context"),
    "context_value": re.compile(r"llama_context: (n_ctx|n_ctx_seq|n_batch|n_ubatch|flash_attn|kv_unified)\s+= (\S+)"),
    "output_buffer": re.compile(r"llama_context:\s+(\S+)\s+output buffer size =\s+([\d.]+) MiB"),
    "kv_buffer": re.compile(r"llama_kv_cache:\s+(\S+) KV buffer size =\s+([\d.]+) MiB"),
    "kv_size": re.compile(r"llama_kv_cache: size =\s+([\d.]+) MiB \(\s*(\d+) cells,\s+(\d+) layers,.*\), "
                          r"K \((\w+)\):\s+([\d.]+) MiB, V \((\w+)\):\s+([\d.]+) MiB"),
    "indexer": re.compile(r"creating indexer KV cache, size = (\d+) cells"),
    "rs_buffer": re.compile(r"llama_memory_recurrent:\s+(\S+) RS buffer size =\s+([\d.]+) MiB"),
    "rotation_buffer": re.compile(r"init_rotation:\s+(\S+) rotation buffer size =\s+([\d.]+) MiB"),
    "projector_backend": re.compile(r"mtmd_backends: using (\S+) backend"),
    "projector_compute": re.compile(r"mtmd_context:\s+(\S+) compute buffer size =\s+([\d.]+) MiB"),
    "rs_size": re.compile(r"llama_memory_recurrent: size =\s+([\d.]+) MiB \(\s*(\d+) cells,\s+(\d+) layers"),
    "compute_buffer": re.compile(r"sched_reserve:\s+(\S+) compute buffer size =\s+([\d.]+) MiB"),
    "unused": re.compile(r"model has unused tensor (\S+) \(size = (\d+) bytes\)"),
    "projected_device": re.compile(r"projected to use (\d+) MiB of device memory vs\. (\d+) MiB of free "
                                   r"device memory"),
    "projected_host": re.compile(r"projected to use (\d+) MiB of host memory vs\. (\d+) MiB of total host memory"),
    "fit_failed": re.compile(r"failed to fit params to free device memory: (.*)$"),
    "fit_ok": re.compile(r"successfully fit params to free device memory"),
    "fit_context": re.compile(r"context size reduced from (\d+) to (\d+)"),
    "breakdown_device": re.compile(r"\|\s+- (.+?)\s+\|\s*(\d+) = \s*(\d+) \+ "
                                   r"\(\s*(\d+) = \s*(\d+) \+\s*(\d+) \+\s*(\d+)\) \+\s*(-?\d+)\s*\|"),
    "breakdown_other": re.compile(r"\|\s+- (.+?)\s+\|\s+(\d+) = \s*(\d+) \+\s*(\d+) \+\s*(\d+)\s+\|"),
    "exit": re.compile(r"cleaning up before exit"),
    "slot_ctx": re.compile(r"new slot, n_ctx = (\d+)"),
    "no_speculative": re.compile(r"no implementations specified for speculative decoding"),
    "error": re.compile(r"^\d+\.\d+\.\d+\.\d+ E (.*)$"),
}
_LAYER = re.compile(r"^blk\.(\d+)\.")


def _add(table: dict[str, float], name: str, value: str) -> None:
    table[name] = round(table.get(name, 0.0) + float(value), 2)


def parse_llama_log(text: str) -> Json:
    """What llama-server (b13120, ``--log-verbosity 4``) reports about its memory and layers."""
    out: Json = {"build": None, "commit": None, "devices": [], "n_layer": None, "n_layer_all": None,
                 "file_size_mib": None, "output_on_gpu": False, "offloaded_layers": None, "offloadable_layers": None,
                 "model_buffers": {}, "output_buffers": {}, "kv_buffers": {}, "kv_caches": [], "rs_buffers": {},
                 "recurrent": [], "rotation_buffers": {}, "compute_buffers": {}, "context": {}, "contexts": 0,
                 "slot_n_ctx": None, "projector": {"backend": None, "compute_buffers": {}},
                 "unused_tensors": [], "speculative": None,
                 "fit": {"projected_device_mib": None, "free_device_mib": None, "projected_host_mib": None,
                         "ok": None, "failed": None, "context_reduced": None},
                 "memory_breakdown": {"start": [], "exit": []}, "errors": [], "loaded": False}
    indexer_next = False
    exiting = False
    patterns = _PATTERNS
    for line in text.splitlines():
        if (m := patterns["build"].search(line)):
            out["build"], out["commit"] = int(m.group(1)), m.group(2)
        elif (m := patterns["device"].search(line)):
            out["devices"].append({"name": m.group(1), "description": m.group(2).strip(),
                                   "total_mib": int(m.group(3)), "free_mib": int(m.group(4))})
        elif (m := patterns["n_layer"].search(line)):
            out[m.group(1)] = int(m.group(2))
        elif (m := patterns["file_size"].search(line)):
            out["file_size_mib"] = round(float(m.group(1)) * (1024 if m.group(2) == "GiB" else 1), 2)
        elif patterns["offload_output"].search(line):
            out["output_on_gpu"] = True
        elif (m := patterns["offloaded"].search(line)):
            out["offloaded_layers"], out["offloadable_layers"] = int(m.group(1)), int(m.group(2))
        elif (m := patterns["model_buffer"].search(line)):
            _add(out["model_buffers"], m.group(1), m.group(2))
        elif patterns["context_start"].search(line):
            out["contexts"] += 1
        elif (m := patterns["context_value"].search(line)):
            if out["contexts"] <= 1 and m.group(1) not in out["context"]:
                value = m.group(2)
                out["context"][m.group(1)] = int(value) if value.isdigit() else value
        elif (m := patterns["output_buffer"].search(line)):
            _add(out["output_buffers"], m.group(1), m.group(2))
        elif (m := patterns["indexer"].search(line)):
            indexer_next = True
        elif (m := patterns["kv_buffer"].search(line)):
            _add(out["kv_buffers"], m.group(1), m.group(2))
        elif (m := patterns["kv_size"].search(line)):
            out["kv_caches"].append({"mib": float(m.group(1)), "cells": int(m.group(2)), "layers": int(m.group(3)),
                                     "k_type": m.group(4), "k_mib": float(m.group(5)), "v_type": m.group(6),
                                     "v_mib": float(m.group(7)), "indexer": indexer_next,
                                     "context": max(out["contexts"], 1)})
            indexer_next = False
        elif (m := patterns["rs_buffer"].search(line)):
            _add(out["rs_buffers"], m.group(1), m.group(2))
        elif (m := patterns["rotation_buffer"].search(line)):
            _add(out["rotation_buffers"], m.group(1), m.group(2))
        elif (m := patterns["projector_backend"].search(line)):
            out["projector"]["backend"] = m.group(1)
        elif (m := patterns["projector_compute"].search(line)):
            _add(out["projector"]["compute_buffers"], m.group(1), m.group(2))
        elif (m := patterns["rs_size"].search(line)):
            out["recurrent"].append({"mib": float(m.group(1)), "cells": int(m.group(2)), "layers": int(m.group(3))})
        elif (m := patterns["compute_buffer"].search(line)):
            _add(out["compute_buffers"], m.group(1), m.group(2))
        elif (m := patterns["unused"].search(line)):
            out["unused_tensors"].append({"name": m.group(1), "bytes": int(m.group(2))})
        elif (m := patterns["projected_device"].search(line)):
            out["fit"]["projected_device_mib"], out["fit"]["free_device_mib"] = int(m.group(1)), int(m.group(2))
        elif (m := patterns["projected_host"].search(line)):
            out["fit"]["projected_host_mib"] = int(m.group(1))
        elif (m := patterns["fit_failed"].search(line)):
            out["fit"]["ok"], out["fit"]["failed"] = False, m.group(1).strip()[:300]
        elif patterns["fit_ok"].search(line):
            out["fit"]["ok"] = True
        elif (m := patterns["fit_context"].search(line)):
            out["fit"]["context_reduced"] = [int(m.group(1)), int(m.group(2))]
        elif (m := patterns["breakdown_device"].search(line)):
            row = dict(zip(("total", "free", "self", "model", "context", "compute", "unaccounted"),
                           (int(value) for value in m.groups()[1:])))
            breakdown = out["memory_breakdown"]["exit" if exiting else "start"]
            breakdown.append({"name": m.group(1), "kind": "device", **row})
        elif (m := patterns["breakdown_other"].search(line)):
            row = dict(zip(("self", "model", "context", "compute"), (int(value) for value in m.groups()[1:])))
            out["memory_breakdown"]["exit" if exiting else "start"].append({"name": m.group(1), "kind": "host",
                                                                             **row})
        elif patterns["exit"].search(line):
            exiting = True
        elif (m := patterns["slot_ctx"].search(line)):
            out["slot_n_ctx"] = out["slot_n_ctx"] or int(m.group(1))
        elif patterns["no_speculative"].search(line):
            out["speculative"] = "none"
        elif (m := patterns["error"].search(line)):
            out["errors"] = [*out["errors"], m.group(1).strip()[:300]][-5:]
        if "server_run_i: model loaded" in line or "main: model loaded" in line:
            out["loaded"] = True
    return out


def is_gpu_buffer(name: str) -> bool:
    """CUDA0, Vulkan0 … hold device memory; CPU, CPU_Mapped, CPU_REPACK, CUDA_Host are RAM."""
    lower = name.lower()
    return not (lower.startswith("cpu") or lower.endswith("_host") or lower == "host")


def _gpu(table: dict[str, float]) -> float:
    return round(sum(value for name, value in table.items() if is_gpu_buffer(name)), 2)


def _host(table: dict[str, float]) -> float:
    return round(sum(value for name, value in table.items() if not is_gpu_buffer(name)), 2)


def mtp_tensors(parsed: Json) -> list[Json]:
    """Unused tensors of the MTP head: ``nextn`` names or layers past the trunk."""
    trunk = parsed.get("n_layer")
    found = []
    for tensor in parsed.get("unused_tensors") or []:
        match = _LAYER.match(tensor["name"])
        if ".nextn." in tensor["name"] or (match and trunk is not None and int(match.group(1)) >= trunk
                                            and (parsed.get("n_layer_all") or 0) > trunk):
            found.append(tensor)
    return found


# -- estimates next to measures ------------------------------------------------------------------
def _mib(value: float | int | None) -> float | None:
    return None if value is None else round(value / MIB, 1)


def estimate_dict(est: Estimate) -> Json:
    return {"context": est.context, "ubatch": est.ubatch, "gpu_layers": est.gpu_layers, "n_cpu_moe": est.n_cpu_moe,
            "cache_ram": est.cache_ram, "checkpoints": est.checkpoints,
            "vram": {"parts": dict(est.vram), "needed": est.vram_needed, "budget": est.vram_budget},
            "ram": {"parts": dict(est.ram), "needed": est.ram_needed, "reserve": est.ram_reserve,
                    "available": est.ram_available, "private": est.ram_private,
                    "private_at_load": est.ram_private_at_load},
            "commit": {"parts": est.commit_parts, "needed": est.commit_needed, "at_load": est.commit_at_load,
                       "available": est.commit_available, "growth": est.commit_growth}}


def _row(estimated: float | None, measured: float | None, source: str) -> Json:
    ratio = round(measured / estimated, 2) if estimated and measured is not None else None
    return {"estimated_mib": estimated, "measured_mib": measured, "ratio": ratio, "source": source}


def logged_gpu_mib(parsed: Json) -> float:
    """Every GPU buffer llama-server logs: weights, KV and recurrent state, rotation, compute, output."""
    tables = ("model_buffers", "kv_buffers", "rs_buffers", "rotation_buffers", "compute_buffers", "output_buffers")
    return round(sum(_gpu(parsed[name]) for name in tables), 2)


def _free_at_start_mib(local: Json) -> float | None:
    """The free VRAM the plan saw (nvidia-smi on Windows): the reference of the desktop margin."""
    gpus = (local.get("hardware") or {}).get("gpus") or []
    free = [gpu.get("free_bytes") for gpu in gpus]
    return round(sum(free) / MIB, 1) if gpus and all(isinstance(value, int) for value in free) else None


def calibrate(local: Json, parsed: Json, memory: Json) -> Json:
    """Plan against log and probes, in MiB: what the constants of ``plan.py`` should be checked with."""
    est = local["launched"]["estimate"]
    vram, ram = est["vram"]["parts"], est["ram"]["parts"]
    facts = local["facts"]
    kv_measured = round(sum(parsed["kv_buffers"].values()) + sum(parsed["rs_buffers"].values()), 2)
    attention_mib = sum(c["mib"] for c in parsed["kv_caches"] if not c["indexer"] and c["context"] == 1)
    indexer_mib = sum(c["mib"] for c in parsed["kv_caches"] if c["indexer"] and c["context"] == 1)
    weights_gpu = sum(vram.get(k, 0) for k in ("dense", "experts", "output"))
    weights_ram = sum(ram.get(k, 0) for k in ("experts", "input_embedding", "lookup_tables", "dense", "output"))
    exit_rows = parsed["memory_breakdown"]["exit"] or parsed["memory_breakdown"]["start"]
    devices = [row for row in exit_rows if row["kind"] == "device"]
    llama_vram = sum(row["self"] for row in devices) if devices else None
    gpu_compute = _gpu(parsed["compute_buffers"])
    host_compute = round(_host(parsed["compute_buffers"]) + _host(parsed["output_buffers"]), 2)
    logged = logged_gpu_mib(parsed) if vram else None
    delta = memory.get("vram_delta_mib")
    overhead = round(delta - logged, 1) if logged and isinstance(delta, (int, float)) else None
    free_start = _free_at_start_mib(local)
    projector_measured = sum(parsed["projector"]["compute_buffers"].values()) or None
    rows = {
        "compute_gpu": _row(_mib(vram.get("compute")), gpu_compute if vram else None,
                            "sched_reserve, GPU compute buffers"),
        "compute_host": _row(_mib(ram.get("buffers")), host_compute, "sched_reserve and output buffers in RAM"),
        "kv_cache": _row(_mib(vram.get("kv_cache", 0) + ram.get("kv_cache", 0)), kv_measured,
                         "KV and RS buffers (attention, indexer keys, recurrent state)"),
        "kv_attention": _row(_mib(facts["kv"]["attention"]), round(attention_mib, 2) if parsed["kv_caches"] else None,
                             "llama_kv_cache size, main context"),
        "kv_indexer": _row(_mib(facts["kv"]["indexer"]) or None, round(indexer_mib, 2) if indexer_mib else None,
                           "indexer KV cache"),
        "kv_recurrent": _row(_mib(facts["kv"]["recurrent"]) or None, sum(parsed["rs_buffers"].values()) or None,
                             "RS buffers"),
        "weights_gpu": _row(_mib(weights_gpu), _gpu(parsed["model_buffers"]) if parsed["model_buffers"] else None,
                            "load_tensors, GPU model buffers"),
        "weights_ram": _row(_mib(weights_ram), _host(parsed["model_buffers"]) if parsed["model_buffers"] else None,
                            "load_tensors, CPU/mapped/pinned model buffers"),
        "vram_logged": _row(_mib(est["vram"]["needed"] - vram.get("driver", 0)) if vram else None, logged,
                            "every GPU buffer in the log (weights, KV, recurrent, rotation, compute)"),
        "driver_overhead": _row(_mib(vram.get("driver")), overhead,
                                "nvidia-smi increase minus the GPU buffers in the log"),
        "vram_total": _row(_mib(est["vram"]["needed"]), llama_vram, "llama.cpp memory breakdown (self)"),
        "vram_nvidia_smi": _row(_mib(est["vram"]["needed"]), delta, "nvidia-smi: peak minus before the start"),
        "vram_free_at_peak": _row(
            round(free_start - est["vram"]["needed"] / MIB, 1) if free_start is not None and vram else None,
            round(free_start - delta, 1) if free_start is not None and isinstance(delta, (int, float)) else None,
            "free VRAM the plan saw minus the nvidia-smi increase (the plan keeps at least 1024)"),
        "projector_compute": _row(_mib(vram.get("projector_compute", 0) + ram.get("projector_compute", 0)) or None,
                                  projector_measured, "mtmd_context compute buffer"),
        "ram_process": _row(_mib(est["ram"]["needed"]), memory.get("process_peak_mib"),
                            "peak working set / VmHWM of llama-server"),
        "ram_private_loaded": _row(_mib(est["ram"].get("private_at_load")),
                                   memory.get("process_private_resident_loaded_mib"),
                                   "private working set / RssAnon right after loading (cache and checkpoints empty)"),
        "ram_private": _row(_mib(est["ram"].get("private")), memory.get("process_private_resident_peak_mib"),
                            "private working set / RssAnon at the peak; the estimate counts the whole prompt "
                            "cache and every checkpoint"),
        "commit_loaded": _row(_mib((est.get("commit") or {}).get("at_load")), memory.get("process_commit_loaded_mib"),
                              "commit (private bytes) right after loading: VRAM included on Windows"),
        "commit": _row(_mib((est.get("commit") or {}).get("needed")), memory.get("process_commit_peak_mib"),
                       "commit at the peak; the estimate counts the whole prompt cache and every checkpoint"),
        "commit_system": _row(_mib((est.get("commit") or {}).get("needed")), memory.get("commit_system_delta_mib"),
                              "system commit: peak minus before the start"),
        "ram_system": _row(_mib(est["ram"]["needed"]), memory.get("ram_system_delta_mib"),
                           "system RAM in use: peak minus before the start"),
    }
    mtp = mtp_tensors(parsed)
    declared_mtp = facts.get("nextn_predict_layers") or 0
    ratios = facts.get("compress_ratios")
    kv_types = sorted({c["k_type"] for c in parsed["kv_caches"]} | {c["v_type"] for c in parsed["kv_caches"]})
    blocks = facts["block_count"]
    launched = local["launched"]
    n_cpu_moe = launched.get("n_cpu_moe")
    experts_on_gpu = None
    if facts["is_moe"]:  # as plan.estimate() places them: past --n-cpu-moe and within the GPU layers
        first_gpu = blocks - est["gpu_layers"]
        experts_on_gpu = sum(1 for index in range(blocks) if index >= (n_cpu_moe or 0) and index >= first_gpu)
    return {
        "rows": rows,
        "layers": {"planned_gpu_layers": est["gpu_layers"], "blocks": blocks,
                   "skipped_mtp_layers": facts.get("skipped_layers", 0), "launched_n_gpu_layers":
                   launched.get("n_gpu_layers"), "log_offloaded": parsed["offloaded_layers"],
                   "log_offloadable": parsed["offloadable_layers"], "log_output_on_gpu": parsed["output_on_gpu"],
                   "log_n_layer": parsed["n_layer"], "log_n_layer_all": parsed["n_layer_all"]},
        "experts": {"is_moe": facts["is_moe"], "n_cpu_moe": n_cpu_moe, "expert_layers_on_gpu": experts_on_gpu},
        "projector": {"launched": launched.get("projector"), "log_backend": parsed["projector"]["backend"]},
        "kv": {"planned_type": "q8_0", "log_types": kv_types,
               "type_applied": kv_types == ["q8_0"] if kv_types else None,
               "compression_declared": bool(ratios), "compress_ratios": ratios,
               "plan_counts_compression": not facts.get("kv_compression_not_counted", False),
               "indexer_cache": any(c["indexer"] for c in parsed["kv_caches"]),
               "compression_applied": (any(c["indexer"] for c in parsed["kv_caches"]) if ratios else None)},
        "mtp": {"declared_layers": declared_mtp, "loaded": (not mtp) if declared_mtp else False,
                "skipped_tensors": len(mtp), "skipped_mib": _mib(sum(t["bytes"] for t in mtp)),
                "requested": launched.get("mtp", False), "speculative": parsed["speculative"],
                "contexts": parsed["contexts"]},
        "context": {"requested": local["plan"]["requested_context"], "planned": est["context"],
                    "log_n_ctx": parsed["context"].get("n_ctx"), "log_n_ubatch": parsed["context"].get("n_ubatch"),
                    "flash_attn": parsed["context"].get("flash_attn")},
        # With --fit off (Kira's launches) llama.cpp skips its own projection: these stay empty.
        "llama_fit": {**parsed["fit"], "mode": launched.get("fit")},
    }


# -- engine, model and plan --------------------------------------------------------------------
def _windows_image(pid: int) -> str | None:
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        return buffer.value if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)) else None
    finally:
        kernel32.CloseHandle(handle)


def server_images() -> list[str | None]:
    """The executable of every llama-server process on this computer (None when unreadable).

    Recent Ollama versions run models through their own ``llama-server.exe``: the path tells
    them apart from Kira Local.
    """
    try:
        import psutil  # type: ignore[import-not-found]
    except ImportError:
        psutil = None
    if psutil is not None:
        images = []
        for process in psutil.process_iter(["name"]):
            if (process.info.get("name") or "").lower() in SERVER_NAMES:
                try:
                    images.append(process.exe())
                except Exception:  # noqa: BLE001 - access denied or gone
                    images.append(None)
        return images
    if sys.platform == "win32":
        try:
            result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=10,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return []
        rows = csv.reader(io.StringIO(result.stdout.decode("utf-8", "replace")))
        return [_windows_image(int(row[1])) for row in rows
                if len(row) > 1 and row[0].lower() in SERVER_NAMES and row[1].isdigit()]
    images = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if (entry / "comm").read_text().strip() not in SERVER_NAMES:
                    continue
            except OSError:
                continue
            try:
                images.append(os.readlink(entry / "exe"))
            except OSError:
                images.append(None)
    return images


def running_servers(inside: Path | None = None) -> int:
    """llama-server processes running; with ``inside``, only those started from that folder
    (an unreadable path counts: when in doubt the bench does not touch the engine)."""
    images = server_images()
    if inside is None:
        return len(images)
    root = os.path.normcase(str(inside.absolute()))
    return sum(1 for image in images if image is None or os.path.normcase(image).startswith(root))


def ollama_loaded(url: str) -> list[str] | None:
    """The models Ollama keeps loaded, or None when Ollama does not answer."""
    if not url:
        return None
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/ps", timeout=5) as response:
            data = json.loads(response.read() or b"{}")
    except (OSError, ValueError):
        return None
    return [str(row.get("name") or row.get("model")) for row in (data.get("models") or []) if isinstance(row, dict)]


def profile_paths(kira_home: str | Path | None) -> Paths:
    if kira_home:
        base = Path(kira_home).expanduser().absolute()
        return Paths(*(base / part for part in ("config", "data", "state", "runtime")))
    return Paths.from_env()


class _Progress:
    """Download and extraction progress on one line every 5% (or 10 s)."""

    def __init__(self, log: Callable[[str], None]) -> None:
        self.log, self.shown, self.started, self.last = log, -1, time.monotonic(), 0.0

    def __call__(self, event: install.Progress) -> None:
        if event.phase == "done":
            self.log(f"  motore pronto in {time.monotonic() - self.started:.0f} s")
            return
        step = int(event.done * 20 / max(event.total, 1))
        now = time.monotonic()
        if step == self.shown and now - self.last < 10:
            return
        self.shown, self.last = step, now
        rate = event.done / MIB / max(now - self.started, 0.001)
        name = f" {event.asset}" if event.asset else ""
        self.log(f"  {'scarico' if event.phase == 'download' else 'estraggo'}{name}: "
                 f"{event.done / MIB:.0f}/{event.total / MIB:.0f} MB ({100 * event.done / max(event.total, 1):.0f}%,"
                 f" {rate:.1f} MB/s)")


def ensure_engine(paths: Paths, variant: builds.Variant, log: Callable[[str], None], *, forced: bool,
                  installer: Callable[..., install.InstalledEngine] = install.install_engine,
                  processes: Callable[[Path | None], int] = running_servers) -> tuple[install.InstalledEngine, str]:
    """The engine for ``variant``: reused from the profile when present, else installed there."""
    current = install.installed_engine(paths)
    if (current and current.build == variant.build and current.variant == variant.id
            and current.server(variant.system).is_file()):
        log(f"Motore {variant.folder} già nel profilo di Kira ({current.directory}): lo verifico e lo uso "
            "senza modificarlo")
        install.verify_engine(paths, current)
        return current, "reused"
    root = install.engine_dir(paths)
    if root.is_dir() and any(entry.name.startswith((".download-", ".staging-")) for entry in root.iterdir()):
        raise LocalRefused(f"Un'installazione del motore è in corso in {root}: aspetta che finisca "
                           "(o chiudi Kira) e riprova")
    if current and forced:
        raise LocalRefused(f"Il profilo di Kira usa già il motore {current.variant}: con --engine-variant "
                           f"{variant.id} il banco non lo sostituisce. Usa --kira-home con un'altra cartella")
    running = processes(root)
    if running:
        raise LocalRefused(f"{running} processi llama-server partiti dal profilo di Kira sono accesi (Kira Local "
                           "nell'app): il banco non installa il motore mentre è in uso. Chiudi Kira o aspetta "
                           "che Kira Local si fermi")
    log(f"Scarico il motore {variant.folder} nel profilo di Kira ({variant.download_bytes / MIB:.0f} MB, una "
        f"volta sola; l'app lo ritroverà): {install.engine_dir(paths)}")
    engine = installer(paths, variant, progress=_Progress(log))
    return engine, "installed"


def _compress_ratios(model: OllamaModel) -> list[int] | str | None:
    value = model.main.arch_value("attention.compress_ratios")
    if isinstance(value, list):
        unique = sorted({item for item in value if isinstance(item, int) and item > 1})
        return unique or None
    if isinstance(value, int) and not isinstance(value, bool):
        return [value] if value > 1 else None
    return None if value is None else "declared (array not read)"


@dataclass
class Prepared:
    paths: Paths
    model: OllamaModel
    variant: builds.Variant
    hardware: machine.HardwareProfile
    layout: ModelLayout
    plan: LoadPlan
    estimate: Estimate
    launch: ModelLaunch
    requested_context: int | None
    overrides: Json
    projector_mode: str


def plan_for(args: Any, model: OllamaModel, variant: builds.Variant, hardware: machine.HardwareProfile,
             paths: Paths) -> Prepared:
    """Kira Tune's plan for ``model``, then the overrides of the command line."""
    layout = layout_from_headers([layer.header for layer in model.layers])
    requested = args.num_ctx or model.num_ctx
    mode = args.projector if model.projector else "off"
    projector = model.projector if mode != "off" else None
    plan = plan_launch(layout, model.layers[0].path, hardware, requested, projector=projector,
                       projector_bytes=None if projector else 0, alias=args.model)
    est, launch = plan.estimate, plan.launch
    overrides: Json = {}
    # "gpu" and "ram" force the projector's place, estimate included; "plan" keeps the plan's.
    in_ram = {"gpu": False, "ram": True}.get(mode)
    if args.n_cpu_moe is not None or args.ubatch_size is not None or in_ram is not None:
        est, launch = with_overrides(plan, layout, hardware, n_cpu_moe=args.n_cpu_moe, ubatch=args.ubatch_size,
                                     projector_in_ram=in_ram)
        overrides.update({k: v for k, v in (("n_cpu_moe", args.n_cpu_moe), ("ubatch", args.ubatch_size))
                          if v is not None})
    # ModelLaunch carries micro-batch, batch, the projector's place and --fit itself: extra holds only
    # what Kira's own launches never set, so no option is repeated on the command line.
    extra = list(launch.extra)
    if in_ram is not None or (mode == "off" and model.projector):
        overrides["projector"] = mode
    if args.threads:
        launch = replace(launch, threads=args.threads)
        overrides["threads"] = args.threads
    if args.mtp:
        extra += ["--spec-type", "draft-mtp"]
        overrides["mtp"] = True
    launch = replace(launch, extra=tuple(extra) + LOG_VERBOSITY)
    return Prepared(paths, model, variant, hardware, layout, plan, est, launch, requested, overrides, mode)


def projector_place(launch: ModelLaunch) -> str:
    """Where llama-server puts the image projector: ``gpu``, ``ram`` (--no-mmproj-offload) or ``off``."""
    if launch.mmproj is None:
        return "off"
    return "gpu" if launch.mmproj_offload else "ram"


def describe_plan(prepared: Prepared) -> list[str]:
    plan, est, launch, layout = prepared.plan, prepared.estimate, prepared.launch, prepared.layout
    gpu = ", ".join(f"{g.name} {g.total_bytes / MIB:.0f} MiB (liberi "
                    f"{'?' if g.free_bytes is None else f'{g.free_bytes / MIB:.0f}'})"
                    for g in prepared.hardware.gpus)
    hw = prepared.hardware
    lines = [f"Piano di Kira Tune per {prepared.model.name} ({prepared.variant.id}):",
             f"  hardware: {gpu or 'nessuna GPU usata'} · RAM {hw.ram_total / MIB:.0f} MiB, disponibili "
             f"{'?' if hw.ram_available is None else f'{hw.ram_available / MIB:.0f}'} MiB · core fisici "
             f"{hw.physical_cores}",
             f"  contesto {est.context} (chiesto {prepared.requested_context or 'di serie'}) · strati sulla GPU "
             f"{est.gpu_layers}/{layout.block_count}"
             + (f" (+{layout.skipped_layers} della testa MTP, non caricati)" if layout.skipped_layers else "")
             + f" · --n-cpu-moe {launch.n_cpu_moe} · ubatch {est.ubatch} · thread {launch.threads} · proiettore "
             f"{PROJECTOR_PLACES[projector_place(launch)]}",
             f"  VRAM stimata {est.vram_needed / MIB:.0f} MiB (driver {est.vram.get('driver', 0) / MIB:.0f} "
             f"compreso) su {est.vram_budget / MIB:.0f} utilizzabili (liberi meno {DESKTOP_MARGIN // MIB} di margine) · "
             f"RAM stimata {est.ram_needed / MIB:.0f} MiB + margine {est.ram_reserve / MIB:.0f} su "
             f"{est.ram_available / MIB:.0f} disponibili",
             f"  RAM privata {est.ram_private / MIB:.0f} MiB ({est.ram_private_at_load / MIB:.0f} dopo il caricamento)"
             f" · cache dei prompt --cache-ram {est.cache_ram // MIB} (conta {est.ram.get('prompt_cache', 0) / MIB:.0f}"
             f" MiB) · punti di ripristino --ctx-checkpoints {est.checkpoints} "
             f"(contano {est.ram.get('checkpoints', 0) / MIB:.0f} MiB)",
             "  commit stimato " + (f"{est.commit_needed / MIB:.0f} MiB ({est.commit_at_load / MIB:.0f} dopo il "
                                    f"caricamento) + riserva {COMMIT_RESERVE // MIB} su {est.commit_available / MIB:.0f}"
                                    f" disponibili (file di paging: {est.commit_growth})"
                                    if est.commit_available is not None else "non controllato (limite sconosciuto)"),
             "  avvisi: " + (", ".join(note.code for note in plan.warnings) or "nessuno")]
    if prepared.overrides:
        lines.append("  modifiche a mano: " + json.dumps(prepared.overrides))
    if not plan.can_start or not est.fits_ram or est.commit_blocked:
        lines.append("  NON AVVIARE: " + ", ".join(json.dumps(note.to_dict()) for note in plan.blockers)
                     + ("" if plan.blockers else "le modifiche a mano non entrano nella RAM o nel commit disponibili"))
        if plan.alternatives:
            lines.append("  alternative: " + ", ".join(json.dumps(note.to_dict()) for note in plan.alternatives))
    elif est.vram_needed > est.vram_budget:
        lines.append("  attenzione: la VRAM stimata supera quella utilizzabile; llama-server può non partire")
    return lines


# -- the session ------------------------------------------------------------------------------
class KiraLocalSession:
    """Prepare, start and stop one llama-server for the bench; collect what calibrates the plan."""

    def __init__(self, args: Any, log: Callable[[str], None], *,
                 probe_machine: Callable[[Path | None], machine.HardwareProfile] = machine.probe_machine,
                 probe_gpus: Callable[[], gpu_hardware.GpuProbe] = gpu_hardware.probe_gpus,
                 variant: builds.Variant | None = None,
                 installer: Callable[..., install.InstalledEngine] = install.install_engine,
                 processes: Callable[[Path | None], int] = running_servers) -> None:
        self.args, self.log = args, log
        self.probe_machine, self.probe_gpus, self.forced_variant = probe_machine, probe_gpus, variant
        self.installer, self.processes = installer, processes
        self.prepared: Prepared | None = None
        self.engine: install.InstalledEngine | None = None
        self.engine_source = ""
        self.linked: LinkedModel | None = None
        self.server: LlamaServer | None = None
        self.command: list[str] = []
        self.start_s: float | None = None
        self.log_path = Path(args.llama_log) if getattr(args, "llama_log", None) else \
            Path(args.output).with_name(Path(args.output).stem + ".llama-server.log")

    # What bench_local needs
    @property
    def base_url(self) -> str:
        assert self.server is not None
        return self.server.base_url

    @property
    def headers(self) -> dict[str, str]:
        assert self.server is not None
        return {"Authorization": f"Bearer {self.server.api_key}"}

    @property
    def pid(self) -> int | None:
        return self.server.pid if self.server is not None and self.server.running else None

    def _variant(self) -> tuple[builds.Variant, bool]:
        if self.forced_variant is not None:
            return self.forced_variant, True
        if self.args.engine_variant:
            return builds.variant(self.args.engine_variant), True
        return gpu_hardware.choose_variant(self.probe_gpus()), False

    def prepare(self, *, plan_only: bool = False) -> Prepared:
        args = self.args
        loaded = ollama_loaded(args.ollama_url)
        if loaded:
            message = (f"Ollama tiene in memoria {', '.join(loaded)}: la VRAM e la RAM non sono libere. "
                       f"Scaricalo con `ollama stop {loaded[0]}` (o chiudi Ollama) e riprova")
            if not plan_only:
                raise LocalRefused(message)
            self.log("Attenzione: " + message)
        paths = profile_paths(args.kira_home)
        roots = [Path(args.ollama_models).expanduser()] if args.ollama_models else None
        model = load_model(args.model, roots)
        variant, forced = self._variant()
        hardware = self.probe_machine(model.layers[0].path.parent).for_accelerator(variant.accelerator)
        prepared = plan_for(args, model, variant, hardware, paths)
        self.prepared = prepared
        for line in describe_plan(prepared):
            self.log(line)
        if plan_only:
            return prepared
        if (not prepared.plan.can_start or not prepared.estimate.fits_ram
                or prepared.estimate.commit_blocked):
            raise LocalRefused("Il piano di Kira Tune dice «non avviare»: la RAM o il commit disponibili non bastano "
                               "(dettagli sopra). Nessun processo è stato avviato")
        running = self.processes(None)
        if running:
            self.log(f"Attenzione: {running} llama-server già accesi (Kira Local nell'app o un modello di Ollama): "
                     "occupano memoria e le misure del sistema li comprendono")
        self.engine, self.engine_source = ensure_engine(paths, variant, self.log, forced=forced,
                                                        installer=self.installer, processes=self.processes)
        self.linked = link_model(model, paths)
        self.log(f"Modello collegato con hard link in {self.linked.directory}")
        launch = replace(prepared.launch, model=self.linked.model,
                         mmproj=self.linked.projector if prepared.launch.mmproj else None)
        prepared.launch = launch
        return prepared

    def start(self) -> None:
        assert self.prepared is not None and self.engine is not None
        server_path = self.engine.server(self.prepared.variant.system)
        self.server = LlamaServer(server_path, self.prepared.launch, log_path=self.log_path, log_limit=LOG_LIMIT,
                                  startup_timeout=self.args.startup_timeout)
        self.log(f"Avvio llama-server (log: {self.log_path})")
        started = time.monotonic()
        server = self.server

        async def run() -> None:
            task = asyncio.ensure_future(server.start())
            while not task.done():
                done, _ = await asyncio.wait({task}, timeout=PROGRESS_EVERY)
                if not done:
                    last = server.last_log_lines(1).strip()
                    last = re.sub(r"^\d+\.\d+\.\d+\.\d+ \w ", "", last)[:110]
                    self.log(f"  caricamento… {time.monotonic() - started:.0f} s · {last}")
            await task

        try:
            asyncio.run(run())
        except LocalEngineError as exc:
            raise LocalRefused(f"llama-server non è partito: {exc}") from exc
        self.start_s = round(time.monotonic() - started, 1)
        self.command = build_command(Path(self.prepared.variant.server_name), self.prepared.launch,
                                     int(server.port or 0))[1:]
        self.log(f"llama-server pronto in {self.start_s} s su {server.base_url} (contesto {server.n_ctx})")
        planned = self.prepared.estimate.context
        if server.n_ctx and server.n_ctx != planned:
            self.log(f"Attenzione: llama-server usa un contesto di {server.n_ctx}, il piano {planned}")
        if self.args.num_ctx and planned != self.args.num_ctx:
            self.log(f"Attenzione: il piano ha ridotto il contesto da {self.args.num_ctx} a {planned}: il confronto "
                     "con Ollama non è alla pari")

    def stop(self) -> None:
        if self.server is not None:
            asyncio.run(self.server.stop())

    def log_text(self) -> str:
        """This run's log. At start the supervisor moves an older log to ``.previous``; that file
        belongs to this run only when the log filled up and rotated (it then lacks the command line)."""
        def read(path: Path) -> str:
            try:
                return path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""

        text = read(self.log_path)
        if text.startswith("Kira Local: "):
            return text
        previous = read(self.log_path.with_name(self.log_path.stem + ".previous" + self.log_path.suffix))
        return previous + "\n" + text

    def report(self, memory: Json | None = None, *, final: bool = False) -> Json:
        """The Kira Local part of the bench report; with ``final`` the log is read and calibrated."""
        prepared = self.prepared
        assert prepared is not None
        model, launch, layout = prepared.model, prepared.launch, prepared.layout
        command = self.command or build_command(Path(prepared.variant.server_name), launch, 0)[1:]
        result: Json = {
            "engine": {"build": prepared.variant.build, "variant": prepared.variant.id,
                       "accelerator": prepared.variant.accelerator, "source": self.engine_source,
                       "directory": str(self.engine.directory) if self.engine else None},
            "profile": str(prepared.paths.data),
            "model": {"name": model.name, "pieces": [layer.size for layer in model.layers],
                      "projector_bytes": model.projector.stat().st_size if model.projector else 0,
                      "num_ctx_modelfile": model.num_ctx, "header": model.main.summary(),
                      "links": str(self.linked.directory) if self.linked else None},
            "hardware": prepared.hardware.summary(),
            "plan": prepared.plan.to_dict(),
            "launched": {"estimate": estimate_dict(prepared.estimate), "overrides": prepared.overrides,
                         "ctx_size": launch.ctx_size, "n_gpu_layers": launch.n_gpu_layers,
                         "n_cpu_moe": launch.n_cpu_moe, "threads": launch.threads,
                         "projector": projector_place(launch), "projector_option": prepared.projector_mode,
                         "ubatch_size": launch.ubatch_size,
                         "batch_size": launch.batch_size, "fit": launch.fit,
                         "mtp": bool(prepared.overrides.get("mtp")), "command": command},
            "facts": {"block_count": layout.block_count, "skipped_layers": layout.skipped_layers,
                      "skipped_bytes": layout.skipped_bytes, "is_moe": layout.is_moe,
                      "kv": layout.kv_parts(prepared.estimate.context),
                      "nextn_predict_layers": model.main.nextn_predict_layers,
                      "compress_ratios": _compress_ratios(model),
                      "kv_compression_not_counted": any(n.code == "kv_compression_not_counted"
                                                        for n in prepared.plan.warnings)},
            "start_s": self.start_s, "log_path": str(self.log_path), "memory": memory or {},
        }
        if final:
            parsed = parse_llama_log(self.log_text())
            result["log"] = parsed
            result["calibration"] = calibrate(result, parsed, memory or {})
        return result


def plan_only(args: Any, log: Callable[[str], None], **options: Any) -> Json:
    """Print and return the plan without installing, linking or starting anything."""
    session = KiraLocalSession(args, log, **options)
    prepared = session.prepare(plan_only=True)
    current = install.installed_engine(prepared.paths)
    installed = bool(current and current.variant == prepared.variant.id and current.build == prepared.variant.build)
    log(f"Motore {prepared.variant.folder}: " + ("già nel profilo di Kira" if installed else
        f"da scaricare ({prepared.variant.download_bytes / MIB:.0f} MB) in {install.engine_dir(prepared.paths)}"))
    can_start = prepared.plan.can_start and prepared.estimate.fits_ram and not prepared.estimate.commit_blocked
    log("Esito: " + ("si può avviare" if can_start else "NON AVVIARE"))
    return {"can_start": can_start, "engine_installed": installed, "plan": prepared.plan.to_dict(),
            "launched": estimate_dict(prepared.estimate), "overrides": prepared.overrides,
            "hardware": prepared.hardware.summary()}


# -- Markdown ------------------------------------------------------------------------------------
ROW_LABELS = {"vram_logged": "VRAM nei buffer del log", "driver_overhead": "Sovraccarico del driver",
              "vram_total": "VRAM totale (llama.cpp)", "vram_nvidia_smi": "VRAM totale (nvidia-smi)",
              "vram_free_at_peak": "VRAM libera al picco (margine)",
              "projector_compute": "Buffer di calcolo del proiettore",
              "weights_gpu": "Pesi sulla GPU", "weights_ram": "Pesi in RAM", "compute_gpu": "Buffer di calcolo GPU",
              "compute_host": "Buffer in RAM", "kv_cache": "Cache KV in tutto", "kv_attention": "· KV attenzione",
              "kv_indexer": "· KV indicizzatore", "kv_recurrent": "· stato ricorrente",
              "ram_process": "RAM llama-server (picco)",
              "ram_private_loaded": "RAM privata llama-server dopo il caricamento",
              "ram_private": "RAM privata llama-server (picco; stima con cache e punti di ripristino)",
              "commit_loaded": "Commit di llama-server dopo il caricamento",
              "commit": "Commit di llama-server (picco; stima con cache e punti di ripristino)",
              "commit_system": "Commit del sistema (aumento al picco)",
              "ram_system": "RAM del sistema (aumento al picco)"}


def _f(value: Any, digits: int = 0) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def markdown_section(local: Json) -> list[str]:
    engine, launched = local["engine"], local["launched"]
    est = launched["estimate"]
    lines = ["", "## Kira Local: piano stimato e misure", "",
             f"- Motore: {engine['build']} {engine['variant']} "
             f"({'riusato dal' if engine['source'] == 'reused' else 'installato nel'} profilo di Kira) · avvio in "
             f"{_f(local.get('start_s'), 1)} s · log `{local['log_path']}`",
             f"- Piano: contesto {est['context']} · strati sulla GPU "
             f"{est['gpu_layers']}/{local['facts']['block_count']}"
             f" · --n-cpu-moe {_f(launched['n_cpu_moe'])} · ubatch {est['ubatch']} · thread {_f(launched['threads'])}"
             f" · proiettore {PROJECTOR_PLACES.get(launched['projector'], launched['projector'])}"
             + (f" · modifiche a mano {json.dumps(launched['overrides'])}" if launched["overrides"] else ""),
             "- Avvisi del piano: " + (", ".join(w["code"] for w in local["plan"]["warnings"]) or "nessuno")]
    calibration = local.get("calibration")
    if not calibration:
        return lines + ["", "Log di llama-server non ancora letto (esecuzione interrotta)."]
    lines += ["", "| Voce | Stimato (MiB) | Misurato (MiB) | Misurato/Stimato | Fonte della misura |",
              "|---|---:|---:|---:|---|"]
    for key, label in ROW_LABELS.items():
        row = calibration["rows"][key]
        if not row["estimated_mib"] and not row["measured_mib"]:
            continue
        lines.append(f"| {label} | {_f(row['estimated_mib'])} | {_f(row['measured_mib'])} | "
                     f"{_f(row['ratio'], 2)} | {row['source']} |")
    layers, experts, kv, mtp, fit, context = (calibration[k] for k in ("layers", "experts", "kv", "mtp",
                                                                        "llama_fit", "context"))
    projector = calibration.get("projector") or {}
    lines += ["",
              f"- Strati: piano {layers['planned_gpu_layers']}/{layers['blocks']}"
              + (f" più {layers['skipped_mtp_layers']} della testa MTP, non caricati"
                 if layers.get("skipped_mtp_layers") else "")
              + " (--n-gpu-layers "
              f"{_f(layers['launched_n_gpu_layers'])}); llama.cpp ne ha messi {_f(layers['log_offloaded'])}/"
              f"{_f(layers['log_offloadable'])} sulla GPU, output "
              f"{'sulla GPU' if layers['log_output_on_gpu'] else 'in RAM'}"
              f" (strati del tronco {_f(layers['log_n_layer'])}, in tutto {_f(layers['log_n_layer_all'])})",
              f"- Proiettore delle immagini: {PROJECTOR_PLACES.get(projector.get('launched'), '–')}"
              + (f", llama.cpp usa il backend {projector['log_backend']}" if projector.get("log_backend") else ""),
              "- Esperti: " + ("modello non MoE" if not experts["is_moe"] else
                                f"--n-cpu-moe {_f(experts['n_cpu_moe'])}, strati di esperti sulla GPU "
                                f"{_f(experts['expert_layers_on_gpu'])}"),
              f"- Cache KV: tipi nel log {', '.join(kv['log_types']) or '–'} (piano {kv['planned_type']}); "
              f"compressione dichiarata: {_f(kv['compress_ratios']) if kv['compression_declared'] else 'no'}"
              + (f", applicata (cache dell'indicizzatore): {'sì' if kv['compression_applied'] else 'no'}, "
                 f"contata dal piano: {'sì' if kv['plan_counts_compression'] else 'no'}"
                 if kv["compression_declared"] else ""),
              f"- Testa MTP: dichiarata {_f(mtp['declared_layers'])} strati, caricata "
              f"{'sì' if mtp['loaded'] else 'no'}"
              + (f" ({mtp['skipped_tensors']} tensori ignorati, {_f(mtp['skipped_mib'])} MiB)"
                 if mtp["skipped_tensors"] else "")
              + f", decodifica speculativa {'chiesta' if mtp['requested'] else 'no'}",
              ("- Stima di llama.cpp (--fit): non calcolata, Kira avvia llama-server con --fit off"
               if fit.get("mode") == "off" and fit["projected_device_mib"] is None and fit["ok"] is None else
               f"- Stima di llama.cpp (--fit): VRAM {_f(fit['projected_device_mib'])} MiB su "
               f"{_f(fit['free_device_mib'])} liberi, RAM {_f(fit['projected_host_mib'])} MiB"
               + (f"; non adattato: {fit['failed']}" if fit["failed"] else "")),
              f"- Contesto: chiesto {_f(context['requested'])}, piano {context['planned']}, llama.cpp "
              f"{_f(context['log_n_ctx'])} (ubatch {_f(context['log_n_ubatch'])}, flash attention "
              f"{_f(context['flash_attn'])})"]
    return lines

