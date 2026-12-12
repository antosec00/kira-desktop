"""Synthetic GGUF headers and hardware profiles for the Kira Tune tests."""

import json
from pathlib import Path

from kira.local_engine.gguf import GgufHeader, TensorInfo
from kira.local_engine.machine import GIB, MIB, DiskInfo, GpuMemory, HardwareProfile

Q8_0, Q5_K, IQ2_S, BF16, F32 = 8, 13, 22, 30, 0
MODEL = Path("model-00001-of-00002.gguf")
QWEN4_HEADER = Path(__file__).parent / "fixtures" / "qwen4-35b-iq2s-header.json"


def qwen4_header() -> list[GgufHeader]:
    """The real header of Qwen4-35B-A3B GSQ-RCO IQ2_S (names, shapes, types; no weights), the model
    measured with llama-server b13120: the plan's estimates are checked against its logs."""
    data = json.loads(QWEN4_HEADER.read_text(encoding="utf-8"))
    return [GgufHeader(piece["version"], len(piece["tensors"]), piece["metadata"],
                       [TensorInfo(name, tuple(dims), kind) for name, dims, kind in piece["tensors"]])
            for piece in data["pieces"]]


def qwen_like(blocks: int = 41, interval: int = 4) -> list[GgufHeader]:
    """A header shaped like the owner's Qwen4-35B-A3B IQ2_S, with the ngram table as a second piece
    and a multi-token prediction head as the last block (``nextn_predict_layers = 1``)."""
    attention = [(index + 1) % interval == 0 or index == blocks - 1 for index in range(blocks)]
    metadata = {
        "general.architecture": "qwen4exp", "general.name": "Synthetic Qwen4", "general.file_type": 28,
        "split.count": 2, "split.no": 0,
        "qwen4exp.block_count": blocks, "qwen4exp.context_length": 1_048_576,
        "qwen4exp.embedding_length": 2048, "qwen4exp.attention.head_count": 16,
        "qwen4exp.attention.head_count_kv": 2, "qwen4exp.attention.key_length": 256,
        "qwen4exp.attention.value_length": 256, "qwen4exp.expert_count": 256,
        "qwen4exp.expert_used_count": 8, "qwen4exp.expert_feed_forward_length": 512,
        "qwen4exp.ssm.conv_kernel": 4, "qwen4exp.ssm.state_size": 128, "qwen4exp.ssm.group_count": 16,
        "qwen4exp.ssm.inner_size": 4096, "qwen4exp.full_attention_interval": interval,
        "qwen4exp.hyper_connection.count": 4, "qwen4exp.attention.indexer.key_length": 128,
        "qwen4exp.attention.recurrent_layers": [not flag for flag in attention],
        "qwen4exp.nextn_predict_layers": 1,
    }
    tensors = [TensorInfo("token_embd.weight", (2048, 248320), BF16),
               TensorInfo("output.weight", (2048, 248320), Q5_K),
               TensorInfo("output_norm.weight", (2048,), F32)]
    for index in range(blocks):
        block = f"blk.{index}."
        for name in ("ffn_up_exps", "ffn_gate_exps", "ffn_down_exps"):
            tensors.append(TensorInfo(block + name + ".weight", (2048, 512, 256), IQ2_S))
        tensors += [TensorInfo(block + "ffn_gate_inp.weight", (2048, 256), F32),
                    TensorInfo(block + "ffn_up_shexp.weight", (2048, 512), Q8_0),
                    TensorInfo(block + "ffn_down_shexp.weight", (512, 2048), Q8_0)]
        if attention[index]:
            tensors += [TensorInfo(block + "attn_q.weight", (2048, 8192), Q8_0),
                        TensorInfo(block + "attn_k.weight", (2048, 512), Q8_0),
                        TensorInfo(block + "attn_v.weight", (2048, 512), Q8_0),
                        TensorInfo(block + "attn_output.weight", (4096, 2048), Q8_0)]
        else:
            tensors += [TensorInfo(block + "attn_qkv_gate.weight", (2048, 12288), Q8_0),
                        TensorInfo(block + "ssm_out.weight", (4096, 2048), Q8_0),
                        TensorInfo(block + "ssm_a", (32,), F32)]
        if index == blocks - 1:
            tensors += [TensorInfo(block + "nextn.eh_proj.weight", (4096, 2048), Q8_0),
                        TensorInfo(block + "nextn.enorm.weight", (2048,), F32)]
    first = GgufHeader(3, len(tensors), metadata, tensors)
    second = GgufHeader(3, 1, {"split.count": 2, "split.no": 1},
                        [TensorInfo("per_layer_token_embd.weight", (128, 160_003_584), Q8_0)])
    return [first, second]


def dense_like(blocks: int = 40, layer_mib: int = 350) -> list[GgufHeader]:
    metadata = {"general.architecture": "llama", "llama.block_count": blocks, "llama.context_length": 131072,
                "llama.embedding_length": 5120, "llama.attention.head_count": 40,
                "llama.attention.head_count_kv": 8, "llama.feed_forward_length": 13824}
    tensors = [TensorInfo("token_embd.weight", (5120, 32000), Q8_0)]
    for index in range(blocks):
        tensors.append(TensorInfo(f"blk.{index}.attn_k.weight", (5120, 1024), Q8_0))
        tensors.append(TensorInfo(f"blk.{index}.ffn_up.weight", (layer_mib * MIB // 34 * 32,), Q8_0))
    return [GgufHeader(3, len(tensors), metadata, tensors)]


def pc(vram_gib: float | None, ram_gib: float, available_gib: float | None = None, *,
       free_gib: float | None = None, cores: int | None = 8) -> HardwareProfile:
    gpus = () if vram_gib is None else (GpuMemory("NVIDIA GeForce RTX", "nvidia", int(vram_gib * GIB),
                                                  None if free_gib is None else int(free_gib * GIB)),)
    return HardwareProfile("windows", gpus, int(ram_gib * GIB),
                           None if available_gib is None else int(available_gib * GIB), cores,
                           (cores or 8) * 2, DiskInfo("ssd", "sata"))


def codes(notes) -> list[str]:
    return [note.code for note in notes]
