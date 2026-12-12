"""Kira Tune's load plan: how a GGUF model is split between GPU and RAM before llama-server starts.

Everything is computed from the GGUF header (tensor shapes and types, attention metadata)
and the hardware profile, never from the weights:

* only the layers the engine loads are counted. A multi-token prediction (MTP) head, the last
  ``nextn_predict_layers`` blocks (``blk.N.nextn.*``), is ignored by llama.cpp b13120 and
  costs neither VRAM nor KV cache;
* the weights are split per layer into experts (``blk.N.ffn_*_exps``, which llama.cpp's
  ``--n-cpu-moe N`` keeps in RAM for the first N layers) and the rest (attention, norms,
  router, shared experts); the input embedding always stays in RAM (llama.cpp's input
  layer), the output goes to the GPU, and look-up tables such as ``per_layer_token_embd``
  are forced into RAM with ``--override-tensor``;
* the KV cache is q8_0 and is counted only for the layers that keep one: recurrent layers
  hold a small fixed state, sliding-window layers a window. When the metadata do not say,
  every layer is counted in full;
* the VRAM estimate is the sum of what llama-server allocates (weights, KV cache, compute
  buffer) plus the driver's own overhead; it must stay below the free VRAM minus a margin
  of 1 GiB for the desktop, the browser and Kira's window. The space left is filled with as
  many expert layers as fit;
* when that is impossible the context steps down (1M, 512K, 256K, 128K, 64K, 32K); below
  32K Kira would not work as an agent, so layers are offloaded partially instead;
* the micro-batch is 1024 when that keeps the context and costs at most two expert layers
  against 512 (prompt reading is 30-50% faster), else 512;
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
  The working set measured during short runs is lower than the whole estimate because mapped
  weights only enter it when they are read: a few prompts leave most rows of the look-up
  tables, and many of the RAM experts, on the disk. A long session reads more of them, so
  the estimate keeps counting the RAM experts in full;
* llama-server's memory grows with use in two places, both counted and both limited by the
  plan, which always passes them explicitly:

  - the **context checkpoints** of the slot (``--ctx-checkpoints``): models with a recurrent
    state or a sliding window cannot step back in their cache, so llama-server saves the
    state at a few positions of each prompt and restarts from there when a new prompt shares
    the beginning. One checkpoint is the recurrent state (63.09 MiB for the measured qwen4exp)
    plus the window's KV cache. The plan keeps at most ``CHECKPOINTS_BUDGET`` of them (16 for
    that model; the measured agent turns used up to 14, and restored the 11th from the last);
  - the **prompt cache** (``--cache-ram``, 8 GiB by default): when another conversation
    arrives, the one in the slot is copied to RAM (its KV cache, its recurrent state and its
    checkpoints) and copied back when it returns, instead of being read again. llama-server
    allocates the new entry before it drops the oldest ones, and always keeps the last entry
    even beyond the limit, so the cache holds at most the limit plus one entry of the whole
    context. The limit is what is left above the reserve once everything else is counted,
    minus that entry, at most 8 GiB; when not even one entry fits the cache is off (``0``);
* the commit limit (RAM plus page file) must hold what llama-server reserves: on Windows that
  is its VRAM as well (the graphics driver commits it), plus the RAM it allocates, plus the
  engine's own reservations (``ENGINE_COMMIT``); the mapped weights do not count. When it does
  not fit the plan warns if Windows can enlarge the page file (or when that is not known), and
  says **do not start** when it cannot.

Warnings, blockers and alternatives are stable codes with numeric values; the interface
writes the sentences.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
import re
from typing import Any

from kira.local_engine.gguf import ArrayInfo, GgufHeader
from kira.local_engine.machine import GIB, MIB, HardwareProfile
from kira.local_engine.supervisor import ModelLaunch

# VRAM. The driver's own allocations (CUDA or Vulkan context, cuBLAS workspace, allocator
# slack) are not in llama-server's log: nvidia-smi's increase minus the logged buffers gave
# 189-242 MiB with the b13120 CUDA 12.4 engine on a 12 GB card. Counted once per GPU.
DRIVER_OVERHEAD = 256 * MIB
# Left free at the peak for the desktop, the browser and Kira's own window.
DESKTOP_MARGIN = 1 * GIB
# When the free VRAM cannot be read, the desktop and the driver are assumed to hold this much
# already (0.8-1.1 GiB on a Windows desktop at rest, the driver's reservation included).
VRAM_IN_USE_UNKNOWN = 1 * GIB
# RAM kept for the operating system and the programs already open.
RAM_RESERVE_MIN = 4 * GIB
RAM_RESERVE_SHARE = 0.15
# Below this headroom the plan starts but warns.
RAM_TIGHT = 2 * GIB
# What llama-server holds in RAM besides the buffers it logs: the CUDA runtime and its kernels,
# the server, the sampler, graphs built at the first request. Measured with the b13120 CUDA
# engine (Windows, WorkingSetPrivate): 194 MiB above the logged buffers after loading, 385 MiB
# more after the first request.
ENGINE_RAM = 512 * MIB
# What it commits in all besides its buffers, ENGINE_RAM included: the runtime reserves much
# more than it touches. Measured: 1486 MiB of commit outside the VRAM without the projector,
# 75 of them logged buffers; 12680 MiB in all at 64K (VRAM, projector and buffers included).
ENGINE_COMMIT = 1792 * MIB
# Commit left to the programs already open, which keep allocating.
COMMIT_RESERVE = 2 * GIB
# Prompt cache (--cache-ram): llama.cpp's default limit is the ceiling; it moves in steps.
CACHE_RAM_MAX = 8 * GIB
CACHE_RAM_STEP = 256 * MIB
CACHE_ENTRY_TOKEN_BYTES = 64
"""A saved prompt's cell metadata (positions, sequences) next to its KV cache."""
# Context checkpoints per slot (--ctx-checkpoints): llama.cpp's default 32 is the ceiling, the
# budget decides below it. One checkpoint is padded for the small extras next to the state
# (0.28 MiB measured).
CHECKPOINTS_MAX = 32
CHECKPOINTS_MIN = 4
CHECKPOINTS_BUDGET = 1 * GIB
CHECKPOINT_PAD = 1 * MIB
# Compute buffers, fitted on b13120 CUDA with flash attention and a q8_0 cache. Measured
# for qwen4exp (row width 8192, one attention layer of 1024 K+V values and 256 indexer
# values per token), MiB, against this formula:
#
#   context  ubatch  GPU measured  GPU formula   CUDA_Host measured  host formula (no HOST_FIXED)
#    65536     512       325.9         424.0           37.1              44.0
#    65536    1024       552.8         656.0           73.2              88.0
#   262144     512      1081.8        1216.0           87.9             104.0
#   262144    1024      1612.5        1760.0          172.0             208.0
#
# The GPU buffer does not change with --n-cpu-moe (identical from 11 to 17 expert layers in
# RAM): llama.cpp streams the RAM experts it multiplies on the GPU without reserving them.
COMPUTE_ROWS = 8
"""f32 activation rows of the widest layer per micro-batch token (fit: 7.85)."""
MASK_BYTES = 2.0
"""f16 attention mask per micro-batch token and context token."""
SPARSE_MASK_BYTES = 3.25
"""The same with a sparse-attention indexer, its scores included (fit: 3.17)."""
KV_F16_BYTES = 2
"""Flash attention converts one layer's q8_0 K/V (and indexer keys) to f16 (fit: 2410 of 2560 bytes)."""
COMPUTE_FIXED = 32 * MIB
"""Rotation buffers of the KV caches (5 MiB measured), small recurrent extras, one row of logits."""
HOST_ROWS = 6
"""Bytes per micro-batch token and unit of row width of the CPU compute buffer (fit: 5.0)."""
HOST_MASK_BYTES = 0.625
"""Its part per micro-batch token and context token (fit: 0.53)."""
HOST_FIXED = 64 * MIB
"""Output buffer and pinned transfer buffers of llama.cpp in RAM."""
# An image projector computes in its own buffer: 248 MiB measured for a 861 MiB projector.
PROJECTOR_COMPUTE_SHARE = 0.3
UBATCH = 512
BIG_UBATCH = 1024
"""Measured: prompt reading +32% at 64K and +44-51% at 256K, writing equal or +7%."""
BIG_UBATCH_MAX_EXPERT_LAYERS = 2
"""Two more expert layers on the GPU measured +3-8% writing: worth less than the big micro-batch."""
DEFAULT_BATCH = 2048
CONTEXT_STEPS = (1_048_576, 524_288, 262_144, 131_072, 65_536, 32_768)
MIN_AGENT_CONTEXT = 32_768
DEFAULT_CONTEXT = 65_536
# q8_0: 34 bytes per block of 32 values, for the attention cache and the indexer keys alike.
KV_BLOCK = (34, 32)
# Tensors that are looked up, not multiplied: always RAM, whatever the offload.
CPU_ONLY_TENSORS = ("per_layer_token_embd",)
# Fallback recurrent state per layer when the SSM sizes are missing.
RECURRENT_STATE_FALLBACK = 4 * MIB

_EXPERTS = re.compile(r"^blk\.(\d+)\.ffn_(?:up|down|gate|gate_up)_(?:ch)?exps(?:\.|$)")
_LAYER = re.compile(r"^blk\.(\d+)\.")
_ATTENTION = re.compile(r"^blk\.(\d+)\.attn_(?:k|v|qkv|kv|kv_a_mqa|k_b|v_b)\.weight$")
_RECURRENT = re.compile(r"^blk\.(\d+)\.ssm_")
_MTP = re.compile(r"^blk\.(\d+)\.nextn\.")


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
    """Keys of a sparse-attention indexer per token, in the cache type (q8_0) like K and V."""
    recurrent_state: int = 0
    """Fixed bytes of a recurrent layer's state, independent of the context."""


@dataclass(frozen=True)
class ModelLayout:
    architecture: str
    block_count: int
    """Layers the engine loads: the MTP head's layers are not among them."""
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
    skipped_layers: int = 0
    """Blocks of a multi-token prediction head after the last loaded layer; b13120 ignores them."""
    skipped_bytes: int = 0
    skipped_tensors: int = 0

    @property
    def is_moe(self) -> bool:
        return any(self.expert_bytes)

    @property
    def weights_bytes(self) -> int:
        """The weights the engine loads (a skipped MTP head is not read)."""
        return (sum(self.expert_bytes) + sum(self.dense_bytes) + self.output_bytes + self.input_bytes
                + self.cpu_only_bytes)

    def kv_parts(self, context: int, layers: range | None = None) -> dict[str, int]:
        """KV cache bytes split as llama.cpp logs them: attention, indexer keys, recurrent state."""
        block, values = KV_BLOCK
        parts = {"attention": 0, "indexer": 0, "recurrent": 0}
        for index in layers if layers is not None else range(self.block_count):
            layer = self.layers_kv[index]
            tokens = min(context, layer.window) if layer.window else context
            parts["attention"] += -(-layer.kv_values * tokens // values) * block
            parts["indexer"] += -(-layer.indexer_values * context // values) * block
            parts["recurrent"] += layer.recurrent_state
        return parts

    def kv_bytes(self, context: int, layers: range | None = None) -> int:
        return sum(self.kv_parts(context, layers).values())


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _per_layer(value: Any, count: int, written: int) -> list[int | None]:
    """A per-layer value for the first ``count`` layers; arrays may also cover ``written`` layers."""
    if isinstance(value, list) and len(value) in (count, written):
        return [_int(item) for item in value[:count]]
    single = _int(value)
    return [single] * count


def _bool_list(value: Any, count: int, written: int) -> list[bool] | None:
    if (isinstance(value, list) and len(value) in (count, written)
            and all(isinstance(item, bool) for item in value)):
        return list(value[:count])
    return None


def _first_mtp_layer(tensors: Sequence[Any], written: int, nextn: int | None) -> int:
    """The first block of a multi-token prediction head: the last ``nextn_predict_layers`` blocks,
    or the first one with ``blk.N.nextn.*`` tensors. ``written`` when there is none."""
    first = written - nextn if nextn and 0 < nextn < written else written
    marked = [int(match.group(1)) for tensor in tensors if (match := _MTP.match(tensor.name))]
    if marked and 0 < min(marked) < first:
        first = min(marked)
    return first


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
    written = max(_int(meta("block_count")) or 0, max(numbered) + 1 if numbered else 0)
    # llama.cpp b13120 does not load a multi-token prediction head ("model has unused tensor
    # blk.40.* -- ignoring", "offloading 40 repeating layers"): its weights take no VRAM and its
    # layer keeps no KV cache. A later engine may load it for speculative decoding: then these
    # layers count again.
    blocks = _first_mtp_layer(tensors, written, _int(meta("nextn_predict_layers")))
    skipped_bytes = skipped_tensors = 0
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
        if (layer_match := _LAYER.match(tensor.name)) and int(layer_match.group(1)) >= blocks:
            skipped_bytes += size
            skipped_tensors += 1
            continue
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
    head_count = _per_layer(meta("attention.head_count"), blocks, written)
    head_count_kv = _per_layer(meta("attention.head_count_kv"), blocks, written)
    key_length = _int(meta("attention.key_length"))
    value_length = _int(meta("attention.value_length"))
    kv_lora_rank = _int(meta("attention.kv_lora_rank"))
    rope_dims = _int(meta("rope.dimension_count")) or 64
    indexer_key = _int(meta("attention.indexer.key_length")) or 0
    window = _int(meta("attention.sliding_window"))
    swa_pattern = _bool_list(meta("attention.sliding_window_pattern"), blocks, written)
    if window and swa_pattern is None:
        notes.append(PlanNote("kv_layout_assumed_full", {"reason": "sliding_window"}))
    recurrent_meta = _bool_list(meta("attention.recurrent_layers"), blocks, written)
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
        # b13120 keeps the indexer keys at the attention head size (log: "n_embd_head_k_all =
        # 256" for qwen4exp, whose indexer.key_length is 128): the larger of the two is counted.
        indexer = max(indexer_key, key_length or 0) if indexer_key else 0
        layers_kv.append(LayerKv(values, layer_window, indexer))

    heads0 = head_count[0] or 32
    widths = [n_embd * (_int(meta("hyper_connection.count")) or 1), (inner or 0) * 2,
              heads0 * (key_length or n_embd // heads0) * 2, _int(meta("feed_forward_length")) or 0,
              (_int(meta("expert_used_count")) or 0) * (_int(meta("expert_feed_forward_length")) or 0) * 2]
    return ModelLayout(arch, blocks, tuple(experts), tuple(dense), output, input_bytes, cpu_only,
                       tuple(dict.fromkeys(cpu_only_names)), tuple(layers_kv), n_vocab or 32_000,
                       max(widths), bool(indexer_key), _int(meta("context_length")), tuple(notes),
                       written - blocks, skipped_bytes, skipped_tensors)


# -- estimates -------------------------------------------------------------------------------
def _kv_f16_bytes(layout: ModelLayout, context: int) -> int:
    """One layer's K/V and indexer keys for the whole context as f16: the largest layer."""
    return max(((min(context, layer.window) if layer.window else context) * (layer.kv_values + layer.indexer_values)
                * KV_F16_BYTES for layer in layout.layers_kv), default=0)


def compute_buffer(layout: ModelLayout, context: int, ubatch: int) -> int:
    """The GPU compute buffer (see the table above ``COMPUTE_ROWS``): activations of a micro-batch,
    the attention mask (with the indexer scores of sparse-attention models) and one layer's
    K/V converted to f16. Above the four measured points by 98-147 MiB (9-30%)."""
    raw = ubatch * layout.compute_width * 4 * COMPUTE_ROWS
    if any(layer.kv_values for layer in layout.layers_kv):
        raw += int(ubatch * context * (SPARSE_MASK_BYTES if layout.has_indexer else MASK_BYTES))
        raw += _kv_f16_bytes(layout, context)
    return raw + COMPUTE_FIXED


def host_buffers(layout: ModelLayout, context: int, ubatch: int) -> int:
    """llama.cpp's compute buffer in RAM next to a GPU (CUDA_Host: the RAM experts' activations,
    the input rows) plus the output and transfer buffers. Above the measured points by 7-36 MiB
    before ``HOST_FIXED``."""
    return int(ubatch * (layout.compute_width * HOST_ROWS + context * HOST_MASK_BYTES)) + HOST_FIXED


def projector_compute(projector_bytes: int) -> int:
    """The image projector's own compute buffer, where the projector is."""
    return int(projector_bytes * PROJECTOR_COMPUTE_SHARE)


def checkpoint_bytes(layout: ModelLayout) -> int:
    """One context checkpoint: the recurrent state and the sliding windows' KV cache (0 when the
    model has neither: llama-server then never makes one)."""
    block, values = KV_BLOCK
    state = sum(layer.recurrent_state for layer in layout.layers_kv)
    state += sum(-(-layer.kv_values * layer.window // values) * block
                 for layer in layout.layers_kv if layer.window)
    return state + CHECKPOINT_PAD if state else 0


def checkpoints_for(layout: ModelLayout) -> int:
    """``--ctx-checkpoints``: as many as ``CHECKPOINTS_BUDGET`` holds, between 4 and 32."""
    size = checkpoint_bytes(layout)
    if not size:
        return CHECKPOINTS_MAX
    return max(CHECKPOINTS_MIN, min(CHECKPOINTS_MAX, CHECKPOINTS_BUDGET // size))


def cache_entry_bytes(layout: ModelLayout, context: int, checkpoints: int) -> int:
    """One prompt of the whole context in the prompt cache: its KV cache and recurrent state, the
    cells' positions, and the slot's checkpoints (measured: 873.24 MiB for 47701 tokens and 3
    checkpoints, 48 bytes per token above the KV cache)."""
    return layout.kv_bytes(context) + context * CACHE_ENTRY_TOKEN_BYTES + checkpoints * checkpoint_bytes(layout)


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
    cache_ram: int = 0
    """The prompt cache's limit (``--cache-ram``, 0: off)."""
    checkpoints: int = CHECKPOINTS_MAX
    """Context checkpoints per slot (``--ctx-checkpoints``)."""
    commit_available: int | None = None
    """The commit limit minus what is committed now; None when unknown or not enforced."""
    commit_growth: str = "unknown"
    commit_available_max: int | None = None
    """``commit_available`` once custom page files have grown to their largest size."""
    commit_counts_vram: bool = False
    """Windows commits what a process allocates on the graphics card."""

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

    @property
    def ram_headroom_without_cache(self) -> int:
        """The headroom before the prompt cache takes what is left (the cache is sized on it)."""
        return self.ram_headroom + self.ram.get("prompt_cache", 0)

    @property
    def ram_private(self) -> int:
        """What llama-server allocates in RAM (the mapped weights are not part of it)."""
        return sum(self.ram.get(part, 0) for part in PRIVATE_RAM_PARTS)

    @property
    def ram_private_at_load(self) -> int:
        """The same right after loading, before checkpoints and prompt cache grow."""
        return self.ram_private - sum(self.ram.get(part, 0) for part in GROWING_RAM_PARTS)

    @property
    def commit_parts(self) -> dict[str, int]:
        """What llama-server commits: its VRAM on Windows (the driver's overhead is not the
        process's), the RAM it allocates and the engine's reservations."""
        vram = self.vram_needed - self.vram.get("driver", 0) if self.commit_counts_vram else 0
        return {"vram": vram, "ram": self.ram_private, "engine": ENGINE_COMMIT - ENGINE_RAM}

    @property
    def commit_needed(self) -> int:
        return sum(self.commit_parts.values())

    @property
    def commit_at_load(self) -> int:
        return self.commit_needed - (self.ram_private - self.ram_private_at_load)

    @property
    def fits_commit(self) -> bool:
        return self.commit_available is None or self.commit_needed + COMMIT_RESERVE <= self.commit_available

    @property
    def commit_blocked(self) -> bool:
        """Over the limit, and Windows cannot enlarge the page file enough."""
        if self.fits_commit or self.commit_growth in ("system", "unknown"):
            return False
        if self.commit_growth == "limited" and self.commit_available_max is not None:
            return self.commit_needed + COMMIT_RESERVE > self.commit_available_max
        return True


# Mapped weights read a few rows at a time (sparse look-ups): they may stay on the disk.
COLD_RAM_PARTS = ("input_embedding", "lookup_tables")
# Memory llama-server allocates (private, committed); the rest of the RAM estimate is mapped weights.
PRIVATE_RAM_PARTS = ("kv_cache", "buffers", "projector", "projector_compute", "engine", "checkpoints",
                     "prompt_cache")
# Empty after loading, they grow with use up to the counted size.
GROWING_RAM_PARTS = ("checkpoints", "prompt_cache")


def vram_budget(hardware: HardwareProfile) -> int:
    """What the estimate (driver overhead included) may reach: the free VRAM at start minus the
    desktop margin. When the free VRAM is unknown, ``VRAM_IN_USE_UNKNOWN`` is assumed in use."""
    budget = 0
    for gpu in hardware.gpus:
        free = gpu.total_bytes - VRAM_IN_USE_UNKNOWN if gpu.free_bytes is None else gpu.free_bytes
        budget += max(0, min(free, gpu.total_bytes) - DESKTOP_MARGIN)
    return budget


def ram_reserve(hardware: HardwareProfile) -> int:
    return max(RAM_RESERVE_MIN, int(hardware.ram_total * RAM_RESERVE_SHARE))


def _commit(hardware: HardwareProfile) -> dict[str, Any]:
    commit = hardware.commit
    if commit is None:
        return {}
    available_max = commit.limit_max - commit.used if commit.limit_max is not None else None
    return {"commit_available": commit.limit - commit.used, "commit_growth": commit.growth,
            "commit_available_max": available_max, "commit_counts_vram": hardware.system == "windows"}


def prompt_cache_size(est: Estimate, entry: int) -> int:
    """``--cache-ram`` for an estimate counted without the cache: the RAM left above the reserve
    (and the commit left above its reserve), minus one whole-context entry that llama-server
    allocates before trimming, at most 8 GiB, in steps of 256 MiB. 0 when the limit would not
    hold one such entry: llama-server would keep it anyway, beyond the limit."""
    room = est.ram_headroom
    if est.commit_available is not None:
        room = min(room, est.commit_available - COMMIT_RESERVE - est.commit_needed)
    size = min(CACHE_RAM_MAX, room - entry) // CACHE_RAM_STEP * CACHE_RAM_STEP
    return size if size >= max(entry, CACHE_RAM_STEP) else 0


def estimate(layout: ModelLayout, hardware: HardwareProfile, context: int, *, n_cpu_moe: int = 0,
             gpu_layers: int | None = None, ubatch: int = UBATCH, projector_bytes: int = 0,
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
            "compute": compute_buffer(layout, context, ubatch),
            "projector": 0 if projector_in_ram else projector_bytes,
            "projector_compute": 0 if projector_in_ram else projector_compute(projector_bytes),
            "driver": DRIVER_OVERHEAD * len(hardware.gpus),
        }
    projector_ram = projector_in_ram or not vram
    ram = {
        "experts": sum(size for index, size in enumerate(layout.expert_bytes) if not expert_on_gpu[index]),
        "input_embedding": layout.input_bytes,
        "lookup_tables": layout.cpu_only_bytes,
        "dense": sum(layout.dense_bytes[index] for index in cpu_range),
        "output": 0 if full else layout.output_bytes,
        "kv_cache": layout.kv_bytes(context, cpu_range),
        # Without a GPU the whole compute buffer is in RAM.
        "buffers": host_buffers(layout, context, ubatch) + (0 if vram else compute_buffer(layout, context, ubatch)),
        "projector": projector_bytes if projector_ram else 0,
        "projector_compute": projector_compute(projector_bytes) if projector_ram else 0,
        "engine": ENGINE_RAM,
    }
    checkpoints = checkpoints_for(layout)
    ram["checkpoints"] = checkpoints * checkpoint_bytes(layout)
    ram["prompt_cache"] = 0
    available = hardware.ram_available if hardware.ram_available is not None else hardware.ram_total
    base = Estimate(context, ubatch, on_gpu, cpu_moe, vram, ram, budget, ram_reserve(hardware), available,
                    bool(projector_in_ram and vram and projector_bytes), 0, checkpoints, **_commit(hardware))
    entry = cache_entry_bytes(layout, context, checkpoints)
    cache = prompt_cache_size(base, entry)
    if not cache:
        return base
    return replace(base, ram={**ram, "prompt_cache": cache + entry}, cache_ram=cache)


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
            "cache_ram": est.cache_ram, "checkpoints": est.checkpoints,
            "vram": {"parts": dict(est.vram), "needed": est.vram_needed, "budget": est.vram_budget},
            "ram": {"parts": dict(est.ram), "needed": est.ram_needed, "resident": est.ram_resident,
                    "cold": est.ram_cold, "private": est.ram_private, "reserve": est.ram_reserve,
                    "available": est.ram_available},
            "commit": None if est.commit_available is None else {
                "parts": est.commit_parts, "needed": est.commit_needed, "reserve": COMMIT_RESERVE,
                "available": est.commit_available, "available_max": est.commit_available_max,
                "growth": est.commit_growth},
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
        # One more than the layers puts the output on the GPU as well. llama.cpp counts the MTP
        # head's layers among the offloadable ones ("offloaded 42/42 layers" for 40 loaded
        # layers, the MTP layer and the output). A partial offload puts the last ``gpu_layers``
        # loaded layers on the GPU, or one fewer if the engine counts the MTP layer: never more.
        n_gpu_layers=layout.block_count + layout.skipped_layers + 1 if full else est.gpu_layers,
        n_cpu_moe=est.n_cpu_moe if layout.is_moe and est.gpu_layers else None, threads=threads,
        override_tensor=tuple(f"{re.escape(name)}=CPU" for name in layout.cpu_only_tensors),
        mmproj=projector, alias=alias, cache_type="q8_0", flash_attn="on",
        ubatch_size=est.ubatch, batch_size=max(DEFAULT_BATCH, est.ubatch),
        mmproj_offload=not est.projector_in_ram, fit="off", cache_ram_mib=est.cache_ram // MIB,
        ctx_checkpoints=est.checkpoints)


def _place(layout: ModelLayout, hardware: HardwareProfile, context: int, ubatch: int,
           projector_bytes: int) -> tuple[Estimate, bool, bool]:
    """The best split for one micro-batch: ``(estimate, partial, projector moved to RAM)``."""
    chosen, partial = _choose(layout, hardware, context, ubatch, projector_bytes, False)
    if projector_bytes and (partial or chosen.context < context or chosen.n_cpu_moe):
        # Tight VRAM: the projector in RAM may leave room for more experts or more context.
        alt, alt_partial = _choose(layout, hardware, context, ubatch, projector_bytes, True)
        if (alt.fits_ram or not chosen.fits_ram) and _roomier(alt, alt_partial, chosen, partial):
            return alt, alt_partial, True
    return chosen, partial, False


def _big_ubatch_pays(big: tuple[Estimate, bool, bool], small: tuple[Estimate, bool, bool]) -> bool:
    """1024 instead of 512: same context, no partial offload, the projector where it was, the
    RAM check still passed, and at most ``BIG_UBATCH_MAX_EXPERT_LAYERS`` expert layers more in RAM."""
    (big_est, big_partial, big_moved), (small_est, small_partial, small_moved) = big, small
    if big_partial or small_partial or big_est.context != small_est.context:
        return False
    if (big_moved and not small_moved) or (small_est.fits_ram and not big_est.fits_ram):
        return False
    if big_est.commit_blocked and not small_est.commit_blocked:
        return False
    return big_est.n_cpu_moe - small_est.n_cpu_moe <= BIG_UBATCH_MAX_EXPERT_LAYERS


def plan_launch(layout: ModelLayout, model_path: Path, hardware: HardwareProfile,
                requested_context: int | None = None, *, ubatch: int | None = None,
                projector: Path | None = None, projector_bytes: int | None = None,
                alias: str | None = None) -> LoadPlan:
    """The launch parameters, the memory estimates and the reasons, or «do not start».

    ``ubatch`` None lets the plan choose between 512 and 1024 (never 2048: not measured)."""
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
        placed = _place(layout, hardware, context, ubatch or UBATCH, projector_bytes)
        if ubatch is None:
            big = _place(layout, hardware, context, BIG_UBATCH, projector_bytes)
            if _big_ubatch_pays(big, placed):
                placed = big
        chosen, partial, moved = placed
        if moved:
            warnings.append(PlanNote("projector_in_ram", {"bytes": projector_bytes}))
        if partial:
            warnings.append(PlanNote("partial_offload", {"gpu_layers": chosen.gpu_layers,
                                                         "layers": layout.block_count}))
    else:
        chosen = estimate(layout, hardware, context, gpu_layers=0, ubatch=ubatch or UBATCH,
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
        alternatives.extend(_alternatives(layout, hardware, chosen, deficit, chosen.ubatch, projector_bytes))
    elif chosen.ram_headroom_without_cache < RAM_TIGHT:
        warnings.append(PlanNote("ram_tight", {"headroom": chosen.ram_headroom_without_cache}))
    if not blockers and not chosen.fits_commit and chosen.commit_available is not None:
        values: dict[str, int | str] = {
            "needed": chosen.commit_needed + COMMIT_RESERVE, "available": chosen.commit_available,
            "missing": chosen.commit_needed + COMMIT_RESERVE - chosen.commit_available}
        if chosen.commit_blocked:
            blockers.append(PlanNote("commit_insufficient", values))
            alternatives.extend(_commit_alternatives(layout, hardware, chosen, projector_bytes))
        elif chosen.commit_growth == "unknown":
            warnings.append(PlanNote("commit_over_limit", values))
        else:
            warnings.append(PlanNote("commit_page_file_grows", values))
    if not blockers and chosen.cache_ram < CACHE_RAM_MAX:
        warnings.append(PlanNote("prompt_cache_reduced", {"cache_ram": chosen.cache_ram,
                                                          "default": CACHE_RAM_MAX}))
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


def _commit_alternatives(layout: ModelLayout, hardware: HardwareProfile, chosen: Estimate,
                         projector_bytes: int) -> list[PlanNote]:
    """What lets llama-server's reservations fit the commit limit."""
    found: list[PlanNote] = []
    missing = chosen.commit_needed + COMMIT_RESERVE - (chosen.commit_available or 0)
    # Custom page files may already grow up to their largest size: beyond that is what lacks.
    beyond = missing if chosen.commit_available_max is None else (
        chosen.commit_needed + COMMIT_RESERVE - chosen.commit_available_max)
    for step in (step for step in CONTEXT_STEPS if MIN_AGENT_CONTEXT <= step < chosen.context):
        in_ram = chosen.projector_in_ram
        candidate = (_fit_full(layout, hardware, step, chosen.ubatch, projector_bytes, in_ram)
                     or _fit_partial(layout, hardware, step, chosen.ubatch, projector_bytes, in_ram))
        if candidate.fits_ram and not candidate.commit_blocked:
            found.append(PlanNote("reduce_context", {"context": step}))
            break
    found.append(PlanNote("page_file_larger", {"size": max(beyond, 0)}))
    found.append(PlanNote("free_commit", {"free": missing}))
    return found


def plan_for_model(headers: Sequence[GgufHeader], model_path: Path, hardware: HardwareProfile,
                   requested_context: int | None = None, **options: Any) -> LoadPlan:
    """Convenience: ``headers`` are all pieces of the model, ``model_path`` the first piece."""
    return plan_launch(layout_from_headers(headers), model_path, hardware, requested_context, **options)


def with_overrides(plan: LoadPlan, layout: ModelLayout, hardware: HardwareProfile, *,
                   n_cpu_moe: int | None = None, ubatch: int | None = None,
                   projector_in_ram: bool | None = None) -> tuple[Estimate, ModelLaunch]:
    """Re-estimate a plan with another expert split, micro-batch or projector place (used by Kira
    Tune and the measurement bench)."""
    est = plan.estimate
    projector_bytes = est.vram.get("projector", 0) or est.ram.get("projector", 0)
    new = estimate(layout, hardware, est.context,
                   n_cpu_moe=est.n_cpu_moe if n_cpu_moe is None else n_cpu_moe,
                   gpu_layers=None if est.gpu_layers == layout.block_count else est.gpu_layers,
                   ubatch=est.ubatch if ubatch is None else ubatch, projector_bytes=projector_bytes,
                   projector_in_ram=est.projector_in_ram if projector_in_ram is None else projector_in_ram)
    return new, make_launch(layout, plan.launch.model, new, hardware, projector=plan.launch.mmproj,
                            alias=plan.launch.alias)
