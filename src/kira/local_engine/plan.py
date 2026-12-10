"""Kira Tune's load plan: how a GGUF model is split between GPU and RAM before llama-server starts.

Everything is computed from the GGUF header (tensor shapes and types, attention metadata)
and the hardware profile, never from the weights:

* the weights are split per layer into experts (``blk.N.ffn_*_exps``, which llama.cpp's
  ``--n-cpu-moe N`` keeps in RAM for the first N layers) and the rest (attention, norms,
  router, shared experts); the input embedding always stays in RAM (llama.cpp's input
  layer), the output goes to the GPU, and look-up tables such as ``per_layer_token_embd``
  are forced into RAM with ``--override-tensor``;
* the KV cache is q8_0 and is counted only for the layers that keep one: recurrent layers
  hold a small fixed state, sliding-window layers a window. When the metadata do not say,
  every layer is counted in full;
* the VRAM must hold a fixed reserve for the desktop and the driver, the KV cache, the
  compute buffer (estimated with a margin), every non-expert part and the output; the
  space left is filled with as many expert layers as fit;
* when that is impossible the context steps down (1M, 512K, 256K, 128K, 64K, 32K); below
  32K Kira would not work as an agent, so layers are offloaded partially instead;
* an image projector goes to the GPU, unless the VRAM is tight (experts in RAM, a shorter
  context or a partial offload): then it stays in RAM (``--no-mmproj-offload``) when that
  frees room for more experts or more context. Vision keeps working, more slowly;
* what stays in RAM is of two kinds. The weights are memory-mapped from the model files
  (llama.cpp's default; Kira never passes ``--no-mmap``): Windows can drop those pages and
  read them again, it never writes them to the page file. The experts, layers and output
  kept in RAM are read at every token and must stay resident, like the memory the process
  allocates (KV cache and buffers in RAM, the image projector). The look-up tables and the
  input embedding are read a few rows at a time. When the resident part plus a reserve for
  the operating system does not fit, the plan says **do not start**: Windows would page
  memory out, and on a QLC SSD that freezes the whole PC. Tables that do not fit as well
  are read again from the disk when needed: slower, never a freeze, and the plan warns.

Warnings, blockers and alternatives are stable codes with numeric values; the interface
writes the sentences.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

from kira.local_engine.gguf import ArrayInfo, GgufHeader
from kira.local_engine.machine import GIB, MIB, HardwareProfile
from kira.local_engine.supervisor import ModelLaunch

# VRAM kept for the desktop when the free amount is unknown, and always for the driver
# (CUDA or Vulkan context, cuBLAS workspace, fragmentation).
DESKTOP_RESERVE = 768 * MIB
DRIVER_RESERVE = 512 * MIB
# RAM kept for the operating system and the programs already open.
RAM_RESERVE_MIN = 4 * GIB
RAM_RESERVE_SHARE = 0.15
# Below this headroom the plan starts but warns.
RAM_TIGHT = 2 * GIB
# CPU compute and pinned transfer buffers of llama.cpp.
HOST_BUFFERS = 512 * MIB
# The compute buffer is estimated, then enlarged by this factor plus a fixed amount.
COMPUTE_MARGIN = 1.2
COMPUTE_FIXED = 128 * MIB
DEFAULT_UBATCH = 512
DEFAULT_BATCH = 2048
CONTEXT_STEPS = (1_048_576, 524_288, 262_144, 131_072, 65_536, 32_768)
MIN_AGENT_CONTEXT = 32_768
DEFAULT_CONTEXT = 65_536
# q8_0: 34 bytes per block of 32 values. Indexer keys are counted as f16.
KV_BLOCK = (34, 32)
INDEXER_BYTES = 2
# Tensors that are looked up, not multiplied: always RAM, whatever the offload.
CPU_ONLY_TENSORS = ("per_layer_token_embd",)
# Fallback recurrent state per layer when the SSM sizes are missing.
RECURRENT_STATE_FALLBACK = 4 * MIB

_EXPERTS = re.compile(r"^blk\.(\d+)\.ffn_(?:up|down|gate|gate_up)_(?:ch)?exps(?:\.|$)")
_LAYER = re.compile(r"^blk\.(\d+)\.")
_ATTENTION = re.compile(r"^blk\.(\d+)\.attn_(?:k|v|qkv|kv|kv_a_mqa|k_b|v_b)\.weight$")
_RECURRENT = re.compile(r"^blk\.(\d+)\.ssm_")


# -- notes ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class PlanNote:
    """A stable code plus the numbers the interface needs to explain it."""
    code: str
    values: dict[str, int | str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, **self.values}


# -- what the header says ------------------------------------------------------------------
@dataclass(frozen=True)
class LayerKv:
    kv_values: int = 0
    """K plus V values per token stored by this layer (0: no KV cache)."""
    window: int | None = None
    """Sliding window in tokens, or None for full attention."""
    indexer_values: int = 0
    recurrent_state: int = 0
    """Fixed bytes of a recurrent layer's state, independent of the context."""


@dataclass(frozen=True)
class ModelLayout:
    architecture: str
    block_count: int
    expert_bytes: tuple[int, ...]
    dense_bytes: tuple[int, ...]
    """Everything of a layer except its experts: attention, norms, router, shared experts."""
    output_bytes: int
    input_bytes: int
    cpu_only_bytes: int
    cpu_only_tensors: tuple[str, ...]
    layers_kv: tuple[LayerKv, ...]
    n_vocab: int
    compute_width: int
    has_indexer: bool = False
    context_length: int | None = None
    notes: tuple[PlanNote, ...] = ()

    @property
    def is_moe(self) -> bool:
        return any(self.expert_bytes)

    @property
    def weights_bytes(self) -> int:
        return (sum(self.expert_bytes) + sum(self.dense_bytes) + self.output_bytes + self.input_bytes
                + self.cpu_only_bytes)

    def kv_bytes(self, context: int, layers: range | None = None) -> int:
        total = 0
        block, values = KV_BLOCK
        for index in layers if layers is not None else range(self.block_count):
            layer = self.layers_kv[index]
            tokens = min(context, layer.window) if layer.window else context
            total += -(-layer.kv_values * tokens // values) * block
            total += layer.indexer_values * context * INDEXER_BYTES
            total += layer.recurrent_state
        return total


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _per_layer(value: Any, count: int) -> list[int | None]:
    if isinstance(value, list) and len(value) == count:
        return [_int(item) for item in value]
    single = _int(value)
    return [single] * count


def _bool_list(value: Any, count: int) -> list[bool] | None:
    if isinstance(value, list) and len(value) == count and all(isinstance(item, bool) for item in value):
        return list(value)
    return None


def layout_from_headers(headers: Sequence[GgufHeader]) -> ModelLayout:
    """Read the plan's inputs from all pieces of a (possibly split) model."""
    if not headers:
        raise ValueError("no GGUF header")
    main = headers[0]
    arch = main.architecture or "unknown"
    notes: list[PlanNote] = []

    def meta(key: str) -> Any:
        return main.metadata.get(f"{arch}.{key}")

    tensors = [tensor for header in headers for tensor in header.tensors]
    numbered = [int(match.group(1)) for tensor in tensors if (match := _LAYER.match(tensor.name))]
    blocks = max(_int(meta("block_count")) or 0, max(numbered) + 1 if numbered else 0)
    experts = [0] * blocks
    dense = [0] * blocks
    output = input_bytes = cpu_only = 0
    cpu_only_names: list[str] = []
    attention_layers: set[int] = set()
    recurrent_layers: set[int] = set()
    has_output = False
    n_vocab = 0
    unknown_types = 0
    for tensor in tensors:
        size = tensor.nbytes
        unknown_types += not tensor.known_type
        stem = tensor.name.rsplit(".", 1)[0] if tensor.name.endswith((".weight", ".bias")) else tensor.name
        if any(stem == name or stem.endswith("." + name) for name in CPU_ONLY_TENSORS):
            cpu_only += size
            cpu_only_names.append(stem)
        elif match := _EXPERTS.match(tensor.name):
            experts[int(match.group(1))] += size
        elif match := _LAYER.match(tensor.name):
            index = int(match.group(1))
            dense[index] += size
            if _ATTENTION.match(tensor.name):
                attention_layers.add(index)
            if _RECURRENT.match(tensor.name):
                recurrent_layers.add(index)
        elif tensor.name == "token_embd.weight":
            input_bytes += size
            if len(tensor.dims) == 2:
                n_vocab = tensor.dims[1]
        else:
            output += size
            if tensor.name == "output.weight":
                has_output = True
                if len(tensor.dims) == 2:
                    n_vocab = n_vocab or tensor.dims[1]
    if not has_output:
        # Tied embeddings: llama.cpp loads the embedding a second time as the output.
        output += input_bytes
    if unknown_types:
        notes.append(PlanNote("tensor_types_unknown", {"tensors": unknown_types}))

    n_embd = _int(meta("embedding_length")) or 4096
    head_count = _per_layer(meta("attention.head_count"), blocks)
    head_count_kv = _per_layer(meta("attention.head_count_kv"), blocks)
    key_length = _int(meta("attention.key_length"))
    value_length = _int(meta("attention.value_length"))
    kv_lora_rank = _int(meta("attention.kv_lora_rank"))
    rope_dims = _int(meta("rope.dimension_count")) or 64
    indexer_key = _int(meta("attention.indexer.key_length")) or 0
    window = _int(meta("attention.sliding_window"))
    swa_pattern = _bool_list(meta("attention.sliding_window_pattern"), blocks)
    if window and swa_pattern is None:
        notes.append(PlanNote("kv_layout_assumed_full", {"reason": "sliding_window"}))
    recurrent_meta = _bool_list(meta("attention.recurrent_layers"), blocks)
    if recurrent_meta:
        recurrent_layers |= {index for index, flag in enumerate(recurrent_meta) if flag}
    interval = _int(meta("full_attention_interval"))
    if interval and not recurrent_meta and not recurrent_layers:
        recurrent_layers = {index for index in range(blocks) if (index + 1) % interval}
    compress = meta("attention.compress_ratios")
    if (isinstance(compress, list) and any(_int(ratio) for ratio in compress)) or isinstance(compress, ArrayInfo):
        notes.append(PlanNote("kv_compression_not_counted"))
    if not attention_layers and not recurrent_layers:
        # Unusual tensor names: every layer is assumed to keep a full KV cache.
        attention_layers = set(range(blocks))
        notes.append(PlanNote("kv_layout_assumed_full", {"reason": "tensor_names"}))

    conv = _int(meta("ssm.conv_kernel"))
    inner = _int(meta("ssm.inner_size"))
    state = _int(meta("ssm.state_size"))
    groups = _int(meta("ssm.group_count")) or 1
    if conv and inner and state:
        recurrent_state = ((conv - 1) * (inner + 2 * groups * state) + inner * state) * 4
    else:
        recurrent_state = RECURRENT_STATE_FALLBACK

    layers_kv = []
    for index in range(blocks):
        if index in recurrent_layers:
            layers_kv.append(LayerKv(recurrent_state=recurrent_state))
            continue
        if index not in attention_layers:
            layers_kv.append(LayerKv())
            continue
        heads = head_count[index] or 32
        heads_kv = head_count_kv[index] or heads
        k_len = key_length or max(1, n_embd // heads)
        v_len = value_length or k_len
        values = kv_lora_rank + rope_dims + kv_lora_rank if kv_lora_rank else heads_kv * (k_len + v_len)
        layer_window = window if window and swa_pattern and swa_pattern[index] else None
        layers_kv.append(LayerKv(values, layer_window, indexer_key))

    heads0 = head_count[0] or 32
    widths = [n_embd * (_int(meta("hyper_connection.count")) or 1), (inner or 0) * 2,
              heads0 * (key_length or n_embd // heads0) * 2, _int(meta("feed_forward_length")) or 0,
              (_int(meta("expert_used_count")) or 0) * (_int(meta("expert_feed_forward_length")) or 0) * 2]
    return ModelLayout(arch, blocks, tuple(experts), tuple(dense), output, input_bytes, cpu_only,
                       tuple(dict.fromkeys(cpu_only_names)), tuple(layers_kv), n_vocab or 32_000,
                       max(widths), bool(indexer_key), _int(meta("context_length")), tuple(notes))


# -- estimates -------------------------------------------------------------------------------
def compute_buffer(layout: ModelLayout, context: int, ubatch: int, cpu_expert_layer: int = 0) -> int:
    """The GPU compute buffer: logits of a whole micro-batch, activations, the attention mask
    and, for sparse-attention models, the indexer scores; enlarged by a margin."""
    raw = ubatch * layout.n_vocab * 4 + ubatch * layout.compute_width * 4 * 4
    if any(layer.kv_values for layer in layout.layers_kv):
        raw += ubatch * context * 2
    if layout.has_indexer:
        raw += ubatch * context * 4
    # Big batches copy one layer of RAM experts to the GPU to multiply them there:
    # ``cpu_expert_layer`` is the largest such layer.
    raw += cpu_expert_layer
    return int(raw * COMPUTE_MARGIN) + COMPUTE_FIXED


@dataclass(frozen=True)
class Estimate:
    context: int
    ubatch: int
    gpu_layers: int
    """Layers whose non-expert part is on the GPU, counted from the last one."""
    n_cpu_moe: int
    vram: dict[str, int]
    ram: dict[str, int]
    vram_budget: int
    ram_reserve: int
    ram_available: int
    projector_in_ram: bool = False

    @property
    def vram_needed(self) -> int:
        return sum(self.vram.values())

    @property
    def ram_needed(self) -> int:
        return sum(self.ram.values())

    @property
    def fits_vram(self) -> bool:
        return self.vram_needed <= self.vram_budget

    @property
    def ram_cold(self) -> int:
        """Mapped weights read a few rows at a time: Windows may leave them on the disk."""
        return sum(self.ram.get(part, 0) for part in COLD_RAM_PARTS)

    @property
    def ram_resident(self) -> int:
        """What must stay in RAM: allocated memory and the weights read at every token."""
        return self.ram_needed - self.ram_cold

    @property
    def fits_ram(self) -> bool:
        return self.ram_resident + self.ram_reserve <= self.ram_available

    @property
    def fits_ram_entirely(self) -> bool:
        return self.ram_needed + self.ram_reserve <= self.ram_available

    @property
    def ram_headroom(self) -> int:
        return self.ram_available - self.ram_resident - self.ram_reserve


# Mapped weights read a few rows at a time (sparse look-ups): they may stay on the disk.
COLD_RAM_PARTS = ("input_embedding", "lookup_tables")


def vram_budget(hardware: HardwareProfile) -> int:
    budget = 0
    for gpu in hardware.gpus:
        usable = gpu.total_bytes - DESKTOP_RESERVE
        if gpu.free_bytes is not None:
            usable = min(usable, gpu.free_bytes)
        budget += max(0, usable - DRIVER_RESERVE)
    return budget


def ram_reserve(hardware: HardwareProfile) -> int:
    return max(RAM_RESERVE_MIN, int(hardware.ram_total * RAM_RESERVE_SHARE))


def estimate(layout: ModelLayout, hardware: HardwareProfile, context: int, *, n_cpu_moe: int = 0,
             gpu_layers: int | None = None, ubatch: int = DEFAULT_UBATCH, projector_bytes: int = 0,
             projector_in_ram: bool = False) -> Estimate:
    """VRAM and RAM of one configuration. ``gpu_layers`` None means every layer and the output."""
    blocks = layout.block_count
    budget = vram_budget(hardware)
    on_gpu = blocks if gpu_layers is None else max(0, min(gpu_layers, blocks))
    if budget <= 0:
        on_gpu = 0
    full = on_gpu == blocks and budget > 0
    first_gpu = blocks - on_gpu
    cpu_moe = max(0, min(n_cpu_moe, blocks))
    gpu_range, cpu_range = range(first_gpu, blocks), range(0, first_gpu)
    expert_on_gpu = [index >= cpu_moe and index >= first_gpu for index in range(blocks)]
    vram: dict[str, int] = {}
    if on_gpu or full:
        vram = {
            "dense": sum(layout.dense_bytes[index] for index in gpu_range),
            "experts": sum(size for index, size in enumerate(layout.expert_bytes) if expert_on_gpu[index]),
            "output": layout.output_bytes if full else 0,
            "kv_cache": layout.kv_bytes(context, gpu_range),
            "compute": compute_buffer(layout, context, ubatch, max(
                (size for index, size in enumerate(layout.expert_bytes) if not expert_on_gpu[index]),
                default=0)),
            "projector": 0 if projector_in_ram else projector_bytes,
        }
    ram = {
        "experts": sum(size for index, size in enumerate(layout.expert_bytes) if not expert_on_gpu[index]),
        "input_embedding": layout.input_bytes,
        "lookup_tables": layout.cpu_only_bytes,
        "dense": sum(layout.dense_bytes[index] for index in cpu_range),
        "output": 0 if full else layout.output_bytes,
        "kv_cache": layout.kv_bytes(context, cpu_range),
        "buffers": HOST_BUFFERS if vram else HOST_BUFFERS + compute_buffer(layout, context, ubatch),
        "projector": projector_bytes if projector_in_ram or not vram else 0,
    }
    available = hardware.ram_available if hardware.ram_available is not None else hardware.ram_total
    return Estimate(context, ubatch, on_gpu, cpu_moe, vram, ram, budget, ram_reserve(hardware), available,
                    bool(projector_in_ram and vram and projector_bytes))


# -- the plan ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class LoadPlan:
    launch: ModelLaunch
    can_start: bool
    requested_context: int
    estimate: Estimate
    warnings: tuple[PlanNote, ...] = ()
    blockers: tuple[PlanNote, ...] = ()
    alternatives: tuple[PlanNote, ...] = ()

    @property
    def context(self) -> int:
        return self.estimate.context

    def to_dict(self) -> dict[str, Any]:
        est = self.estimate
        return {
            "can_start": self.can_start, "requested_context": self.requested_context,
            "context": est.context, "ubatch": est.ubatch, "gpu_layers": est.gpu_layers,
            "n_cpu_moe": self.launch.n_cpu_moe, "threads": self.launch.threads,
            "projector_in_ram": est.projector_in_ram,
            "vram": {"parts": dict(est.vram), "needed": est.vram_needed, "budget": est.vram_budget},
            "ram": {"parts": dict(est.ram), "needed": est.ram_needed, "resident": est.ram_resident,
                    "cold": est.ram_cold, "reserve": est.ram_reserve, "available": est.ram_available},
            "warnings": [note.to_dict() for note in self.warnings],
            "blockers": [note.to_dict() for note in self.blockers],
            "alternatives": [note.to_dict() for note in self.alternatives],
        }


def context_steps(requested: int) -> list[int]:
    floor = min(requested, MIN_AGENT_CONTEXT)
    return [requested] + [step for step in CONTEXT_STEPS if floor <= step < requested]


def _fit_full(layout: ModelLayout, hardware: HardwareProfile, context: int, ubatch: int,
              projector_bytes: int, projector_in_ram: bool = False) -> Estimate | None:
    """Every non-expert part on the GPU, then as many expert layers as fit (the last ones)."""
    blocks = layout.block_count
    projector: dict[str, Any] = {"projector_bytes": projector_bytes, "projector_in_ram": projector_in_ram}
    if not layout.is_moe:
        result = estimate(layout, hardware, context, ubatch=ubatch, **projector)
        return result if result.fits_vram else None
    all_on_gpu = estimate(layout, hardware, context, ubatch=ubatch, **projector)
    if all_on_gpu.fits_vram:
        return all_on_gpu
    for n_cpu_moe in range(1, blocks + 1):
        candidate = estimate(layout, hardware, context, n_cpu_moe=n_cpu_moe, ubatch=ubatch, **projector)
        if candidate.fits_vram:
            return candidate
    return None


def _fit_partial(layout: ModelLayout, hardware: HardwareProfile, context: int, ubatch: int,
                 projector_bytes: int, projector_in_ram: bool = False) -> Estimate:
    """Whole layers on the GPU, from the last one, with every expert in RAM."""
    cpu_moe = layout.block_count if layout.is_moe else 0
    projector: dict[str, Any] = {"projector_bytes": projector_bytes, "projector_in_ram": projector_in_ram}
    best = estimate(layout, hardware, context, n_cpu_moe=cpu_moe, gpu_layers=0, ubatch=ubatch, **projector)
    for layers in range(1, layout.block_count):
        candidate = estimate(layout, hardware, context, n_cpu_moe=cpu_moe, gpu_layers=layers, ubatch=ubatch,
                             **projector)
        if not candidate.fits_vram:
            break
        best = candidate
    return best


def _choose(layout: ModelLayout, hardware: HardwareProfile, context: int, ubatch: int, projector_bytes: int,
            projector_in_ram: bool) -> tuple[Estimate, bool]:
    """The largest context (down to 32K) that fits fully, else a partial offload; ``(estimate, partial)``."""
    for step in context_steps(context):
        chosen = _fit_full(layout, hardware, step, ubatch, projector_bytes, projector_in_ram)
        if chosen:
            return chosen, False
    return _fit_partial(layout, hardware, min(context, MIN_AGENT_CONTEXT), ubatch, projector_bytes,
                        projector_in_ram), True


def _roomier(alt: Estimate, alt_partial: bool, base: Estimate, base_partial: bool) -> bool:
    """Whether ``alt`` gives the model more of the GPU: no partial offload, more context, more experts."""
    if alt_partial != base_partial:
        return base_partial
    if alt.context != base.context:
        return alt.context > base.context
    if alt_partial:
        return alt.gpu_layers > base.gpu_layers
    return alt.n_cpu_moe < base.n_cpu_moe


def threads_for(hardware: HardwareProfile) -> tuple[int, bool]:
    """Physical cores; ``(threads, known)``."""
    if hardware.physical_cores:
        return hardware.physical_cores, True
    logical = hardware.logical_cores or 4
    return max(1, logical // 2), False


def make_launch(layout: ModelLayout, model_path: Path, est: Estimate, hardware: HardwareProfile, *,
                projector: Path | None = None, alias: str | None = None) -> ModelLaunch:
    threads, _ = threads_for(hardware)
    full = est.gpu_layers == layout.block_count and est.vram_budget > 0
    return ModelLaunch(
        model=model_path, ctx_size=est.context,
        # One more than the layers puts the output on the GPU as well.
        n_gpu_layers=layout.block_count + 1 if full else est.gpu_layers,
        n_cpu_moe=est.n_cpu_moe if layout.is_moe and est.gpu_layers else None, threads=threads,
        override_tensor=tuple(f"{re.escape(name)}=CPU" for name in layout.cpu_only_tensors),
        mmproj=projector, alias=alias, cache_type="q8_0", flash_attn="on",
        ubatch_size=est.ubatch, batch_size=max(DEFAULT_BATCH, est.ubatch),
        mmproj_offload=not est.projector_in_ram, fit="off")


def plan_launch(layout: ModelLayout, model_path: Path, hardware: HardwareProfile,
                requested_context: int | None = None, *, ubatch: int = DEFAULT_UBATCH,
                projector: Path | None = None, projector_bytes: int | None = None,
                alias: str | None = None) -> LoadPlan:
    """The launch parameters, the memory estimates and the reasons, or «do not start»."""
    warnings: list[PlanNote] = list(layout.notes)
    if projector is not None and projector_bytes is None:
        try:
            projector_bytes = projector.stat().st_size
        except OSError:
            projector_bytes = 0
    projector_bytes = projector_bytes or 0
    requested = requested_context or min(layout.context_length or DEFAULT_CONTEXT, DEFAULT_CONTEXT)
    context = requested
    if layout.context_length and context > layout.context_length:
        context = layout.context_length
        warnings.append(PlanNote("context_capped_by_model", {"context": context}))

    budget = vram_budget(hardware)
    if not hardware.gpus:
        warnings.append(PlanNote("cpu_only"))
    elif budget <= 0:
        warnings.append(PlanNote("vram_unavailable"))
    for gpu in hardware.gpus:
        if gpu.free_bytes is None:
            warnings.append(PlanNote("vram_free_unknown", {"gpu": gpu.name}))
        elif gpu.free_bytes < gpu.total_bytes * 0.7:
            warnings.append(PlanNote("vram_in_use", {"gpu": gpu.name, "used": gpu.total_bytes - gpu.free_bytes}))
    if len(hardware.gpus) > 1:
        warnings.append(PlanNote("multi_gpu_estimate", {"gpus": len(hardware.gpus)}))

    if budget > 0:
        chosen, partial = _choose(layout, hardware, context, ubatch, projector_bytes, False)
        if projector_bytes and (partial or chosen.context < context or chosen.n_cpu_moe):
            # Tight VRAM: the projector in RAM may leave room for more experts or more context.
            alt, alt_partial = _choose(layout, hardware, context, ubatch, projector_bytes, True)
            if (alt.fits_ram or not chosen.fits_ram) and _roomier(alt, alt_partial, chosen, partial):
                chosen, partial = alt, alt_partial
                warnings.append(PlanNote("projector_in_ram", {"bytes": projector_bytes}))
        if partial:
            warnings.append(PlanNote("partial_offload", {"gpu_layers": chosen.gpu_layers,
                                                         "layers": layout.block_count}))
    else:
        chosen = estimate(layout, hardware, context, gpu_layers=0, ubatch=ubatch,
                          projector_bytes=projector_bytes)
    if chosen.context < context:
        warnings.append(PlanNote("context_reduced", {"requested": context, "context": chosen.context}))
    if layout.is_moe and chosen.n_cpu_moe:
        warnings.append(PlanNote("experts_in_ram", {"layers": chosen.n_cpu_moe, "bytes": chosen.ram["experts"]}))
    if layout.cpu_only_bytes:
        warnings.append(PlanNote("lookup_tables_in_ram", {"bytes": layout.cpu_only_bytes}))
    if hardware.ram_available is None:
        warnings.append(PlanNote("ram_available_unknown"))
    _, cores_known = threads_for(hardware)
    if not cores_known:
        warnings.append(PlanNote("physical_cores_unknown"))
    if hardware.disk.kind == "hdd":
        warnings.append(PlanNote("slow_disk"))

    blockers: list[PlanNote] = []
    alternatives: list[PlanNote] = []
    if not chosen.fits_ram:
        deficit = -chosen.ram_headroom
        blockers.append(PlanNote("ram_insufficient", {"needed": chosen.ram_resident + chosen.ram_reserve,
                                                      "available": chosen.ram_available,
                                                      "missing": deficit}))
        alternatives.extend(_alternatives(layout, hardware, chosen, deficit, ubatch, projector_bytes))
    elif chosen.ram_headroom < RAM_TIGHT:
        warnings.append(PlanNote("ram_tight", {"headroom": chosen.ram_headroom}))
    if not blockers and chosen.ram_cold and not chosen.fits_ram_entirely:
        warnings.append(PlanNote("lookup_tables_from_disk", {
            "bytes": chosen.ram_cold,
            "short": chosen.ram_needed + chosen.ram_reserve - chosen.ram_available}))

    launch = make_launch(layout, model_path, chosen, hardware, projector=projector, alias=alias)
    return LoadPlan(launch, not blockers, requested, chosen, tuple(warnings), tuple(blockers),
                    tuple(alternatives))


def _alternatives(layout: ModelLayout, hardware: HardwareProfile, chosen: Estimate, deficit: int,
                  ubatch: int, projector_bytes: int) -> list[PlanNote]:
    found: list[PlanNote] = []
    # Below MIN_AGENT_CONTEXT Kira's own instructions and tools would not fit: not an option.
    for step in (step for step in CONTEXT_STEPS if MIN_AGENT_CONTEXT <= step < chosen.context):
        if chosen.vram_budget > 0:
            in_ram = chosen.projector_in_ram
            candidate = _fit_full(layout, hardware, step, ubatch, projector_bytes, in_ram) or _fit_partial(
                layout, hardware, step, ubatch, projector_bytes, in_ram)
        else:
            candidate = estimate(layout, hardware, step, gpu_layers=0, ubatch=ubatch,
                                 projector_bytes=projector_bytes)
        if candidate.fits_ram:
            found.append(PlanNote("reduce_context", {"context": step}))
            break
    # A smaller quantization shrinks every weight roughly in proportion.
    if layout.weights_bytes > deficit:
        found.append(PlanNote("smaller_quantization", {"max_weights": layout.weights_bytes - deficit}))
    used_by_others = hardware.ram_total - chosen.ram_available
    if hardware.ram_available is not None and 0 < deficit <= used_by_others:
        found.append(PlanNote("close_programs", {"free": deficit}))
    return found


def plan_for_model(headers: Sequence[GgufHeader], model_path: Path, hardware: HardwareProfile,
                   requested_context: int | None = None, **options: Any) -> LoadPlan:
    """Convenience: ``headers`` are all pieces of the model, ``model_path`` the first piece."""
    return plan_launch(layout_from_headers(headers), model_path, hardware, requested_context, **options)


def with_overrides(plan: LoadPlan, layout: ModelLayout, hardware: HardwareProfile, *,
                   n_cpu_moe: int | None = None, ubatch: int | None = None) -> tuple[Estimate, ModelLaunch]:
    """Re-estimate a plan with another expert split or micro-batch (used by Kira Tune)."""
    est = plan.estimate
    projector_bytes = est.vram.get("projector", 0) or est.ram.get("projector", 0)
    new = estimate(layout, hardware, est.context,
                   n_cpu_moe=est.n_cpu_moe if n_cpu_moe is None else n_cpu_moe,
                   gpu_layers=None if est.gpu_layers == layout.block_count else est.gpu_layers,
                   ubatch=est.ubatch if ubatch is None else ubatch, projector_bytes=projector_bytes,
                   projector_in_ram=est.projector_in_ram)
    return new, make_launch(layout, plan.launch.model, new, hardware, projector=plan.launch.mmproj,
                            alias=plan.launch.alias)
