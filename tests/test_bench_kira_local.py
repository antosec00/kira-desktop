"""bench_local --server kira-local: plan, engine guards, llama-server's log and the calibration table.

llama-server is the stand-in of ``tests/fixtures/fake_llama_server.py`` behind a fake
installed engine that first prints log lines in b13120's format; the Ollama model is a
synthetic split GGUF shaped like the owner's Qwen4-35B-A3B. No real model, GPU, Ollama or
download is used.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import struct
import sys
from typing import Any

import pytest

from local_engine_samples import pc, qwen_like
from scripts import bench_local as bench
from test_bench_local import MODEL as OLLAMA_MODEL, SMALL_KIRA, FakeProbes, FakeServer

from kira.local_engine import install
from kira.local_engine.builds import VARIANTS, Variant
from kira.local_engine.gguf import GgufHeader
from kira.local_engine.ollama_models import MODEL_MEDIA, PARAMS_MEDIA, PROJECTOR_MEDIA

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process supervision")

kl = bench.kira_local_module()
FAKE = Path(__file__).parent / "fixtures" / "fake_llama_server.py"
CUDA = Variant("linux-cuda-test", "linux", "cuda", VARIANTS["linux-cpu-x64"].assets)
NAME = "qwen-test"

# Lines of a real b13120 run (CPU build, SmolLM2-135M, --log-verbosity 4), trimmed.
CPU_LOG = """\
0.00.011.864 I cmn  common_param: common_params_print_info: build 13120 (1352b6e50) with GNU 11.4.0 for Linux x86_64
0.00.011.874 I cmn  common_param:   - CPU     : AMD Ryzen 7 5800X 8-Core Processor (28065 MiB, 28065 MiB free)
0.00.077.849 I common_memory_breakdown_print: | memory breakdown [MiB] | total   free    self   model   context   compute    unaccounted |
0.00.077.871 I common_memory_breakdown_print: |   - Host               |                  149 =    30 +      96 +      22                |
0.00.077.872 I common_memory_breakdown_print: |   - CPU_REPACK         |                   55 =    55 +       0 +       0                |
0.00.082.345 I common_params_fit_impl: projected to use 149 MiB of host memory vs. 28065 MiB of total host memory
0.00.082.367 I common_fit_params: successfully fit params to free device memory
0.00.088.705 I print_info: file size   = 85.93 MiB (5.36 BPW)
0.00.123.082 I print_info: n_layer               = 30
0.00.123.082 I print_info: n_layer_all           = 30
0.00.342.138 I load_tensors: offloading 0 repeating layers to GPU
0.00.342.157 I load_tensors: offloaded 0/31 layers to GPU
0.00.342.160 I load_tensors:   CPU_Mapped model buffer size =    29.22 MiB
0.00.342.161 I load_tensors:   CPU_Mapped model buffer size =     0.53 MiB
0.00.342.178 I load_tensors:   CPU_REPACK model buffer size =    55.53 MiB
0.00.402.602 I llama_context: constructing llama_context
0.00.402.623 I llama_context: n_ctx                 = 8192
0.00.402.624 I llama_context: n_ubatch              = 512
0.00.402.625 I llama_context: flash_attn            = enabled
0.00.402.667 I llama_context:        CPU  output buffer size =     0.19 MiB
0.00.491.983 I llama_kv_cache:        CPU KV buffer size =    95.62 MiB
0.00.492.009 I llama_kv_cache: size =   95.62 MiB (  8192 cells,  30 layers,  1/1 seqs), K (q8_0):   47.81 MiB, V (q8_0):   47.81 MiB
0.00.496.423 I sched_reserve:        CPU compute buffer size =    22.64 MiB
0.00.522.334 I spec common_specu: no implementations specified for speculative decoding
0.00.522.338 I slot   load_model: id  0 | task -1 | new slot, n_ctx = 8192
0.00.523.882 I srv  server_run_i: model loaded
0.15.502.924 I srv    operator(): operator(): cleaning up before exit...
0.15.503.648 I common_memory_breakdown_print: |   - Host               |                  149 =    30 +      96 +      22                |
"""

# A qwen4exp load on CUDA, written with the format strings of b13120 (llama-model.cpp,
# llama-kv-cache.cpp, llama-memory-hybrid-idx.cpp, llama-memory-recurrent.cpp,
# llama-context.cpp, llama-model-loader.cpp, common/fit.cpp); the numbers are invented.
CUDA_START = """\
0.00.020.101 I cmn  common_param: common_params_print_info: build 13120 (1352b6e50) with MSVC 19.44 for x64
0.00.020.180 I cmn  common_param:   - CUDA0   : NVIDIA GeForce RTX 3060 (12287 MiB, 11122 MiB free)
0.00.020.181 I cmn  common_param:   - CPU     : AMD Ryzen 7 5800X 8-Core Processor (40877 MiB, 31020 MiB free)
0.01.912.344 I common_memory_breakdown_print: | memory breakdown [MiB]            | total   free     self   model   context   compute    unaccounted |
0.01.912.350 I common_memory_breakdown_print: |   - CUDA0 (NVIDIA GeForce RTX 3060) | 12287 = 11122 + (11214 =  9811 +     763 +     640) +   -10049 |
0.01.912.351 I common_memory_breakdown_print: |   - Host                            |                 22436 = 22280 +       0 +     156                |
0.01.912.360 I common_params_fit_impl: projected to use 11214 MiB of device memory vs. 11122 MiB of free device memory
0.01.912.361 I common_params_fit_impl: cannot meet free memory target of 1024 MiB, need to reduce device memory by 1116 MiB
0.01.912.362 I common_params_fit_impl: context size set by user to 65536 -> no change
0.01.912.380 W cmn  common_fit_a: failed to fit params to free device memory: n_gpu_layers already set by user to 42, abort
0.02.100.001 I print_info: file size   = 32.74 GiB (8.02 BPW)
0.02.300.001 I print_info: n_layer               = 40
0.02.300.002 I print_info: n_layer_all           = 41
0.02.900.001 W model has unused tensor blk.40.nextn.eh_proj.weight (size = 17825792 bytes) -- ignoring
0.02.900.002 W model has unused tensor blk.40.nextn.enorm.weight (size = 8192 bytes) -- ignoring
0.02.900.003 W model has unused tensor blk.40.ffn_up_exps.weight (size = 89128960 bytes) -- ignoring
0.02.900.010 W llama_model_loader: tensor overrides to CPU are used with mmap enabled - consider using --load-mode none for better performance
0.03.500.001 I load_tensors: offloading output layer to GPU
0.03.500.002 I load_tensors: offloading 41 repeating layers to GPU
0.03.500.003 I load_tensors: offloaded 42/42 layers to GPU
0.03.500.004 I load_tensors:        CUDA0 model buffer size =  9811.42 MiB
0.03.500.005 I load_tensors:   CPU_Mapped model buffer size =  1940.00 MiB
0.03.500.006 I load_tensors:   CPU_Mapped model buffer size = 20761.05 MiB
0.45.000.001 I llama_context: constructing llama_context
0.45.000.002 I llama_context: n_ctx                 = 65536
0.45.000.003 I llama_context: n_ubatch              = 1024
0.45.000.004 I llama_context: flash_attn            = enabled
0.45.000.005 I llama_context:  CUDA_Host  output buffer size =     0.95 MiB
0.45.000.010 I llama_kv_cache:      CUDA0 KV buffer size =   340.00 MiB
0.45.000.011 I llama_kv_cache: size =  340.00 MiB ( 65536 cells,  10 layers,  1/1 seqs), K (q8_0):  170.00 MiB, V (q8_0):  170.00 MiB
0.45.000.012 I operator(): creating indexer KV cache, size = 65536 cells
0.45.000.013 I llama_kv_cache:      CUDA0 KV buffer size =    68.00 MiB
0.45.000.014 I llama_kv_cache: size =   68.00 MiB ( 65536 cells,  10 layers,  1/1 seqs), K (q8_0):   68.00 MiB, V (q8_0):    0.00 MiB
0.45.000.015 I init_rotation:      CUDA0 rotation buffer size =     2.50 MiB
0.45.000.020 I llama_memory_recurrent:      CUDA0 RS buffer size =   188.44 MiB
0.45.000.021 I llama_memory_recurrent: size =  188.44 MiB (     1 cells,  41 layers,  1 seqs  4 rs_seq replay), R (f32):    7.44 MiB, S (f32):  181.00 MiB, P (f32):    0.00 MiB
0.45.100.001 I sched_reserve:      CUDA0 compute buffer size =   640.02 MiB
0.45.100.002 I sched_reserve:  CUDA_Host compute buffer size =   156.03 MiB
0.45.200.001 I mtmd_backends: using CPU backend
0.45.200.002 I mtmd_context:        CPU compute buffer size =   248.10 MiB
0.46.000.001 I spec common_specu: no implementations specified for speculative decoding
0.46.000.002 I slot   load_model: id  0 | task -1 | new slot, n_ctx = 65536
0.46.000.003 I srv  server_run_i: model loaded
"""
CUDA_EXIT = """\
3.10.000.001 I srv    operator(): operator(): cleaning up before exit...
3.10.000.002 I common_memory_breakdown_print: |   - CUDA0 (NVIDIA GeForce RTX 3060) | 12287 =   643 + (11236 =  9811 +     596 +     829) +      408 |
3.10.000.003 I common_memory_breakdown_print: |   - Host                            |                 22858 = 22701 +       0 +     157                |
"""


# A synthetic Ollama model and a fake engine ------------------------------------------------

def _string(text: str) -> bytes:
    data = text.encode()
    return struct.pack("<Q", len(data)) + data


def _value(value: Any) -> bytes:
    if isinstance(value, bool):
        return struct.pack("<I?", 7, value)
    if isinstance(value, int):
        return struct.pack("<II", 4, value)
    if isinstance(value, str):
        return struct.pack("<I", 8) + _string(value)
    item = 7 if all(isinstance(v, bool) for v in value) else 4
    return struct.pack("<IIQ", 9, item, len(value)) + b"".join(
        struct.pack("<?" if item == 7 else "<I", v) for v in value)


def write_gguf(path: Path, header: GgufHeader) -> None:
    out = b"GGUF" + struct.pack("<IQQ", 3, len(header.tensors), len(header.metadata))
    for key, value in header.metadata.items():
        out += _string(key) + _value(value)
    for tensor in header.tensors:
        out += (_string(tensor.name) + struct.pack("<I", len(tensor.dims))
                + b"".join(struct.pack("<Q", dim) for dim in tensor.dims) + struct.pack("<IQ", tensor.ggml_type, 0))
    path.write_bytes(out + b"\0" * 32)


def ollama_model(base: Path) -> Path:
    """``qwen-test``: two GGUF pieces like the owner's model, a projector and num_ctx 65536."""
    root = base / "ollama" / "models"
    (root / "blobs").mkdir(parents=True)
    first, second = qwen_like()
    blocks = first.metadata["qwen4exp.block_count"]
    attention = [not flag for flag in first.metadata["qwen4exp.attention.recurrent_layers"]]
    first.metadata.update({"qwen4exp.nextn_predict_layers": 1,
                           "qwen4exp.attention.compress_ratios": [4 if flag else 0 for flag in attention]})
    assert len(attention) == blocks
    layers = []
    for index, (header, media) in enumerate(((first, MODEL_MEDIA), (second, MODEL_MEDIA))):
        digest = f"{index + 1}" * 64
        write_gguf(root / "blobs" / f"sha256-{digest}", header)
        layers.append({"mediaType": media, "digest": f"sha256:{digest}"})
    for digest, media, data in (("7" * 64, PROJECTOR_MEDIA, b"P" * 4096), ("8" * 64, PARAMS_MEDIA,
                                                                          b'{"num_ctx": 65536}')):
        (root / "blobs" / f"sha256-{digest}").write_bytes(data)
        layers.append({"mediaType": media, "digest": f"sha256:{digest}"})
    manifest = root / "manifests-v2" / "ollama.com" / "library" / NAME / "latest"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"layers": layers}))
    return root


def fake_engine(home: Path, log_lines: Path, variant: Variant = CUDA) -> Path:
    """An installed engine whose llama-server prints ``log_lines`` and then serves as the stand-in."""
    paths = kl.profile_paths(home)
    root = install.engine_dir(paths)
    folder = root / variant.folder
    folder.mkdir(parents=True)
    server = folder / "llama-server"
    server.write_text(f'#!/bin/sh\ncat "{log_lines}"\nexec "{sys.executable}" -I "{FAKE}" "$@"\n')
    server.chmod(0o755)
    (root / "current.json").write_text(json.dumps({"build": variant.build, "variant": variant.id,
                                                   "folder": variant.folder, "files": install.digest_tree(folder)}))
    return folder


def _alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state not in ("Z", "X")


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(bench, "capture_kira_request", lambda *_: SMALL_KIRA)
    root = ollama_model(tmp_path)
    log_lines = tmp_path / "llama-log.txt"
    log_lines.write_text(CUDA_START)
    home = tmp_path / "kira-home"
    fake_engine(home, log_lines)
    record = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_LLAMA_RECORD", str(record))
    hardware = pc(12, 40, 34, free_gib=11.5)
    factory = lambda args, log, **kw: kl.KiraLocalSession(  # noqa: E731
        args, log, probe_machine=lambda _path: hardware, variant=CUDA, processes=lambda _inside: 0, **kw)
    return {"root": root, "home": home, "record": record, "factory": factory, "tmp": tmp_path}


def _args(setup: dict[str, Any], *extra: str) -> Any:
    return bench.parse_args(["--server", "kira-local", "--model", NAME, "--kira-home", str(setup["home"]),
                             "--ollama-models", str(setup["root"]), "--ollama-url", "", "--sample-interval",
                             "0.01", "--output", str(setup["tmp"] / "kira-local.json"), *extra])


# llama-server's log -------------------------------------------------------------------------

def test_real_cpu_log_is_read() -> None:
    parsed = kl.parse_llama_log(CPU_LOG)
    assert (parsed["build"], parsed["commit"]) == (13120, "1352b6e50")
    assert parsed["devices"] == [{"name": "CPU", "description": "AMD Ryzen 7 5800X 8-Core Processor",
                                  "total_mib": 28065, "free_mib": 28065}]
    assert (parsed["offloaded_layers"], parsed["offloadable_layers"], parsed["output_on_gpu"]) == (0, 31, False)
    assert parsed["model_buffers"] == {"CPU_Mapped": 29.75, "CPU_REPACK": 55.53}
    assert parsed["kv_caches"] == [{"mib": 95.62, "cells": 8192, "layers": 30, "k_type": "q8_0", "k_mib": 47.81,
                                    "v_type": "q8_0", "v_mib": 47.81, "indexer": False, "context": 1}]
    assert parsed["compute_buffers"] == {"CPU": 22.64} and parsed["output_buffers"] == {"CPU": 0.19}
    assert parsed["context"] == {"n_ctx": 8192, "n_ubatch": 512, "flash_attn": "enabled"}
    assert parsed["fit"]["projected_host_mib"] == 149 and parsed["fit"]["ok"] is True
    assert parsed["memory_breakdown"]["start"][0] == {"name": "Host", "kind": "host", "self": 149, "model": 30,
                                                      "context": 96, "compute": 22}
    assert len(parsed["memory_breakdown"]["exit"]) == 1 and parsed["loaded"] and parsed["speculative"] == "none"
    assert (parsed["n_layer"], parsed["n_layer_all"], parsed["file_size_mib"]) == (30, 30, 85.93)


def test_cuda_log_with_indexer_recurrent_state_and_skipped_mtp_head() -> None:
    parsed = kl.parse_llama_log(CUDA_START + CUDA_EXIT)
    assert parsed["devices"][0]["name"] == "CUDA0" and parsed["devices"][0]["free_mib"] == 11122
    assert (parsed["offloaded_layers"], parsed["offloadable_layers"], parsed["output_on_gpu"]) == (42, 42, True)
    assert parsed["model_buffers"] == {"CUDA0": 9811.42, "CPU_Mapped": 22701.05}
    assert kl._gpu(parsed["model_buffers"]) == 9811.42 and kl._host(parsed["compute_buffers"]) == 156.03
    attention, indexer = parsed["kv_caches"]
    assert not attention["indexer"] and indexer["indexer"] and indexer["mib"] == 68.0
    assert parsed["kv_buffers"] == {"CUDA0": 408.0} and parsed["rs_buffers"] == {"CUDA0": 188.44}
    assert parsed["recurrent"] == [{"mib": 188.44, "cells": 1, "layers": 41}]
    assert parsed["fit"] == {"projected_device_mib": 11214, "free_device_mib": 11122, "projected_host_mib": None,
                             "ok": False, "failed": "n_gpu_layers already set by user to 42, abort",
                             "context_reduced": None}
    start, end = parsed["memory_breakdown"]["start"], parsed["memory_breakdown"]["exit"]
    assert start[0]["name"] == "CUDA0 (NVIDIA GeForce RTX 3060)" and start[0]["unaccounted"] == -10049
    assert end[0] == {"name": "CUDA0 (NVIDIA GeForce RTX 3060)", "kind": "device", "total": 12287, "free": 643,
                      "self": 11236, "model": 9811, "context": 596, "compute": 829, "unaccounted": 408}
    mtp = kl.mtp_tensors(parsed)
    assert [t["name"] for t in mtp] == ["blk.40.nextn.eh_proj.weight", "blk.40.nextn.enorm.weight",
                                        "blk.40.ffn_up_exps.weight"]
    assert kl.is_gpu_buffer("Vulkan0") and not kl.is_gpu_buffer("CUDA_Host") and not kl.is_gpu_buffer("CPU_REPACK")
    assert parsed["rotation_buffers"] == {"CUDA0": 2.5}
    assert parsed["projector"] == {"backend": "CPU", "compute_buffers": {"CPU": 248.1}}
    # Everything the GPU holds according to the log: weights, KV, recurrent state, rotation, compute.
    assert kl.logged_gpu_mib(parsed) == round(9811.42 + 408.0 + 188.44 + 2.5 + 640.02, 2)


# The kira-local mode against the stand-in server ----------------------------------------------

def test_kira_local_run_plans_starts_measures_and_calibrates(setup: dict[str, Any]) -> None:
    args = _args(setup, "--scenarios", "short,kira_tool", "--reps", "1", "--n-cpu-moe", "3",
                 "--ubatch-size", "1024", "--projector", "ram", "--threads", "2", "--mtp")
    lines: list[str] = []
    report = bench.run(args, probes=FakeProbes(), log=lines.append, session_factory=setup["factory"])
    meta = report["meta"]
    assert meta["server"]["kind"] == "kira-local" and meta["complete"]
    assert report["scenarios"]["short"]["summary"]["errors"] == 0  # the key was sent
    assert report["scenarios"]["kira_tool"]["summary"]["errors"] == 0
    argv = " ".join(json.loads(setup["record"].read_text())["argv"])
    for expected in ("--n-cpu-moe 3", "--ubatch-size 1024", "--batch-size 2048", "--no-mmproj-offload",
                     "--threads 2", "--spec-type draft-mtp", "--log-verbosity 4", "--ctx-size 65536",
                     "--cache-type-k q8_0", "--n-gpu-layers 42", f"--alias {NAME}", "--cache-ram ",
                     "--ctx-checkpoints "):
        assert expected in argv
    # The projector's place, the batches and --fit come from ModelLaunch: each option appears once.
    words = json.loads(setup["record"].read_text())["argv"]
    for option in ("--no-mmproj-offload", "--fit", "--ubatch-size", "--batch-size", "--log-verbosity"):
        assert words.count(option) == 1, option
    assert words[words.index("--fit") + 1] == "off"
    assert re.search(r"--model \S+/local-engine/models/qwen-test/qwen-test-00001-of-00002\.gguf", argv)
    assert re.search(r"--mmproj \S+/mmproj-qwen-test\.gguf", argv)
    assert re.search(r"--override-tensor per_layer_token_embd=CPU", argv)
    local = meta["kira_local"]
    assert local["engine"] == {"build": CUDA.build, "variant": CUDA.id, "accelerator": "cuda", "source": "reused",
                               "directory": local["engine"]["directory"]}
    assert local["launched"]["overrides"] == {"n_cpu_moe": 3, "ubatch": 1024, "projector": "ram", "threads": 2,
                                              "mtp": True}
    assert local["launched"]["estimate"]["n_cpu_moe"] == 3 and local["launched"]["estimate"]["ubatch"] == 1024
    command = local["launched"]["command"]
    assert command[command.index("--port") + 1] != "0" and "LLAMA_API_KEY" not in " ".join(command)
    calibration = local["calibration"]
    rows = calibration["rows"]
    assert rows["compute_gpu"]["measured_mib"] == 640.02 and rows["compute_gpu"]["estimated_mib"] > 0
    assert rows["kv_cache"]["measured_mib"] == 596.44 and rows["kv_indexer"]["measured_mib"] == 68.0
    assert rows["kv_attention"]["measured_mib"] == 340.0 and rows["kv_recurrent"]["measured_mib"] == 188.44
    assert rows["weights_gpu"]["measured_mib"] == 9811.42 and rows["vram_total"]["measured_mib"] == 11214
    assert rows["ram_process"]["measured_mib"] > 0  # the stand-in's own peak, read by pid
    # Private RAM (RssAnon on Linux) right after loading and at the end, against the estimate with
    # and without prompt cache and checkpoints; Linux has no per-process commit.
    estimate_ram = local["launched"]["estimate"]["ram"]
    assert rows["ram_private_loaded"]["measured_mib"] > 0
    assert rows["ram_private_loaded"]["estimated_mib"] == round(estimate_ram["private_at_load"] / kl.MIB, 1)
    assert rows["ram_private"]["estimated_mib"] == round(estimate_ram["private"] / kl.MIB, 1)
    assert rows["commit_loaded"]["measured_mib"] is None and rows["commit"]["estimated_mib"] > 0
    # The driver's overhead and the margin: estimated by the plan, measured as nvidia-smi's increase
    # (here the stand-in probes') minus the logged buffers, and as free VRAM minus that increase.
    assert rows["driver_overhead"]["estimated_mib"] == 256.0
    assert rows["vram_logged"]["measured_mib"] == kl.logged_gpu_mib(local["log"])
    delta = local["memory"]["vram_delta_mib"]
    assert rows["driver_overhead"]["measured_mib"] == round(delta - rows["vram_logged"]["measured_mib"], 1)
    assert rows["vram_free_at_peak"]["measured_mib"] == round(11.5 * 1024 - delta, 1)
    assert rows["vram_free_at_peak"]["estimated_mib"] == round(
        11.5 * 1024 - local["launched"]["estimate"]["vram"]["needed"] / kl.MIB, 1)
    assert rows["projector_compute"]["measured_mib"] == 248.1
    assert calibration["projector"] == {"launched": "ram", "log_backend": "CPU"}
    # 40 loaded layers: the MTP head (blk.40) is not counted, as llama.cpp does not load it.
    assert calibration["layers"]["log_offloaded"] == 42 and calibration["layers"]["blocks"] == 40
    assert calibration["layers"]["skipped_mtp_layers"] == 1
    assert calibration["experts"] == {"is_moe": True, "n_cpu_moe": 3, "expert_layers_on_gpu": 37}
    assert calibration["kv"]["type_applied"] and calibration["kv"]["compress_ratios"] == [4]
    assert calibration["kv"]["compression_applied"] and not calibration["kv"]["plan_counts_compression"]
    assert calibration["mtp"]["declared_layers"] == 1 and calibration["mtp"]["loaded"] is False
    assert calibration["mtp"]["skipped_tensors"] == 3 and calibration["mtp"]["requested"]
    # The stand-in's log still carries llama.cpp's projection; Kira's launch records --fit off.
    assert calibration["llama_fit"]["projected_device_mib"] == 11214 and calibration["llama_fit"]["mode"] == "off"
    assert local["launched"]["fit"] == "off" and local["launched"]["ubatch_size"] == 1024
    pid = json.loads(setup["record"].read_text())["pid"]
    assert not _alive(pid)
    log_file = setup["tmp"] / "kira-local.llama-server.log"
    assert "load_tensors: offloaded 42/42 layers to GPU" in log_file.read_text()
    table = (setup["tmp"] / "kira-local.md").read_text(encoding="utf-8")
    assert "## Kira Local: piano stimato e misure" in table and "| Buffer di calcolo GPU |" in table
    assert "Testa MTP: dichiarata 1 strati, caricata no (3 tensori ignorati" in table
    assert "| Sovraccarico del driver |" in table and "| VRAM libera al picco (margine) |" in table
    assert "| RAM privata llama-server dopo il caricamento |" in table and "| Commit di llama-server (picco" in table
    assert "più 1 della testa MTP, non caricati" in table
    assert "- Proiettore delle immagini: in RAM, llama.cpp usa il backend CPU" in table
    assert local["launched"]["projector"] == "ram" and local["launched"]["projector_option"] == "ram"
    # A real b13120 log with --fit off has no projection: the report says why instead of dashes.
    no_fit = dict.fromkeys(("projected_device_mib", "free_device_mib", "projected_host_mib", "ok", "failed",
                            "context_reduced"))
    quiet = {**local, "calibration": {**calibration, "llama_fit": {**no_fit, "mode": "off"}}}
    assert "- Stima di llama.cpp (--fit): non calcolata, Kira avvia llama-server con --fit off" in kl.markdown_section(
        quiet)
    assert any("Piano di Kira Tune" in line for line in lines)
    assert any("già nel profilo di Kira" in line for line in lines)
    assert any("(+1 della testa MTP, non caricati)" in line and "proiettore in RAM" in line for line in lines)
    assert any("cache dei prompt --cache-ram" in line and "--ctx-checkpoints" in line for line in lines)


def test_compare_kira_local_with_ollama(setup: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    tmp = setup["tmp"]
    with FakeServer() as server:
        ollama = bench.parse_args(["--server", "ollama", "--url", server.url, "--model", OLLAMA_MODEL,
                                   "--scenarios", "short", "--reps", "1", "--output", str(tmp / "ollama.json")])
        bench.run(ollama, probes=FakeProbes(), log=lambda _: None)
    bench.run(_args(setup, "--scenarios", "short", "--reps", "1"), probes=FakeProbes(), log=lambda _: None,
              session_factory=setup["factory"])
    assert bench.main(["--compare", str(tmp / "ollama.json"), str(tmp / "kira-local.json")]) == 0
    text = capsys.readouterr().out
    assert "**B**: kira-local" in text and f"Kira Local {CUDA.id}: --n-cpu-moe" in text
    # The stand-in streams too fast for a writing speed: the decision line is checked on set values.
    a, b = (json.loads((tmp / name).read_text(encoding="utf-8")) for name in ("ollama.json", "kira-local.json"))
    a["scenarios"]["short"]["summary"]["gen_tps"], b["scenarios"]["short"]["summary"]["gen_tps"] = 20.0, 28.0
    assert "Scrittura, B/A mediano sugli scenari comuni (short): 1.40× (+40%)" in bench.compare(a, b)


def test_a_blocked_plan_starts_nothing(setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
                                       capsys: pytest.CaptureFixture[str]) -> None:
    tight = pc(12, 40, 3, free_gib=11.5)

    class Tight(kl.KiraLocalSession):
        def __init__(self, args: Any, log: Any, **_: Any) -> None:
            super().__init__(args, log, probe_machine=lambda _p: tight, variant=CUDA, processes=lambda _inside: 0)

    monkeypatch.setattr(kl, "KiraLocalSession", Tight)
    argv = ["--server", "kira-local", "--model", NAME, "--kira-home", str(setup["home"]), "--ollama-models",
            str(setup["root"]), "--ollama-url", "", "--output", str(setup["tmp"] / "x.json")]
    assert bench.main([*argv, "--plan-only"]) == 3
    assert "NON AVVIARE" in capsys.readouterr().out
    assert bench.main(argv) == 3
    assert "non avviare" in capsys.readouterr().err
    assert not setup["record"].exists() and not (setup["tmp"] / "x.json").exists()
    assert not (kl.profile_paths(setup["home"]).data / "local-engine" / "models").exists()


def test_plan_only_reports_the_engine_without_installing(setup: dict[str, Any]) -> None:
    lines: list[str] = []
    result = kl.plan_only(_args(setup, "--plan-only"), lines.append,
                          probe_machine=lambda _p: pc(12, 40, 34, free_gib=11.5), variant=CUDA,
                          processes=lambda _inside: 0)
    assert result["can_start"] and result["engine_installed"]
    # The context comes from the Modelfile's num_ctx, as Ollama would use it.
    assert result["launched"]["context"] == result["plan"]["requested_context"] == 65536
    assert any(line.startswith("Esito: si può avviare") for line in lines)
    assert not setup["record"].exists()
    # The summary says where the projector really goes, not the --projector option ("plan").
    place = "in RAM" if result["plan"]["projector_in_ram"] else "sulla GPU"
    assert any(f"proiettore {place}" in line for line in lines)
    assert any("driver 256 compreso" in line and "meno 1024 di margine" in line for line in lines)
    forced = []
    gpu = kl.plan_only(_args(setup, "--plan-only", "--projector", "gpu"), forced.append,
                       probe_machine=lambda _p: pc(12, 40, 34, free_gib=11.5), variant=CUDA,
                       processes=lambda _inside: 0)
    assert any("proiettore sulla GPU" in line for line in forced) and gpu["overrides"] == {"projector": "gpu"}
    assert gpu["launched"]["vram"]["parts"]["projector"] == 4096


def test_a_loaded_ollama_model_refuses_the_start(setup: dict[str, Any]) -> None:
    with FakeServer() as server:
        server.loaded = True
        args = _args(setup, "--ollama-url", server.url)
        with pytest.raises(kl.LocalRefused, match="ollama stop"):
            setup["factory"](args, lambda _: None).prepare()
    assert not setup["record"].exists()


# The engine in the Kira profile ----------------------------------------------------------------

def test_engine_is_installed_only_when_safe(tmp_path: Path) -> None:
    paths = kl.profile_paths(tmp_path / "home")
    calls: list[str] = []
    variant = VARIANTS["linux-cpu-x64"]

    def installer(paths_: Any, variant_: Variant, progress: Any) -> install.InstalledEngine:
        progress(install.Progress("download", variant_.download_bytes // 2, variant_.download_bytes, "a.tar.gz"))
        progress(install.Progress("done", 1, 1))
        calls.append(variant_.id)
        return install.InstalledEngine(tmp_path / "engine", variant_.build, variant_.id)

    with pytest.raises(kl.LocalRefused, match="profilo di Kira"):
        kl.ensure_engine(paths, variant, lambda _: None, forced=False, installer=installer,
                         processes=lambda _inside: 1)
    install.engine_dir(paths).mkdir(parents=True)
    (install.engine_dir(paths) / ".download-abc").mkdir()
    with pytest.raises(kl.LocalRefused, match="in corso"):
        kl.ensure_engine(paths, variant, lambda _: None, forced=False, installer=installer,
                         processes=lambda _inside: 0)
    (install.engine_dir(paths) / ".download-abc").rmdir()
    assert calls == []
    lines: list[str] = []
    engine, source = kl.ensure_engine(paths, variant, lines.append, forced=False, installer=installer,
                                      processes=lambda _inside: 0)
    assert source == "installed" and calls == [variant.id]
    assert any("scarico a.tar.gz" in line and "(50%" in line for line in lines)
    # A forced variant never replaces the app's current engine.
    other = tmp_path / "other"
    log_lines = tmp_path / "lines.txt"
    log_lines.write_text("")
    fake_engine(other, log_lines, VARIANTS["linux-cpu-x64"])
    with pytest.raises(kl.LocalRefused, match="--kira-home"):
        kl.ensure_engine(kl.profile_paths(other), VARIANTS["linux-vulkan-x64"], lambda _: None, forced=True,
                         installer=installer, processes=lambda _inside: 0)
    reused, source = kl.ensure_engine(kl.profile_paths(other), VARIANTS["linux-cpu-x64"], lambda _: None,
                                      forced=True, installer=installer, processes=lambda _inside: 0)
    assert source == "reused" and calls == [variant.id]


def test_only_servers_from_the_profile_block_the_install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    engine = tmp_path / "kira" / "data" / "local-engine" / "engine"
    monkeypatch.setattr(kl, "server_images", lambda: [
        str(engine / "b13120-linux-cpu-x64" / "llama-server"),
        "/opt/ollama/lib/ollama/llama-server",  # Ollama's own runner
        None])  # unreadable: counted, to be prudent
    assert kl.running_servers(engine) == 2 and kl.running_servers() == 3


def test_process_memory_reads_one_pid() -> None:
    reading = bench.process_memory(os.getpid())
    assert reading is not None and reading["rss_mib"] > 0 and reading["peak_rss_mib"] >= reading["rss_mib"]
    if sys.platform.startswith("linux"):
        assert reading["private_resident_mib"] == reading["private_mib"] > 0 and reading["commit_mib"] is None
    assert bench.process_memory(2 ** 22 + 12345) is None
