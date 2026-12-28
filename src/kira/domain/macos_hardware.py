"""Local macOS hardware readings, including guests with limited graphics information."""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys


def _sysctl_int(name: bytes, width: int) -> int | None:
    """Read one fixed-width positive integer from the kernel."""
    try:
        query = ctypes.CDLL("/usr/lib/libSystem.B.dylib").sysctlbyname
        query.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                          ctypes.c_void_p, ctypes.c_size_t]
        query.restype = ctypes.c_int
        buffer = ctypes.create_string_buffer(width)
        size = ctypes.c_size_t(width)
        if query(name, buffer, ctypes.byref(size), None, 0) != 0 or size.value != width:
            return None
        value = int.from_bytes(buffer.raw, sys.byteorder, signed=True)
        return value if value > 0 else None
    except (OSError, AttributeError):
        return None


def ram_total_bytes() -> int | None:
    """Physical memory as seen by this OS, including any unified memory."""
    return _sysctl_int(b"hw.memsize", 8)


def physical_cores() -> int | None:
    return _sysctl_int(b"hw.physicalcpu", 4)


def _display_models(data: object) -> tuple[str, ...]:
    """Keep only top-level GPU model names. Attached displays can contain personal details."""
    rows = data.get("SPDisplaysDataType") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return ()
    models = []
    for row in rows[:16]:
        if not isinstance(row, dict):
            continue
        kind = row.get("sppci_device_type")
        if kind is not None and kind != "spdisplays_gpu":
            continue
        model = row.get("sppci_model")
        if not model and kind == "spdisplays_gpu":
            model = row.get("_name")
        if isinstance(model, str) and 0 < len(model) <= 96 and model.isprintable() and model.strip():
            models.append(model.strip())
    return tuple(models)


def gpu_names(timeout: float = 2.0) -> tuple[str, ...]:
    """The reported graphics adapters, without inferring GPU or VRAM from the CPU or RAM."""
    if timeout <= 0:
        return ()
    try:
        result = subprocess.run(
            ["/usr/sbin/system_profiler", "-json", "-detailLevel", "mini", "SPDisplaysDataType"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"},
            timeout=min(2.0, timeout), check=False,
        )
        if result.returncode == 0:
            return _display_models(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        pass
    return ()
