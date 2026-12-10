"""The llama.cpp build pinned for this version of Kira, with each archive's size and SHA-256.

Build ``b13120`` of ``ggml-org/llama.cpp`` supports the ``qwen4exp`` architecture
(``LLM_ARCH_QWEN4EXP`` in ``src/llama-arch.cpp`` of that tag), reads ``LLAMA_API_KEY``
from the environment and has ``--no-webui``, ``--n-cpu-moe`` and ``--override-tensor``.
Sizes and digests come from the ``digest`` field of the release assets in GitHub's API.
To move to another build, update every entry together and re-check those points.
"""

from __future__ import annotations

from dataclasses import dataclass

from kira.local_engine import LocalEngineError

LLAMA_CPP_BUILD = "b13120"
_RELEASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_CPP_BUILD}/"

# The CUDA 12.4 archives need a driver of the CUDA 12.4 generation or later.
CUDA_MIN_DRIVER = {"windows": (551, 61), "linux": (550, 54)}


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int
    sha256: str

    @property
    def kind(self) -> str:
        return "zip" if self.name.endswith(".zip") else "tar.gz"


@dataclass(frozen=True)
class Variant:
    id: str
    system: str
    """``windows`` or ``linux``."""
    accelerator: str
    """``cuda``, ``vulkan`` or ``cpu``."""
    assets: tuple[Asset, ...]
    build: str = LLAMA_CPP_BUILD

    @property
    def server_name(self) -> str:
        return "llama-server.exe" if self.system == "windows" else "llama-server"

    @property
    def download_bytes(self) -> int:
        return sum(asset.size for asset in self.assets)

    @property
    def folder(self) -> str:
        """The engine folder name, with build and variant."""
        return f"{self.build}-{self.id}"


def _asset(name: str, size: int, sha256: str) -> Asset:
    return Asset(name, _RELEASE + name, size, sha256)


VARIANTS: dict[str, Variant] = {variant.id: variant for variant in (
    Variant("windows-cuda-12.4-x64", "windows", "cuda", (
        _asset("llama-b13120-bin-win-cuda-12.4-x64.zip", 377351273,
               "f7cb31c1acf930a3774d76829fb0c37c6584d4124c7f6a1842c43f9e5f938dc5"),
        _asset("cudart-llama-bin-win-cuda-12.4-x64.zip", 391443627,
               "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6"),
    )),
    Variant("windows-vulkan-x64", "windows", "vulkan", (
        _asset("llama-b13120-bin-win-vulkan-x64.zip", 38776796,
               "5f26250fd699571812836d7230e92fab31c9a47821b1140da58b5a1bc031cf35"),
    )),
    Variant("windows-cpu-x64", "windows", "cpu", (
        _asset("llama-b13120-bin-win-cpu-x64.zip", 25667147,
               "febc6824a662e85401940c70e7d9e2b20b083c8cdd200a142310904ba00dea99"),
    )),
    Variant("linux-vulkan-x64", "linux", "vulkan", (
        _asset("llama-b13120-bin-ubuntu-vulkan-x64.tar.gz", 36697944,
               "393760ecf796c9f178fcdfdcf8cfb95e2c56cab34224d698a2472056483ee1c3"),
    )),
    Variant("linux-cpu-x64", "linux", "cpu", (
        _asset("llama-b13120-bin-ubuntu-x64.tar.gz", 23860232,
               "1f64bc5716c1fb243f138c64998e90b842b9245126832e20fec70756b06bb919"),
    )),
)}


def variant(variant_id: str) -> Variant:
    try:
        return VARIANTS[variant_id]
    except KeyError:
        raise LocalEngineError("LOCAL_ENGINE_VARIANT", f"Unknown Kira Local engine variant {variant_id}") from None
