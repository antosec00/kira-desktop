"""Kira Tune plans how a model is split between GPU and RAM, and refuses plans that would swap."""

from pathlib import Path

from local_engine_samples import MODEL, codes, dense_like, pc, qwen_like
import pytest

from kira.local_engine.machine import GIB, MIB
from kira.local_engine.plan import (DRIVER_RESERVE, MIN_AGENT_CONTEXT, LoadPlan, layout_from_headers,
                                    plan_launch, vram_budget)
from kira.local_engine.supervisor import build_command


@pytest.fixture(scope="module")
def qwen():
    return layout_from_headers(qwen_like())


# -- the header ------------------------------------------------------------------------------
def test_layout_splits_experts_layers_embeddings_and_lookup_tables(qwen):
    assert qwen.block_count == 41 and qwen.is_moe
    assert qwen.cpu_only_tensors == ("per_layer_token_embd",)
    assert qwen.cpu_only_bytes == 21_760_487_424
    assert qwen.expert_bytes[0] == 3 * 2048 * 512 * 256 // 256 * 82
    assert qwen.input_bytes == 2048 * 248320 * 2 and qwen.n_vocab == 248320
    # Shared experts and the router belong to the layer, not to the experts.
    assert qwen.dense_bytes[0] > 2048 * 256 * 4
    kv_layers = [index for index, layer in enumerate(qwen.layers_kv) if layer.kv_values]
    assert kv_layers == [3, 7, 11, 15, 19, 23, 27, 31, 35, 39, 40]
    # Recurrent layers keep a fixed state, independent of the context.
    assert qwen.layers_kv[0].recurrent_state == (3 * (4096 + 2 * 16 * 128) + 4096 * 128) * 4
    per_token = 11 * (2 * 512 * 34 // 32 + 128 * 2)
    assert qwen.kv_bytes(65536) == per_token * 65536 + 30 * qwen.layers_kv[0].recurrent_state


def test_layout_counts_every_layer_when_the_metadata_do_not_say():
    headers = dense_like(blocks=4)
    headers[0].tensors[:] = [tensor for tensor in headers[0].tensors if "attn" not in tensor.name]
    layout = layout_from_headers(headers)
    assert all(layer.kv_values == 8 * 128 * 2 for layer in layout.layers_kv)
    assert "kv_layout_assumed_full" in codes(layout.notes)


def test_sliding_window_layers_count_only_their_window():
    headers = dense_like(blocks=4)
    headers[0].metadata.update({"llama.attention.sliding_window": 4096,
                                "llama.attention.sliding_window_pattern": [True, True, True, False]})
    layout = layout_from_headers(headers)
    assert [layer.window for layer in layout.layers_kv] == [4096, 4096, 4096, None]
    full = layout.kv_bytes(131072, range(3, 4))
    assert layout.kv_bytes(131072, range(0, 1)) * 32 == full
    headers[0].metadata.pop("llama.attention.sliding_window_pattern")
    assert "kv_layout_assumed_full" in codes(layout_from_headers(headers).notes)


# -- the owner's PC and smaller GPUs -----------------------------------------------------------
def test_owner_pc_12gb_40gb_keeps_layers_on_gpu_and_some_experts_in_ram(qwen):
    plan = plan_launch(qwen, MODEL, pc(12, 40), 65536)
    est = plan.estimate
    assert plan.can_start and plan.context == 65536
    assert est.vram_needed <= est.vram_budget == 12 * GIB - 768 * MIB - DRIVER_RESERVE
    assert 0 < plan.launch.n_cpu_moe < 41
    assert est.vram["experts"] > 0 and est.ram["experts"] > 0
    assert est.ram["lookup_tables"] == qwen.cpu_only_bytes and est.vram.get("lookup_tables") is None
    assert est.ram["input_embedding"] == qwen.input_bytes and est.ram["dense"] == 0
    launch = plan.launch
    assert launch.n_gpu_layers == 42 and launch.threads == 8
    assert launch.cache_type == "q8_0" and launch.flash_attn == "on"
    assert launch.override_tensor == ("per_layer_token_embd=CPU",)
    command = build_command(Path("llama-server"), launch, 1234)
    assert command[command.index("--override-tensor") + 1] == "per_layer_token_embd=CPU"
    assert command[command.index("--n-cpu-moe") + 1] == str(launch.n_cpu_moe)
    assert {"ram_available_unknown", "lookup_tables_in_ram", "experts_in_ram"} <= set(codes(plan.warnings))
    data = plan.to_dict()
    assert data["vram"]["needed"] == est.vram_needed and data["blockers"] == []


def test_one_million_tokens_steps_the_context_down_on_12gb(qwen):
    plan = plan_launch(qwen, MODEL, pc(12, 40), 1_048_576)
    assert plan.context < 1_048_576 and plan.context >= MIN_AGENT_CONTEXT
    reduced = [note for note in plan.warnings if note.code == "context_reduced"]
    assert reduced and reduced[0].values == {"requested": 1_048_576, "context": plan.context}
    assert plan.estimate.fits_vram


def test_smaller_gpus_move_more_experts_to_ram(qwen):
    plans = {vram: plan_launch(qwen, MODEL, pc(vram, 40), 65536) for vram in (12, 8, 6)}
    moe = {vram: plan.launch.n_cpu_moe for vram, plan in plans.items()}
    assert moe[12] < moe[8] < moe[6] <= 41
    for plan in plans.values():
        assert plan.can_start and plan.estimate.fits_vram
        assert plan.launch.n_gpu_layers == 42  # attention and shared parts stay on the GPU
    assert plans[6].estimate.ram_needed > plans[12].estimate.ram_needed


def test_measured_free_vram_shrinks_the_budget_and_warns(qwen):
    busy = pc(12, 40, free_gib=4)
    assert vram_budget(busy) == 4 * GIB - DRIVER_RESERVE
    plan = plan_launch(qwen, MODEL, busy, 65536)
    assert "vram_in_use" in codes(plan.warnings)
    assert plan.launch.n_cpu_moe > plan_launch(qwen, MODEL, pc(12, 40), 65536).launch.n_cpu_moe


def test_cpu_only_runs_everything_from_ram(qwen):
    plan = plan_launch(qwen, MODEL, pc(None, 64, 60, cores=6), 32768)
    assert plan.can_start and "cpu_only" in codes(plan.warnings)
    assert plan.launch.n_gpu_layers == 0 and plan.launch.n_cpu_moe is None and plan.launch.threads == 6
    assert plan.estimate.vram == {} and plan.estimate.ram["kv_cache"] == qwen.kv_bytes(32768)


def test_little_ram_says_do_not_start_and_proposes_alternatives(qwen):
    plan = plan_launch(qwen, MODEL, pc(12, 32, 8), 65536)
    assert not plan.can_start
    (blocker,) = plan.blockers
    assert blocker.code == "ram_insufficient" and blocker.values["missing"] > 0
    assert blocker.values["available"] == 8 * GIB
    assert blocker.values["needed"] == plan.estimate.ram_resident + plan.estimate.ram_reserve
    alternatives = {note.code: note.values for note in plan.alternatives}
    assert alternatives["smaller_quantization"]["max_weights"] < qwen.weights_bytes
    assert alternatives["close_programs"]["free"] == blocker.values["missing"]
    # A shorter context leaves room on the GPU for more experts, so less stays in RAM.
    smaller = alternatives["reduce_context"]["context"]
    assert plan_launch(qwen, MODEL, pc(12, 32, 8), smaller).can_start


def test_mapped_lookup_tables_may_stay_on_the_disk(qwen):
    # The ngram table is memory-mapped and read a few rows at a time: when only the tables do
    # not fit, Windows reads them again from the disk (no page-file writes): start and warn.
    plan = plan_launch(qwen, MODEL, pc(12, 32, 20), 65536)
    est = plan.estimate
    assert plan.can_start and est.ram_cold == qwen.cpu_only_bytes + qwen.input_bytes
    assert est.ram_resident + est.ram_reserve <= 20 * GIB < est.ram_needed + est.ram_reserve
    (note,) = [note for note in plan.warnings if note.code == "lookup_tables_from_disk"]
    assert note.values["bytes"] == est.ram_cold and note.values["short"] > 0
    roomy = plan_launch(qwen, MODEL, pc(12, 64, 60), 65536)
    assert "lookup_tables_from_disk" not in codes(roomy.warnings)
    assert roomy.to_dict()["ram"]["resident"] == roomy.estimate.ram_resident


def test_do_not_start_offers_a_smaller_context_when_that_is_enough():
    layout = layout_from_headers(dense_like(blocks=32, layer_mib=120))
    hardware = pc(None, 16, 12)
    plan = plan_launch(layout, MODEL, hardware, 131072)
    assert not plan.can_start
    alternatives = {note.code: note.values for note in plan.alternatives}
    smaller = alternatives["reduce_context"]["context"]
    assert MIN_AGENT_CONTEXT <= smaller < 131072
    assert plan_launch(layout, MODEL, hardware, smaller).can_start


def test_dense_model_too_big_for_the_gpu_offloads_whole_layers():
    layout = layout_from_headers(dense_like(blocks=40, layer_mib=350))
    plan = plan_launch(layout, MODEL, pc(6, 40), 32768)
    assert plan.can_start and "partial_offload" in codes(plan.warnings)
    assert 0 < plan.launch.n_gpu_layers < 40 and plan.launch.n_cpu_moe is None
    assert plan.estimate.fits_vram and plan.estimate.ram["dense"] > 0
    assert plan.estimate.ram["output"] == layout.output_bytes


def test_context_is_capped_by_the_model_and_tight_ram_warns(qwen):
    small = layout_from_headers(dense_like(blocks=8, layer_mib=50))
    plan = plan_launch(small, MODEL, pc(12, 64), 1_048_576)
    assert plan.context == 131072 and "context_capped_by_model" in codes(plan.warnings)
    tight = plan_launch(qwen, MODEL, pc(12, 40, 11), 65536)
    assert tight.can_start and "ram_tight" in codes(tight.warnings)


def test_projector_stays_in_ram_when_the_vram_is_tight(qwen, tmp_path):
    from kira.local_engine.plan import estimate

    projector = tmp_path / "mmproj.gguf"
    with open(projector, "wb") as stream:
        stream.truncate(900 * MIB)
    # 12 GB: experts already go to RAM, so the projector would cost expert layers on the GPU.
    tight = plan_launch(qwen, MODEL, pc(12, 40), 65536, projector=projector)
    without = plan_launch(qwen, MODEL, pc(12, 40), 65536)
    on_gpu = estimate(qwen, pc(12, 40), 65536, n_cpu_moe=without.launch.n_cpu_moe, projector_bytes=900 * MIB)
    assert not on_gpu.fits_vram  # the same split with the projector on the GPU would not fit
    assert tight.launch.mmproj == projector and tight.launch.mmproj_offload is False
    assert tight.estimate.projector_in_ram and tight.estimate.ram["projector"] == 900 * MIB
    assert tight.estimate.vram["projector"] == 0 and tight.launch.n_cpu_moe == without.launch.n_cpu_moe
    assert "projector_in_ram" in codes(tight.warnings) and tight.to_dict()["projector_in_ram"] is True
    assert "--no-mmproj-offload" in build_command(MODEL, tight.launch, 1)
    # 24 GB: everything fits, the projector stays on the GPU.
    roomy = plan_launch(qwen, MODEL, pc(24, 64), 65536, projector=projector)
    assert roomy.launch.mmproj_offload is True and roomy.estimate.vram["projector"] == 900 * MIB
    assert roomy.launch.n_cpu_moe == 0 and "projector_in_ram" not in codes(roomy.warnings)
    assert "--no-mmproj-offload" not in build_command(MODEL, roomy.launch, 1)


def test_the_launch_sets_batches_and_turns_llama_cpp_fit_off(qwen):
    plan = plan_launch(qwen, MODEL, pc(12, 40), 65536)
    launch = plan.launch
    assert (launch.ubatch_size, launch.batch_size, launch.fit, launch.extra) == (512, 2048, "off", ())
    text = " ".join(build_command(MODEL, launch, 1))
    assert "--ubatch-size 512" in text and "--batch-size 2048" in text and "--fit off" in text


def test_plan_round_trips_to_json(qwen):
    import json
    plan = plan_launch(qwen, MODEL, pc(8, 40), 262144)
    assert isinstance(plan, LoadPlan)
    data = json.loads(json.dumps(plan.to_dict()))
    assert data["context"] == plan.context and data["n_cpu_moe"] == plan.launch.n_cpu_moe
