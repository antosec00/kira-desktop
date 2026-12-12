"""Kira Tune's VRAM estimate against llama-server b13120's own logs, on the model that was measured.

The header is the real one (``fixtures/qwen4-35b-iq2s-header.json``: names, shapes and types, no
weights). The numbers below are what llama-server logged on a 12 GB RTX 3060 with the CUDA 12.4
engine (MiB), and the increase of the used VRAM seen by nvidia-smi.
"""

from pathlib import Path

from local_engine_samples import MODEL, pc, qwen4_header
import pytest

from dataclasses import replace

from kira.local_engine.machine import GIB, MIB, CommitInfo, DiskInfo, GpuMemory, HardwareProfile
from kira.local_engine.plan import (CACHE_RAM_MAX, DESKTOP_MARGIN, DRIVER_OVERHEAD, VRAM_IN_USE_UNKNOWN,
                                    cache_entry_bytes, checkpoint_bytes, compute_buffer, estimate, host_buffers,
                                    layout_from_headers, plan_launch)

# run, context, --n-cpu-moe, ubatch, CUDA0 model buffer, CUDA0 compute, CUDA_Host compute, nvidia-smi increase
RUNS = [
    ("64k", 65536, 17, 512, 7675.55, 325.89, 37.07, 9128),
    ("64k-moe15", 65536, 15, 512, 8227.55, 325.89, 37.07, 9670),
    ("64k-moe13", 65536, 13, 512, 8647.55, 325.89, 37.07, 10090),
    ("64k-moe11", 65536, 11, 512, 9067.55, 325.89, 37.07, 10501),
    # The desktop's VRAM changed during this run: the increase is below the logged buffers.
    ("64k-moe9", 65536, 9, 512, 9531.55, 325.89, 37.07, None),
    ("64k-moe13-ub1024", 65536, 13, 1024, 8647.55, 552.79, 73.19, 10360),
    ("256k", 262144, 30, 512, 4485.55, 1081.77, 87.88, 9234),
    ("256k-moe26-ub1024", 262144, 26, 1024, 5441.55, 1612.54, 172.01, 10764),
]
KV_MIB = {65536: 680.0 + 170.0, 262144: 2720.0 + 680.0}  # attention K+V, indexer keys
RECURRENT_MIB = 63.09
ROTATION_MIB = 2.66 + 2.50
PROJECTOR_BYTES = 902_822_048
PROJECTOR_COMPUTE_MIB = 248.10  # on the CPU backend: the projector was in RAM in every run
# The 30 "model has unused tensor blk.40.* -- ignoring" lines of the log.
MTP_TENSORS, MTP_BYTES = 30, 486_792_192
# Free VRAM seen by the plan (nvidia-smi) before the 64K and the 256K runs.
FREE_64K, FREE_256K = 11231, 11505


def logged(context: int, model: float, compute: float) -> float:
    return model + KV_MIB[context] + RECURRENT_MIB + ROTATION_MIB + compute


def overheads() -> list[float]:
    return [delta - logged(context, model, compute)
            for _, context, _, _, model, compute, _, delta in RUNS if delta is not None]


def measured_pc(free_mib: int) -> HardwareProfile:
    return HardwareProfile("windows", (GpuMemory("NVIDIA GeForce RTX 3060", "nvidia", 12288 * MIB, free_mib * MIB,
                                                 "nvidia-smi"),),
                           40883 * MIB, 30700 * MIB, 8, 16, DiskInfo("ssd", "sata"))


@pytest.fixture(scope="module")
def qwen4():
    return layout_from_headers(qwen4_header())


def test_the_mtp_head_is_not_counted(qwen4):
    assert qwen4.block_count == 40 and qwen4.skipped_layers == 1
    assert (qwen4.skipped_tensors, qwen4.skipped_bytes) == (MTP_TENSORS, MTP_BYTES)
    assert [index for index, layer in enumerate(qwen4.layers_kv) if layer.kv_values] == list(range(3, 40, 4))
    plan = plan_launch(qwen4, MODEL, measured_pc(FREE_64K), 65536)
    assert plan.estimate.gpu_layers == 40 and plan.launch.n_gpu_layers == 42  # as llama.cpp: 42/42


def test_the_driver_overhead_covers_every_run():
    assert all(150 < value <= DRIVER_OVERHEAD / MIB for value in overheads())


@pytest.mark.parametrize("run", RUNS, ids=[run[0] for run in RUNS])
def test_the_estimate_is_above_the_logs_and_at_most_6_percent_more(qwen4, run):
    _, context, n_cpu_moe, ubatch, model, compute, host, delta = run
    est = estimate(qwen4, measured_pc(FREE_64K), context, n_cpu_moe=n_cpu_moe, ubatch=ubatch,
                   projector_bytes=PROJECTOR_BYTES, projector_in_ram=True)
    vram = {name: value / MIB for name, value in est.vram.items()}
    # Weights and KV cache are read from the header: exact up to the buffers' alignment.
    assert vram["dense"] + vram["experts"] + vram["output"] == pytest.approx(model, abs=0.1)
    assert vram["kv_cache"] == pytest.approx(KV_MIB[context] + RECURRENT_MIB, abs=0.5)
    assert compute < vram["compute"] <= compute * 1.35
    assert vram["driver"] == DRIVER_OVERHEAD / MIB and vram["projector"] == vram["projector_compute"] == 0
    assert host < host_buffers(qwen4, context, ubatch) / MIB
    assert est.ram["projector_compute"] / MIB > PROJECTOR_COMPUTE_MIB
    true = logged(context, model, compute) + (delta - logged(context, model, compute) if delta else max(overheads()))
    assert true <= est.vram_needed / MIB <= true * 1.06


def test_the_compute_buffer_stays_reasonable_away_from_the_measured_points(qwen4):
    # The exact plane through the four measured points: a + b·ubatch + (c + d·ubatch)·context.
    points = {(context, ubatch): compute for _, context, _, ubatch, _, compute, _, _ in RUNS}
    slope = {ub: (points[(262144, ub)] - points[(65536, ub)]) / (262144 - 65536) for ub in (512, 1024)}
    d = (slope[1024] - slope[512]) / 512
    c = slope[512] - d * 512
    at_64k = {ub: points[(65536, ub)] - slope[ub] * 65536 for ub in (512, 1024)}
    b = (at_64k[1024] - at_64k[512]) / 512
    a = at_64k[512] - b * 512

    def plane(context: int, ubatch: int) -> float:
        return a + b * ubatch + (c + d * ubatch) * context

    previous: dict[int, float] = {}
    for context in (32768, 65536, 131072, 262144, 524288, 1_048_576):
        row = [compute_buffer(qwen4, context, ubatch) / MIB for ubatch in (256, 512, 1024)]
        assert row == sorted(row)
        for ubatch, value in zip((256, 512, 1024), row, strict=True):
            assert plane(context, ubatch) <= value <= plane(context, ubatch) * 1.5 + 64
            assert value > previous.get(ubatch, 0)
            previous[ubatch] = value
    assert compute_buffer(qwen4, 1_048_576, 512) < 5 * GIB


def _free_at_peak(qwen4, plan, compute_measured: dict[int, float]) -> float:
    """What the logs say would stay free at the peak with the plan's configuration (MiB)."""
    est = plan.estimate
    weights = (est.vram["dense"] + est.vram["experts"] + est.vram["output"]) / MIB
    used = (weights + KV_MIB[est.context] + RECURRENT_MIB + ROTATION_MIB + compute_measured[est.ubatch]
            + max(overheads()))
    return est.vram_budget / MIB + DESKTOP_MARGIN / MIB - used


def test_on_the_measured_pc_the_plan_leaves_one_to_one_and_a_half_gib_free(qwen4, tmp_path: Path):
    projector = tmp_path / "mmproj.gguf"
    with open(projector, "wb") as stream:
        stream.truncate(PROJECTOR_BYTES)
    choices = {}
    for context, free, measured in ((65536, FREE_64K, {512: 325.89, 1024: 552.79}),
                                    (262144, FREE_256K, {512: 1081.77, 1024: 1612.54})):
        plan = plan_launch(qwen4, MODEL, measured_pc(free), context, projector=projector)
        est = plan.estimate
        assert plan.can_start and est.context == context and est.projector_in_ram
        assert est.vram_needed <= est.vram_budget == (free * MIB - DESKTOP_MARGIN)
        assert 1.0 * GIB / MIB <= _free_at_peak(qwen4, plan, measured) <= 1.6 * GIB / MIB
        choices[context] = (plan.launch.n_cpu_moe, est.ubatch)
    # 64K: 15 expert layers in RAM instead of 17; 256K: 28 instead of 30; both with ubatch 1024.
    assert choices == {65536: (15, 1024), 262144: (28, 1024)}


def test_an_8gb_card_keeps_a_gib_free_for_the_desktop(qwen4):
    free = 7.2
    plan = plan_launch(qwen4, MODEL, pc(8, 32, 24, free_gib=free), 65536)
    est = plan.estimate
    assert plan.can_start and est.context == 65536 and est.vram["driver"] == DRIVER_OVERHEAD
    assert est.vram_budget == int(free * GIB) - DESKTOP_MARGIN
    assert int(free * GIB) - est.vram_needed >= DESKTOP_MARGIN
    # One expert layer more on the GPU would eat into the margin.
    more = estimate(qwen4, pc(8, 32, 24, free_gib=free), 65536, n_cpu_moe=plan.launch.n_cpu_moe - 1,
                    ubatch=est.ubatch)
    assert int(free * GIB) - more.vram_needed < DESKTOP_MARGIN
    # Free VRAM unknown: the desktop is assumed to hold 1 GiB already, the margin comes on top.
    unknown = plan_launch(qwen4, MODEL, pc(8, 32, 24), 65536).estimate
    assert unknown.vram_budget == 8 * GIB - VRAM_IN_USE_UNKNOWN - DESKTOP_MARGIN
    assert unknown.vram_needed <= unknown.vram_budget


# -- RAM and commit (llama-server started by hand at 64K as Kira starts it: --n-cpu-moe 14, ubatch
# 1024, projector in RAM; Windows' WorkingSetPrivate and private bytes, MiB) ---------------------
CHECKPOINT_MIB = 63.094
# Prompt cache entries in the log: tokens, checkpoints, MiB.
CACHE_ENTRIES = [(40, 2, 189.804), (16043, 3, 461.190), (23685, 3, 560.656), (47701, 3, 873.242)]
PRIVATE_LOADED, COMMIT_LOADED = 1377, 12680
# After a short question, a 12K text and a second text: private working set, prompt cache, slot checkpoints.
PRIVATE_IN_USE = [(1888, 0.0, 2), (2225, 189.804, 3), (2688, 189.804 + 461.190, 3)]
# The highest commit sampled during the whole 64K run (prompt cache up to 2005 MiB, 11 checkpoints).
COMMIT_PEAK_64K = 15936
# The owner's PC: commit limit and commit in use before the start.
OWNER_COMMIT = CommitInfo(47539 * MIB, 13852 * MIB, "system")


def test_a_checkpoint_and_a_prompt_cache_entry_match_the_logs(qwen4):
    assert CHECKPOINT_MIB <= checkpoint_bytes(qwen4) / MIB <= CHECKPOINT_MIB + 1
    for tokens, checkpoints, logged_mib in CACHE_ENTRIES:
        # The measured entries are prompts shorter than the context: the formula counts their tokens.
        assert logged_mib <= cache_entry_bytes(qwen4, tokens, checkpoints) / MIB <= logged_mib * 1.02 + 1


def test_private_ram_and_commit_after_loading_against_the_measures(qwen4):
    hardware = replace(measured_pc(11400), commit=OWNER_COMMIT)
    est = estimate(qwen4, hardware, 65536, n_cpu_moe=14, ubatch=1024, projector_bytes=PROJECTOR_BYTES,
                   projector_in_ram=True)
    assert est.checkpoints == 16 and est.cache_ram == CACHE_RAM_MAX
    assert 1.0 <= est.ram_private_at_load / MIB / PRIVATE_LOADED <= 1.3
    assert 1.0 <= est.commit_at_load / MIB / COMMIT_LOADED <= 1.15
    # With use: the checkpoints and the cache entries really held, on top of the estimate at load,
    # stay within 5% of the private working set; the estimate counts every checkpoint and the
    # whole cache, so it stays above.
    for private, cache, checkpoints in PRIVATE_IN_USE:
        grown = est.ram_private_at_load / MIB + cache + checkpoints * CHECKPOINT_MIB
        assert grown >= private * 0.95 and est.ram_private / MIB > private
    assert est.commit_needed / MIB > COMMIT_PEAK_64K


def test_on_the_owners_pc_the_cache_stays_large_and_the_commit_fits(qwen4):
    for context, free in ((65536, FREE_64K), (131072, FREE_64K), (262144, FREE_256K)):
        plan = plan_launch(qwen4, MODEL, replace(measured_pc(free), commit=OWNER_COMMIT), context,
                           projector_bytes=PROJECTOR_BYTES)
        assert plan.can_start and plan.estimate.context == context
        assert plan.estimate.cache_ram == CACHE_RAM_MAX and plan.launch.cache_ram_mib == 8192
        assert plan.launch.ctx_checkpoints == 16 and plan.estimate.fits_commit
        assert not [note for note in plan.warnings
                    if note.code.startswith("commit") or note.code in ("prompt_cache_reduced", "ram_tight")]


def test_a_16gb_pc_with_a_small_page_file(qwen4):
    pc16 = HardwareProfile("windows", (GpuMemory("NVIDIA GeForce RTX 3060", "nvidia", 12288 * MIB, 11200 * MIB,
                                                 "nvidia-smi"),), 16 * GIB, 14 * GIB, 6, 12, DiskInfo("ssd", "nvme"))
    # Commit limit unknown: only the RAM decides, and the cache shrinks to what is left.
    unknown = plan_launch(qwen4, MODEL, pc16, 65536, projector_bytes=PROJECTOR_BYTES)
    assert unknown.can_start and 0 < unknown.estimate.cache_ram < CACHE_RAM_MAX
    assert "prompt_cache_reduced" in [note.code for note in unknown.warnings]
    # 16 GB of RAM and a 2.5 GB page file, 7 GB committed by Windows and the open programs: the model's
    # VRAM alone is about 10 GB of commit. The cache is off; Windows may enlarge a page file it
    # manages (warning), not a fixed one (do not start).
    for growth, can_start in (("system", True), ("none", False)):
        hardware = replace(pc16, commit=CommitInfo(int(18.5 * GIB), 7 * GIB, growth))
        plan = plan_launch(qwen4, MODEL, hardware, 65536, projector_bytes=PROJECTOR_BYTES)
        assert plan.estimate.cache_ram == 0 and plan.can_start is can_start
        codes = [note.code for note in (*plan.warnings, *plan.blockers)]
        assert ("commit_page_file_grows" if can_start else "commit_insufficient") in codes
        assert "prompt_cache_reduced" in codes or not can_start
