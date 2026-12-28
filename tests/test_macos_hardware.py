"""macOS hardware detection with synthetic devices and an optional native smoke test."""

import ctypes
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from kira.domain import macos_hardware
from kira.local_engine import hardware, machine, ollama_models
from kira.service import server
from kira.ui import provider_choice


GIB = 1024**3


def test_sysctl_reads_physical_memory_and_cpu_count(monkeypatch):
    values = {b"hw.memsize": (24 * GIB, 8), b"hw.physicalcpu": (10, 4)}

    def sysctl(name, buffer, length, new, size):
        assert new is None and size == 0
        if name not in values:
            return -1
        value, width = values[name]
        ctypes.cast(length, ctypes.POINTER(ctypes.c_size_t))[0] = width
        buffer.raw = value.to_bytes(width, sys.byteorder, signed=True)
        return 0

    monkeypatch.setattr(ctypes, "CDLL", lambda name: SimpleNamespace(sysctlbyname=sysctl))
    assert macos_hardware.ram_total_bytes() == 24 * GIB
    assert macos_hardware.physical_cores() == 10
    values[b"hw.memsize"] = (8, 4)
    assert macos_hardware.ram_total_bytes() is None
    values[b"hw.memsize"] = (-1, 8)
    assert macos_hardware.ram_total_bytes() is None
    values.clear()
    assert macos_hardware.ram_total_bytes() is None


def test_only_top_level_graphics_models_are_kept(monkeypatch):
    entries = [
        {"sppci_device_type": "spdisplays_gpu", "sppci_model": "Apple M3 Pro",
         "spdisplays_ndrvs": [{"_name": "Personal display", "spdisplays_serial_number": "private"}]},
        {"sppci_device_type": "spdisplays_gpu", "_name": "Virtual GPU"},
        {"_name": "Unidentified monitor"},
        {"sppci_device_type": "display", "sppci_model": "External screen"},
        {"sppci_model": "line\nbreak"}, {"sppci_model": " "}, None,
    ]

    def run(command, **kw):
        assert command == ["/usr/sbin/system_profiler", "-json", "-detailLevel", "mini", "SPDisplaysDataType"]
        assert kw["timeout"] == 0.75 and not kw.get("shell")
        assert kw["stderr"] == subprocess.DEVNULL and kw["stdin"] == subprocess.DEVNULL
        assert set(kw["env"]) == {"PATH", "LC_ALL"}
        return subprocess.CompletedProcess(command, 0, json.dumps({"SPDisplaysDataType": entries}))

    monkeypatch.setattr(subprocess, "run", run)
    assert macos_hardware.gpu_names(0.75) == ("Apple M3 Pro", "Virtual GPU")


@pytest.mark.parametrize("failure", ["timeout", "missing", "status", "malformed", "none"])
def test_unavailable_graphics_stays_unknown(monkeypatch, failure):
    def run(command, **kw):
        assert kw["timeout"] <= 2
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 2)
        if failure == "missing":
            raise FileNotFoundError(command[0])
        if failure == "status":
            return subprocess.CompletedProcess(command, 1, '{"SPDisplaysDataType":[{"sppci_model":"GPU"}]}')
        return subprocess.CompletedProcess(command, 0, b"{" if failure == "malformed" else b"{}")

    monkeypatch.setattr(subprocess, "run", run)
    assert macos_hardware.gpu_names(5) == ()


@pytest.mark.parametrize("total,models", [(16 * GIB, ("Apple M4",)), (8 * GIB, ()), (None, ("Virtual GPU",))])
def test_macos_probes_keep_partial_readings_without_enabling_local(monkeypatch, total, models):
    def forbidden(*args, **kwargs):
        pytest.fail("A non-macOS hardware or engine probe was called")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(macos_hardware, "ram_total_bytes", lambda: total)
    monkeypatch.setattr(macos_hardware, "physical_cores", lambda: 2)
    monkeypatch.setattr(macos_hardware, "gpu_names", lambda timeout=2: models)
    monkeypatch.setattr(machine, "windows_adapter_memory", forbidden)
    monkeypatch.setattr(machine, "_windows_physical_cores", forbidden)
    monkeypatch.setattr(machine, "nvidia_memory", forbidden)
    monkeypatch.setattr(machine, "_read_text", forbidden)
    monkeypatch.setattr(hardware, "_nvidia_smi", forbidden)
    monkeypatch.setattr(hardware, "probe_gpus", forbidden)
    monkeypatch.setattr(hardware, "choose_variant", forbidden)
    monkeypatch.setattr(ollama_models, "list_models", lambda: ["local-model"])
    monkeypatch.setattr(provider_choice, "ollama_program", lambda: True)
    monkeypatch.setattr(provider_choice, "codex_program", lambda: False)
    monkeypatch.setattr(provider_choice, "claude_code_program", lambda: False)
    monkeypatch.setattr(server, "probe_sandbox", lambda: {})

    profile = machine.probe_machine()
    assert profile.ram_total == (total or 0) and profile.ram_available is None
    assert profile.system == "darwin" and profile.gpus == ()
    choice = provider_choice.probe_machine()
    assert choice.ram == total and choice.gpu_name == (models[0] if models else None)
    assert choice.gpu_memory is None
    assert choice.local_accelerator is None and choice.local_download is None
    assert "kira_local" not in {row["id"] for row in provider_choice.recommend(choice)}
    resources = server.Service._resources()
    assert resources["memory"] == {"total_bytes": total, "available_bytes": None,
                                   "source": "sysctl hw.memsize"}
    assert resources["gpus"] == [
        {"name": name, "memory_total_bytes": None, "memory_used_bytes": None,
         "utilization_percent": None, "source": "system_profiler"} for name in models
    ]


@pytest.mark.skipif(sys.platform != "darwin", reason="Requires native macOS hardware APIs")
def test_macos_real_hardware_or_guest():
    total = macos_hardware.ram_total_bytes()
    assert total is not None and total > 0
    profile = machine.probe_machine()
    assert profile.ram_total == total and not profile.gpus
    resources = server.Service._resources()
    assert resources["memory"]["total_bytes"] == total
    # A guest may have no reported display adapter.
    for gpu in resources["gpus"]:
        assert gpu["name"] and gpu["memory_total_bytes"] is None
