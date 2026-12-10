"""Read the header of a GGUF file (metadata and tensor list), never the tensor data.

GGUF files are untrusted input: every count and length is bounded, and the reader stops
after a fixed number of header bytes. Large arrays (the tokenizer vocabulary) are skipped
and only their length is kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import struct
from typing import Any, BinaryIO

from kira.local_engine import LocalEngineError

GGUF_MAGIC = b"GGUF"
MAX_HEADER_BYTES = 256 * 1024 * 1024
MAX_KV_COUNT = 1_000_000
MAX_TENSOR_COUNT = 1_000_000
MAX_STRING_BYTES = 64 * 1024 * 1024
MAX_DIMS = 8
# Arrays up to this length are kept as Python lists; longer ones only report their length.
KEEP_ARRAY_ITEMS = 64

_SCALARS: dict[int, tuple[str, int]] = {
    0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2), 4: ("<I", 4), 5: ("<i", 4),
    6: ("<f", 4), 7: ("<?", 1), 10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8),
}
_STRING = 8
_ARRAY = 9


@dataclass(frozen=True)
class ArrayInfo:
    """An array value too long to keep: its element type and length."""
    item_type: int
    length: int


# ggml tensor types: (bytes per block, elements per block). Names follow ggml.h.
GGML_TYPE_SIZES: dict[int, tuple[int, int]] = {
    0: (4, 1),       # F32
    1: (2, 1),       # F16
    2: (18, 32),     # Q4_0
    3: (20, 32),     # Q4_1
    6: (22, 32),     # Q5_0
    7: (24, 32),     # Q5_1
    8: (34, 32),     # Q8_0
    9: (36, 32),     # Q8_1
    10: (84, 256),   # Q2_K
    11: (110, 256),  # Q3_K
    12: (144, 256),  # Q4_K
    13: (176, 256),  # Q5_K
    14: (210, 256),  # Q6_K
    15: (292, 256),  # Q8_K
    16: (66, 256),   # IQ2_XXS
    17: (74, 256),   # IQ2_XS
    18: (98, 256),   # IQ3_XXS
    19: (50, 256),   # IQ1_S
    20: (18, 32),    # IQ4_NL
    21: (110, 256),  # IQ3_S
    22: (82, 256),   # IQ2_S
    23: (136, 256),  # IQ4_XS
    24: (1, 1),      # I8
    25: (2, 1),      # I16
    26: (4, 1),      # I32
    27: (8, 1),      # I64
    28: (8, 1),      # F64
    29: (56, 256),   # IQ1_M
    30: (2, 1),      # BF16
    34: (54, 256),   # TQ1_0
    35: (66, 256),   # TQ2_0
    39: (17, 32),    # MXFP4
}
# An unknown type is counted as F32: too much rather than too little.
_UNKNOWN_TYPE_SIZE = (4, 1)


@dataclass(frozen=True)
class TensorInfo:
    name: str
    dims: tuple[int, ...]
    ggml_type: int

    @property
    def n_elements(self) -> int:
        count = 1
        for dim in self.dims:
            count *= dim
        return count

    @property
    def known_type(self) -> bool:
        return self.ggml_type in GGML_TYPE_SIZES

    @property
    def nbytes(self) -> int:
        """Size of the tensor data, from its type and shape (rounded up to whole blocks)."""
        block_bytes, block_elements = GGML_TYPE_SIZES.get(self.ggml_type, _UNKNOWN_TYPE_SIZE)
        return -(-self.n_elements // block_elements) * block_bytes


@dataclass
class GgufHeader:
    version: int
    tensor_count: int
    metadata: dict[str, Any]
    tensors: list[TensorInfo] = field(default_factory=list)
    header_bytes: int = 0

    @property
    def architecture(self) -> str | None:
        value = self.metadata.get("general.architecture")
        return value if isinstance(value, str) else None

    def arch_value(self, key: str) -> Any:
        arch = self.architecture
        return self.metadata.get(f"{arch}.{key}") if arch else None

    def _int(self, key: str) -> int | None:
        value = self.metadata.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def _arch_int(self, key: str) -> int | None:
        value = self.arch_value(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def name(self) -> str | None:
        value = self.metadata.get("general.name")
        return value if isinstance(value, str) else None

    @property
    def split_count(self) -> int:
        """Number of pieces of a split model; 1 for a single file."""
        return self._int("split.count") or 1

    @property
    def split_no(self) -> int:
        """Zero-based index of this piece (llama.cpp's ``split.no``)."""
        return self._int("split.no") or 0

    @property
    def context_length(self) -> int | None:
        return self._arch_int("context_length")

    @property
    def block_count(self) -> int | None:
        return self._arch_int("block_count")

    @property
    def expert_count(self) -> int | None:
        return self._arch_int("expert_count")

    @property
    def expert_used_count(self) -> int | None:
        return self._arch_int("expert_used_count")

    @property
    def nextn_predict_layers(self) -> int | None:
        return self._arch_int("nextn_predict_layers")

    @property
    def file_type(self) -> int | None:
        return self._int("general.file_type")

    def summary(self) -> dict[str, Any]:
        """The values Kira Local plans with, JSON-ready."""
        return {"architecture": self.architecture, "name": self.name, "split_count": self.split_count,
                "split_no": self.split_no, "context_length": self.context_length,
                "block_count": self.block_count, "expert_count": self.expert_count,
                "expert_used_count": self.expert_used_count,
                "nextn_predict_layers": self.nextn_predict_layers, "file_type": self.file_type,
                "tensor_count": self.tensor_count}


class _Reader:
    def __init__(self, stream: BinaryIO, limit: int):
        self.stream = stream
        self.limit = limit
        self.offset = 0

    def read(self, size: int) -> bytes:
        if size < 0 or self.offset + size > self.limit:
            raise LocalEngineError("GGUF_HEADER_TOO_LARGE", "The GGUF header is larger than Kira reads")
        data = self.stream.read(size)
        if len(data) != size:
            raise LocalEngineError("GGUF_TRUNCATED", "The GGUF file ends inside its header")
        self.offset += size
        return data

    def skip(self, size: int) -> None:
        # Reading in bounded chunks works on pipes and keeps the byte limit exact.
        while size > 0:
            step = min(size, 1024 * 1024)
            self.read(step)
            size -= step

    def scalar(self, fmt: str, size: int) -> Any:
        return struct.unpack(fmt, self.read(size))[0]

    def u32(self) -> int:
        return int(self.scalar("<I", 4))

    def u64(self) -> int:
        return int(self.scalar("<Q", 8))

    def string(self) -> str:
        length = self.u64()
        if length > MAX_STRING_BYTES:
            raise LocalEngineError("GGUF_INVALID", "A GGUF string is implausibly long")
        return self.read(length).decode("utf-8", errors="replace")

    def skip_string(self) -> None:
        length = self.u64()
        if length > MAX_STRING_BYTES:
            raise LocalEngineError("GGUF_INVALID", "A GGUF string is implausibly long")
        self.skip(length)

    def value(self, value_type: int, depth: int = 0) -> Any:
        if value_type in _SCALARS:
            fmt, size = _SCALARS[value_type]
            return self.scalar(fmt, size)
        if value_type == _STRING:
            return self.string()
        if value_type == _ARRAY:
            if depth > 2:
                raise LocalEngineError("GGUF_INVALID", "GGUF arrays are nested too deeply")
            item_type = self.u32()
            length = self.u64()
            if length > MAX_HEADER_BYTES:
                raise LocalEngineError("GGUF_INVALID", "A GGUF array is implausibly long")
            if length <= KEEP_ARRAY_ITEMS:
                return [self.value(item_type, depth + 1) for _ in range(length)]
            if item_type in _SCALARS:
                self.skip(_SCALARS[item_type][1] * length)
            elif item_type == _STRING:
                for _ in range(length):
                    self.skip_string()
            else:
                for _ in range(length):
                    self.value(item_type, depth + 1)
            return ArrayInfo(item_type, length)
        raise LocalEngineError("GGUF_INVALID", f"Unknown GGUF value type {value_type}")


def read_header_stream(stream: BinaryIO, *, with_tensors: bool = True,
                       limit: int = MAX_HEADER_BYTES) -> GgufHeader:
    reader = _Reader(stream, limit)
    if reader.read(4) != GGUF_MAGIC:
        raise LocalEngineError("GGUF_INVALID", "The file is not a GGUF model")
    version = reader.u32()
    if version not in (2, 3):
        raise LocalEngineError("GGUF_UNSUPPORTED", f"GGUF version {version} is not supported")
    tensor_count = reader.u64()
    kv_count = reader.u64()
    if tensor_count > MAX_TENSOR_COUNT or kv_count > MAX_KV_COUNT:
        raise LocalEngineError("GGUF_INVALID", "The GGUF header declares implausible counts")
    metadata: dict[str, Any] = {}
    for _ in range(kv_count):
        key = reader.string()
        metadata[key] = reader.value(reader.u32())
    tensors: list[TensorInfo] = []
    if with_tensors:
        for _ in range(tensor_count):
            name = reader.string()
            n_dims = reader.u32()
            if n_dims > MAX_DIMS:
                raise LocalEngineError("GGUF_INVALID", "A GGUF tensor has too many dimensions")
            dims = tuple(reader.u64() for _ in range(n_dims))
            ggml_type = reader.u32()
            reader.u64()  # data offset
            tensors.append(TensorInfo(name, dims, ggml_type))
    return GgufHeader(version, tensor_count, metadata, tensors, reader.offset)


def read_header(path: Path | str, *, with_tensors: bool = True) -> GgufHeader:
    """Read only the header of ``path`` (a few MB at most for real models)."""
    try:
        with open(path, "rb", buffering=1024 * 1024) as stream:
            return read_header_stream(stream, with_tensors=with_tensors)
    except OSError as exc:
        raise LocalEngineError("GGUF_UNREADABLE", f"Cannot read the model file: {exc.strerror or exc}") from exc
