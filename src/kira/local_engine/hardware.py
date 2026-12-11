"""Which llama.cpp archive fits this computer: CUDA, Vulkan or CPU.

CUDA when an NVIDIA card has a driver recent enough for the pinned CUDA build (Windows
only: the Linux CUDA archives are not offered), Vulkan on other GPUs, CPU as the last
resort. The probe only runs ``nvidia-smi`` and looks for the Vulkan loader.
"""

from __future__ import annotations

from dataclasses import dataclass
import glob
import os
from pathlib import Path
import platform
import subprocess
import sys

from kira.local_engine import LocalEngineError
from kira.local_engine.builds import CUDA_MIN_DRIVER, VARIANTS, Variant


@dataclass(frozen=True)
class GpuProbe:
    nvidia_gpus: tuple[str, ...] = ()
    nvidia_driver: str | None = None
    vulkan: bool = False


def current_system() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def _x64() -> bool:
    return platform.machine().lower() in ("x86_64", "amd64")


def _nvidia_smi() -> str | None:
    """The absolute path of nvidia-smi, never one in the current folder.

    ``shutil.which`` on Windows looks in the current folder first, and a relative PATH
    entry means the current folder anywhere: a program planted there would run. Windows
    drivers install nvidia-smi in System32, which is looked at first.
    """
    if sys.platform == "win32":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        candidate = Path(root if Path(root).is_absolute() else r"C:\Windows") / "System32" / "nvidia-smi.exe"
        if candidate.is_file():
            return str(candidate)
    name = "nvidia-smi.exe" if sys.platform == "win32" else "nvidia-smi"
    try:
        current = Path.cwd().resolve()
    except OSError:
        current = None
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry)
        if not entry or not folder.is_absolute():
            continue
        try:
            if current is not None and folder.resolve() == current:
                continue
            candidate = folder / name
            if candidate.is_file() and (sys.platform == "win32" or os.access(candidate, os.X_OK)):
                return str(candidate)
        except OSError:
            continue
    return None


#: Where Linux distributions install shared libraries; LD_LIBRARY_PATH adds its absolute folders.
_LIBRARY_GLOBS = ("/usr/lib/*/libvulkan.so.1", "/lib/*/libvulkan.so.1", "/usr/lib64/libvulkan.so.1",
                  "/usr/lib/libvulkan.so.1", "/usr/local/lib/libvulkan.so.1")


def _vulkan_library() -> bool:
    """Whether the Vulkan loader is installed, by its file alone.

    ``ctypes.util.find_library`` falls back to running ``gcc`` or ``ld`` from PATH, and a
    relative PATH entry would make that a program in the current folder: nothing runs here.
    """
    folders = [Path(entry) for entry in os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep)
               if entry and Path(entry).is_absolute()]
    try:
        if any((folder / "libvulkan.so.1").is_file() for folder in folders):
            return True
        return any(Path(match).is_file() for pattern in _LIBRARY_GLOBS for match in glob.glob(pattern))
    except OSError:
        return False


def _vulkan_loader() -> bool:
    if sys.platform == "win32":
        return (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "vulkan-1.dll").is_file()
    if not _vulkan_library():
        return False
    # A render node means a GPU driver is loaded; without one only a software device exists.
    return any(Path("/dev/dri").glob("renderD*"))


def probe_gpus(timeout: float = 5.0) -> GpuProbe:
    gpus: list[str] = []
    driver: str | None = None
    binary = _nvidia_smi()
    if binary:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = subprocess.run([binary, "--query-gpu=name,driver_version", "--format=csv,noheader"],
                                    capture_output=True, text=True, timeout=timeout, check=False,
                                    creationflags=flags)
            if result.returncode == 0:
                for line in result.stdout.splitlines():
                    if "," in line:
                        name, version = (part.strip() for part in line.rsplit(",", 1))
                        gpus.append(name)
                        driver = driver or version
        except (OSError, subprocess.SubprocessError):
            pass
    return GpuProbe(tuple(gpus), driver, _vulkan_loader())


def _driver_version(text: str | None) -> tuple[int, int] | None:
    try:
        major, minor = (text or "").split(".")[:2]
        return int(major), int(minor)
    except ValueError:
        return None


def cuda_driver_ok(system: str, driver: str | None) -> bool:
    version = _driver_version(driver)
    minimum = CUDA_MIN_DRIVER.get(system)
    return bool(version and minimum and version >= minimum)


def choose_variant(probe: GpuProbe, system: str | None = None, *, x64: bool | None = None) -> Variant:
    """The archive for this computer; the reason is in ``Variant.accelerator``."""
    system = system or current_system()
    if not (_x64() if x64 is None else x64) or system not in ("windows", "linux"):
        raise LocalEngineError("LOCAL_ENGINE_UNSUPPORTED",
                               "Kira Local runs on 64-bit x86 Windows and Linux computers")
    candidates = {variant.accelerator: variant for variant in VARIANTS.values() if variant.system == system}
    if probe.nvidia_gpus and cuda_driver_ok(system, probe.nvidia_driver) and "cuda" in candidates:
        return candidates["cuda"]
    if (probe.vulkan or probe.nvidia_gpus) and "vulkan" in candidates:
        return candidates["vulkan"]
    return candidates["cpu"]
