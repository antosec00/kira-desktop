"""What this computer offers to a local model: GPU memory, RAM, commit, cores and the models' disk.

Kira Tune plans with these numbers, so every probe is cheap (one ``nvidia-smi`` query, a
few ``/proc`` and ``/sys`` files, Win32 calls through ``ctypes``; never PowerShell) and
every probe may fail: a value that cannot be read is ``None`` and the plan treats it
prudently. ``probe_gpus()`` and ``choose_variant()`` in ``hardware`` stay the source for
the choice of the llama.cpp archive; this module only measures.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, field, replace
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from kira.local_engine.hardware import _nvidia_smi, current_system

MIB = 1024 * 1024
GIB = 1024 * MIB
# Integrated GPUs report a small carve-out of system RAM: Kira plans them as no GPU.
MIN_DEDICATED_VRAM = 2 * GIB
_WIN_DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"


@dataclass(frozen=True)
class GpuMemory:
    name: str
    vendor: str
    """``nvidia``, ``amd``, ``intel`` or ``other``."""
    total_bytes: int
    free_bytes: int | None = None
    """``None`` when the driver does not tell (most non-NVIDIA cards on Windows)."""
    source: str = ""


@dataclass(frozen=True)
class DiskInfo:
    kind: str = "unknown"
    """``ssd``, ``hdd`` or ``unknown``."""
    bus: str | None = None
    """``nvme``, ``sata``, ``usb``, ``sas``, ``raid`` … when known."""


@dataclass(frozen=True)
class CommitInfo:
    """The system's commit limit: how much memory programs may reserve, RAM plus page file.

    Windows refuses an allocation beyond the limit (or first enlarges a page file it manages).
    It counts there what a process allocates on the graphics card as well, so llama-server
    commits about its VRAM plus its own RAM even when little of it is in RAM.
    """
    limit: int
    used: int
    growth: str = "unknown"
    """``system`` (Windows manages the page file size and may enlarge it), ``limited`` (custom
    page files that may grow up to ``limit_max``), ``none`` (fixed size, or no page file) or
    ``unknown``."""
    limit_max: int | None = None
    """The limit the custom page files may reach (``limited`` only)."""


@dataclass(frozen=True)
class HardwareProfile:
    system: str
    gpus: tuple[GpuMemory, ...] = ()
    ram_total: int = 0
    ram_available: int | None = None
    physical_cores: int | None = None
    logical_cores: int | None = None
    disk: DiskInfo = field(default_factory=DiskInfo)
    commit: CommitInfo | None = None
    """None when the limit is unknown or not enforced (Linux without strict overcommit)."""

    def for_accelerator(self, accelerator: str) -> HardwareProfile:
        """The GPUs the llama.cpp archive will use: NVIDIA for CUDA, all for Vulkan, none for CPU."""
        if accelerator == "cuda":
            gpus = tuple(gpu for gpu in self.gpus if gpu.vendor == "nvidia")
        elif accelerator == "vulkan":
            gpus = self.gpus
        else:
            gpus = ()
        return replace(self, gpus=gpus)

    def fingerprint(self) -> str:
        """Stable across reboots and free-memory changes; changes with a new GPU, RAM or CPU."""
        parts = [self.system, str(round(self.ram_total / GIB)), str(self.physical_cores),
                 str(self.logical_cores)]
        parts += [f"{gpu.vendor}:{gpu.name}:{round(gpu.total_bytes / GIB)}" for gpu in self.gpus]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]

    def summary(self) -> dict[str, Any]:
        return {"system": self.system, "ram_total": self.ram_total, "ram_available": self.ram_available,
                "physical_cores": self.physical_cores, "logical_cores": self.logical_cores,
                "disk": {"kind": self.disk.kind, "bus": self.disk.bus},
                "commit": None if self.commit is None else {
                    "limit": self.commit.limit, "used": self.commit.used, "growth": self.commit.growth,
                    "limit_max": self.commit.limit_max},
                "gpus": [{"name": gpu.name, "vendor": gpu.vendor, "total_bytes": gpu.total_bytes,
                          "free_bytes": gpu.free_bytes, "source": gpu.source} for gpu in self.gpus]}


def _vendor(name: str) -> str:
    lower = name.lower()
    if any(word in lower for word in ("nvidia", "geforce", "quadro", "tesla", "rtx")):
        return "nvidia"
    if any(word in lower for word in ("amd", "radeon", "ati ")):
        return "amd"
    if "intel" in lower or "arc" in lower.split():
        return "intel"
    return "other"


# -- GPUs --------------------------------------------------------------------------------
def parse_nvidia_smi(text: str) -> list[GpuMemory]:
    """Lines of ``--query-gpu=name,memory.total,memory.free --format=csv,noheader,nounits`` (MiB)."""
    gpus = []
    for line in text.splitlines():
        parts = [part.strip() for part in line.rsplit(",", 2)]
        if len(parts) != 3:
            continue
        name, total, free = parts
        try:
            total_mib = int(float(total))
        except ValueError:
            continue
        try:
            free_bytes: int | None = int(float(free)) * MIB
        except ValueError:
            free_bytes = None
        if total_mib > 0:
            gpus.append(GpuMemory(name, "nvidia", total_mib * MIB, free_bytes, "nvidia-smi"))
    return gpus


def nvidia_memory(timeout: float = 5.0) -> list[GpuMemory]:
    binary = _nvidia_smi()
    if not binary:
        return []
    try:
        result = subprocess.run([binary, "--query-gpu=name,memory.total,memory.free",
                                 "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                timeout=timeout, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_nvidia_smi(result.stdout) if result.returncode == 0 else []


def _read_int(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def linux_drm_memory(root: Path = Path("/sys/class/drm")) -> list[GpuMemory]:
    """Dedicated memory of amdgpu cards (``mem_info_vram_*``); NVIDIA is read with nvidia-smi."""
    gpus = []
    try:
        cards = sorted(root.glob("card[0-9]*"))
    except OSError:
        return []
    for card in cards:
        device = card / "device"
        total = _read_int(device / "mem_info_vram_total")
        if not total or total < MIN_DEDICATED_VRAM:
            continue
        used = _read_int(device / "mem_info_vram_used")
        vendor = {"0x1002": "amd", "0x8086": "intel", "0x10de": "nvidia"}.get(
            (_read_text(device / "vendor") or "").strip(), "other")
        gpus.append(GpuMemory(card.name, vendor, total, total - used if used is not None else None, "sysfs"))
    return gpus


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text()
    except OSError:
        return None


def windows_adapter_memory() -> list[GpuMemory]:
    """Dedicated memory of display adapters from the registry (no free value)."""
    if sys.platform != "win32":
        return []
    import winreg
    gpus = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _WIN_DISPLAY_CLASS)
    except OSError:
        return []
    with root:
        for index in range(64):
            try:
                sub = winreg.EnumKey(root, index)
            except OSError:
                break
            if not sub.isdigit():
                continue
            try:
                with winreg.OpenKey(root, sub) as key:
                    name = str(winreg.QueryValueEx(key, "DriverDesc")[0])
                    size = winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0]
            except OSError:
                continue
            if isinstance(size, bytes):
                size = int.from_bytes(size[:8], "little")
            if isinstance(size, int) and size >= MIN_DEDICATED_VRAM:
                gpus.append(GpuMemory(name, _vendor(name), size, None, "registry"))
    return gpus


def probe_gpu_memory(timeout: float = 5.0) -> tuple[GpuMemory, ...]:
    if sys.platform == "darwin":
        # A reported Apple GPU model gives no dedicated VRAM budget for Kira Tune.
        return ()
    nvidia = nvidia_memory(timeout)
    others = linux_drm_memory() if sys.platform.startswith("linux") else windows_adapter_memory()
    if nvidia:
        others = [gpu for gpu in others if gpu.vendor != "nvidia"]
    return tuple(nvidia + others)


# -- RAM -----------------------------------------------------------------------------------
def parse_meminfo(text: str) -> tuple[int, int | None]:
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        fields = rest.split()
        if fields and fields[0].isdigit():
            values[key.strip()] = int(fields[0]) * 1024
    return values.get("MemTotal", 0), values.get("MemAvailable")


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64)]


def probe_ram() -> tuple[int, int | None]:
    """``(total, available)`` in bytes; available is ``None`` when unknown."""
    if sys.platform == "darwin":
        from kira.domain.macos_hardware import ram_total_bytes
        return ram_total_bytes() or 0, None
    try:
        import psutil  # type: ignore[import-not-found]
    except ImportError:
        psutil = None
    if psutil is not None:
        try:
            memory = psutil.virtual_memory()
            return int(memory.total), int(memory.available)
        except Exception:  # noqa: BLE001 - fall back to the platform calls
            pass
    if sys.platform == "win32":
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return int(status.ullTotalPhys), int(status.ullAvailPhys)
        return 0, None
    text = _read_text(Path("/proc/meminfo"))
    return parse_meminfo(text) if text else (0, None)


# -- commit --------------------------------------------------------------------------------
_WIN_MEMORY_MANAGEMENT = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"


def parse_paging_files(entries: list[str]) -> tuple[str, int | None]:
    """``PagingFiles`` of the registry: ``(growth, the page files' largest total size)``.

    ``?:\\pagefile.sys`` (every drive) or a file without sizes or with ``0 0`` is managed by
    Windows, which enlarges it when the commit limit is reached; ``C:\\pagefile.sys 4096 8192``
    is a custom size in MB, which may grow from the first number up to the second. No entry
    means no page file."""
    largest = 0
    custom = False
    for entry in entries:
        fields = entry.split()
        if not fields:
            continue
        if fields[0].startswith("?:") or len(fields) < 3:
            return "system", None
        try:
            initial, maximum = int(fields[1]), int(fields[2])
        except ValueError:
            return "unknown", None
        if initial == 0 and maximum == 0:
            return "system", None
        custom = True
        largest += max(initial, maximum) * MIB
    return ("limited", largest) if custom else ("none", None)


def _windows_paging_files() -> tuple[str, int | None]:
    if sys.platform != "win32":
        return "unknown", None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _WIN_MEMORY_MANAGEMENT) as key:
            value = winreg.QueryValueEx(key, "PagingFiles")[0]
    except OSError:
        return "unknown", None
    if isinstance(value, str):
        value = [value]
    return parse_paging_files([str(item) for item in value]) if isinstance(value, list) else ("unknown", None)


def parse_commit_meminfo(text: str, overcommit: str | None) -> CommitInfo | None:
    """Linux enforces ``CommitLimit`` only in strict overcommit mode (``vm.overcommit_memory = 2``);
    otherwise the limit means nothing and Kira does not check it."""
    if (overcommit or "").strip() != "2":
        return None
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        fields = rest.split()
        if fields and fields[0].isdigit():
            values[key.strip()] = int(fields[0]) * 1024
    if "CommitLimit" not in values or "Committed_AS" not in values:
        return None
    return CommitInfo(values["CommitLimit"], values["Committed_AS"], "none")


def probe_commit(ram_total: int) -> CommitInfo | None:
    """The commit limit and what is committed now; None when unknown or not enforced."""
    try:
        if sys.platform == "win32":
            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return None
            # ullTotalPageFile is the commit limit, ullAvailPageFile what is left of it.
            limit, left = int(status.ullTotalPageFile), int(status.ullAvailPageFile)
            growth, largest = _windows_paging_files()
            limit_max = None
            if growth == "limited" and largest is not None:
                limit_max = max(limit, ram_total + largest)
                growth = "limited" if limit_max > limit else "none"
            return CommitInfo(limit, limit - left, growth, limit_max) if limit > 0 else None
        if sys.platform.startswith("linux"):
            text = _read_text(Path("/proc/meminfo"))
            return parse_commit_meminfo(text, _read_text(Path("/proc/sys/vm/overcommit_memory"))) if text else None
    except (OSError, AttributeError, ValueError):
        return None
    return None


# -- cores ---------------------------------------------------------------------------------
def parse_cpuinfo_cores(text: str) -> int | None:
    """Distinct ``(physical id, core id)`` pairs of ``/proc/cpuinfo``."""
    cores = set()
    package = core = None
    for line in text.splitlines() + [""]:
        key, _, value = line.partition(":")
        key = key.strip()
        if key == "physical id":
            package = value.strip()
        elif key == "core id":
            core = value.strip()
        elif not key:
            if core is not None:
                cores.add((package, core))
            package = core = None
    return len(cores) or None


def _windows_physical_cores() -> int | None:
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    length = ctypes.c_uint32(0)
    relation_processor_core = 0
    kernel32.GetLogicalProcessorInformationEx(relation_processor_core, None, ctypes.byref(length))
    if not length.value:
        return None
    buffer = ctypes.create_string_buffer(length.value)
    if not kernel32.GetLogicalProcessorInformationEx(relation_processor_core, buffer, ctypes.byref(length)):
        return None
    count = offset = 0
    while offset + 8 <= length.value:
        relationship = int.from_bytes(buffer.raw[offset:offset + 4], "little")
        size = int.from_bytes(buffer.raw[offset + 4:offset + 8], "little")
        if size <= 0:
            break
        count += relationship == relation_processor_core
        offset += size
    return count or None


def probe_cores() -> tuple[int | None, int | None]:
    """``(physical, logical)``; physical is ``None`` when unknown."""
    logical = os.cpu_count()
    physical: int | None = None
    try:
        if sys.platform == "win32":
            physical = _windows_physical_cores()
        elif sys.platform == "darwin":
            from kira.domain.macos_hardware import physical_cores
            physical = physical_cores()
        else:
            text = _read_text(Path("/proc/cpuinfo"))
            physical = parse_cpuinfo_cores(text) if text else None
    except (OSError, AttributeError, ValueError):
        physical = None
    if physical and logical and physical > logical:
        physical = logical
    return physical, logical


# -- disk ----------------------------------------------------------------------------------
_WIN_BUS = {1: "scsi", 2: "atapi", 3: "ata", 7: "usb", 8: "raid", 10: "sas", 11: "sata", 12: "sd",
            13: "mmc", 15: "file-backed", 16: "spaces", 17: "nvme"}


def _windows_disk(path: Path) -> DiskInfo:
    from ctypes import wintypes
    drive = Path(os.path.abspath(path)).drive
    if len(drive) != 2 or drive[1] != ":":
        return DiskInfo()  # network shares and odd paths
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                         wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                         wintypes.LPVOID]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    # No access rights are needed to query storage properties; no administrator either.
    handle = kernel32.CreateFileW(f"\\\\.\\{drive}", 0, 3, None, 3, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return DiskInfo()
    ioctl_storage_query_property = 0x2D1400

    def query(property_id: int, size: int) -> bytes | None:
        request = (ctypes.c_uint32 * 3)(property_id, 0, 0)
        out = ctypes.create_string_buffer(size)
        returned = wintypes.DWORD(0)
        ok = kernel32.DeviceIoControl(handle, ioctl_storage_query_property, request, ctypes.sizeof(request),
                                      out, size, ctypes.byref(returned), None)
        return out.raw[:returned.value] if ok else None

    try:
        seek = query(7, 12)  # StorageDeviceSeekPenaltyProperty → DEVICE_SEEK_PENALTY_DESCRIPTOR
        device = query(0, 1024)  # StorageDeviceProperty → STORAGE_DEVICE_DESCRIPTOR
    finally:
        kernel32.CloseHandle(handle)
    kind = "unknown"
    if seek and len(seek) >= 9:
        kind = "hdd" if seek[8] else "ssd"
    bus = None
    if device and len(device) >= 32:
        bus = _WIN_BUS.get(int.from_bytes(device[28:32], "little"))
    if bus == "nvme":
        kind = "ssd"
    return DiskInfo(kind, bus)


def _linux_disk(path: Path, sys_root: Path = Path("/sys")) -> DiskInfo:
    try:
        dev = os.stat(path).st_dev
    except OSError:
        return DiskInfo()
    node = sys_root / "dev" / "block" / f"{os.major(dev)}:{os.minor(dev)}"
    try:
        device = node.resolve(strict=True)
    except OSError:
        return DiskInfo()  # 9p (WSL drives), overlay, network file systems
    if (device / "partition").exists():
        device = device.parent
    rotational = _read_int(device / "queue" / "rotational")
    name = device.name
    bus = "nvme" if name.startswith("nvme") else ("mmc" if name.startswith("mmcblk") else None)
    if name.startswith(("dm-", "md", "loop", "zram")):
        return DiskInfo("unknown", bus)
    kind = {0: "ssd", 1: "hdd"}.get(rotational, "unknown") if rotational is not None else "unknown"
    return DiskInfo(kind, bus)


def probe_disk(path: Path | None) -> DiskInfo:
    if path is None:
        return DiskInfo()
    try:
        if sys.platform == "win32":
            return _windows_disk(path)
        if sys.platform.startswith("linux"):
            return _linux_disk(path)
    except (OSError, AttributeError, ValueError):
        pass
    return DiskInfo()


def probe_machine(models_path: Path | None = None, *, timeout: float = 5.0) -> HardwareProfile:
    """Everything Kira Tune needs, in well under a second on a normal computer."""
    total, available = probe_ram()
    physical, logical = probe_cores()
    return HardwareProfile(system=current_system(), gpus=probe_gpu_memory(timeout), ram_total=total,
                           ram_available=available, physical_cores=physical, logical_cores=logical,
                           disk=probe_disk(models_path), commit=probe_commit(total))
