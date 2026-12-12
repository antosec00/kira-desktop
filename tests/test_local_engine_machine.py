"""Kira Tune reads tensor sizes from GGUF headers and profiles the machine without slow probes."""

import os
import struct

from local_engine_samples import IQ2_S, Q8_0
import pytest

from kira.local_engine import machine
from kira.local_engine.gguf import TensorInfo, read_header
from kira.local_engine.machine import GIB, MIB, DiskInfo, GpuMemory, HardwareProfile


# -- the header ------------------------------------------------------------------------------
def test_tensor_sizes_follow_ggml_block_sizes(tmp_path):
    assert TensorInfo("a", (2048, 512, 256), IQ2_S).nbytes == 2048 * 512 * 256 // 256 * 82
    assert TensorInfo("b", (128, 160_003_584), Q8_0).nbytes == 21_760_487_424  # the owner's ngram table
    assert TensorInfo("c", (10,), 999).nbytes == 40 and not TensorInfo("c", (10,), 999).known_type
    body = b"GGUF" + struct.pack("<IQQ", 3, 1, 0)
    name = b"blk.0.ffn_up_exps.weight"
    body += struct.pack("<Q", len(name)) + name + struct.pack("<I", 3) + struct.pack("<QQQ", 2048, 512, 8)
    body += struct.pack("<IQ", IQ2_S, 0)
    path = tmp_path / "m.gguf"
    path.write_bytes(body)
    (tensor,) = read_header(path).tensors
    assert tensor.dims == (2048, 512, 8) and tensor.nbytes == 2048 * 512 * 8 // 256 * 82


# -- the hardware profile ------------------------------------------------------------------------
def test_nvidia_smi_memory_lines_are_parsed():
    text = "NVIDIA GeForce RTX 3060, 12288, 11200\nBroken line\nNVIDIA T4, 15360, [N/A]\n"
    gpus = machine.parse_nvidia_smi(text)
    assert gpus[0] == GpuMemory("NVIDIA GeForce RTX 3060", "nvidia", 12288 * MIB, 11200 * MIB, "nvidia-smi")
    assert gpus[1].free_bytes is None and len(gpus) == 2


def test_nvidia_memory_runs_one_query(monkeypatch):
    calls = []

    class Result:
        returncode = 0
        stdout = "NVIDIA GeForce RTX 3060, 12288, 1024\n"

    monkeypatch.setattr(machine, "_nvidia_smi", lambda: "nvidia-smi")
    monkeypatch.setattr(machine.subprocess, "run", lambda command, **_: calls.append(command) or Result())
    (gpu,) = machine.nvidia_memory()
    assert gpu.free_bytes == 1024 * MIB and len(calls) == 1
    assert calls[0][1] == "--query-gpu=name,memory.total,memory.free"


def test_ram_and_cores_from_linux_files():
    assert machine.parse_meminfo("MemTotal: 41943040 kB\nMemFree: 1 kB\nMemAvailable: 20971520 kB\n") == (
        40 * GIB, 20 * GIB)
    assert machine.parse_meminfo("MemTotal: 1024 kB\n") == (1024 * 1024, None)
    cpuinfo = "".join(f"processor: {cpu}\nphysical id: 0\ncore id: {cpu % 8}\n\n" for cpu in range(16))
    assert machine.parse_cpuinfo_cores(cpuinfo) == 8
    assert machine.parse_cpuinfo_cores("processor: 0\n") is None


def test_paging_files_say_whether_windows_can_raise_the_commit_limit():
    assert machine.parse_paging_files(["?:\\pagefile.sys"]) == ("system", None)
    assert machine.parse_paging_files(["C:\\pagefile.sys 0 0"]) == ("system", None)
    assert machine.parse_paging_files(["C:\\pagefile.sys"]) == ("system", None)
    assert machine.parse_paging_files(["C:\\pagefile.sys 2048 4096", "D:\\pagefile.sys 1024 1024"]) == (
        "limited", 5120 * MIB)
    assert machine.parse_paging_files([]) == ("none", None) == machine.parse_paging_files([""])
    assert machine.parse_paging_files(["C:\\pagefile.sys big small"]) == ("unknown", None)


def test_commit_limit_on_linux_only_when_it_is_enforced():
    meminfo = "MemTotal: 16777216 kB\nCommitLimit: 10485760 kB\nCommitted_AS: 4194304 kB\n"
    assert machine.parse_commit_meminfo(meminfo, "0\n") is None  # heuristic overcommit: no limit
    assert machine.parse_commit_meminfo(meminfo, "2\n") == machine.CommitInfo(10 * GIB, 4 * GIB, "none")
    assert machine.parse_commit_meminfo("MemTotal: 1 kB\n", "2") is None
    profile = HardwareProfile("windows", (), 16 * GIB, commit=machine.CommitInfo(18 * GIB, 7 * GIB, "system"))
    assert profile.summary()["commit"] == {"limit": 18 * GIB, "used": 7 * GIB, "growth": "system", "limit_max": None}
    assert profile.fingerprint() == HardwareProfile("windows", (), 16 * GIB).fingerprint()


def test_amd_vram_from_sysfs(tmp_path):
    device = tmp_path / "card1" / "device"
    device.mkdir(parents=True)
    (device / "mem_info_vram_total").write_text(str(8 * GIB))
    (device / "mem_info_vram_used").write_text(str(1 * GIB))
    (device / "vendor").write_text("0x1002\n")
    small = tmp_path / "card0" / "device"
    small.mkdir(parents=True)
    (small / "mem_info_vram_total").write_text(str(512 * MIB))
    (gpu,) = machine.linux_drm_memory(tmp_path)
    assert (gpu.vendor, gpu.total_bytes, gpu.free_bytes) == ("amd", 8 * GIB, 7 * GIB)


@pytest.mark.skipif(not hasattr(os, "major"), reason="POSIX device numbers")
def test_disk_kind_from_sysfs(tmp_path):
    target = tmp_path / "models"
    target.mkdir()
    dev = os.stat(target).st_dev
    disk = tmp_path / "sys" / "devices" / "sda"
    (disk / "sda1").mkdir(parents=True)
    (disk / "sda1" / "partition").write_text("1")
    (disk / "queue").mkdir()
    (disk / "queue" / "rotational").write_text("0\n")
    link = tmp_path / "sys" / "dev" / "block" / f"{os.major(dev)}:{os.minor(dev)}"
    link.parent.mkdir(parents=True)
    link.symlink_to(disk / "sda1")
    assert machine._linux_disk(target, tmp_path / "sys") == DiskInfo("ssd", None)
    (disk / "queue" / "rotational").write_text("1\n")
    assert machine._linux_disk(target, tmp_path / "sys").kind == "hdd"
    assert machine._linux_disk(target, tmp_path / "nothing") == DiskInfo()


def test_profile_filters_gpus_per_archive_and_has_a_stable_fingerprint():
    nvidia = GpuMemory("RTX 3060", "nvidia", 12 * GIB, 11 * GIB)
    amd = GpuMemory("Radeon", "amd", 8 * GIB)
    profile = HardwareProfile("windows", (nvidia, amd), 40 * GIB, 20 * GIB, 8, 16)
    assert profile.for_accelerator("cuda").gpus == (nvidia,)
    assert profile.for_accelerator("vulkan").gpus == (nvidia, amd)
    assert profile.for_accelerator("cpu").gpus == ()
    busier = HardwareProfile("windows", (GpuMemory("RTX 3060", "nvidia", 12 * GIB, 2 * GIB), amd),
                             40 * GIB, 5 * GIB, 8, 16)
    assert profile.fingerprint() == busier.fingerprint()
    assert profile.fingerprint() != profile.for_accelerator("cuda").fingerprint()


def test_probe_machine_never_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(machine, "probe_gpu_memory", lambda timeout=5.0: ())
    profile = machine.probe_machine(tmp_path)
    assert profile.ram_total > 0 and profile.logical_cores
    assert profile.disk.kind in ("ssd", "hdd", "unknown")
