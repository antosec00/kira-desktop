"""The first start's advice: pure rules, a local read-only check, and every provider shown."""

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from kira.domain.providers import PROVIDERS
from kira.local_engine import hardware
from kira.ui import provider_choice
from kira.ui.provider_choice import GIB, Machine, find_program, recommend


def ids(machine: Machine) -> list[str]:
    return [row["id"] for row in recommend(machine)]


def actions(machine: Machine) -> dict[str, str]:
    return {row["id"]: row["action"] for row in recommend(machine)}


# -- the rules, one test per case of the brief ---------------------------------------------------
def test_nvidia_with_ollama_models_recommends_kira_local_ollama_and_kira_cloud():
    machine = Machine(gpu_name="NVIDIA GeForce RTX 3060", gpu_memory=12 * GIB, ram=40 * GIB,
                      local_accelerator="cuda", local_download=768_794_900, ollama_installed=True,
                      ollama_models=3, codex=True, claude_code=True)
    assert ids(machine) == ["kira_local", "ollama", "kira_cloud"]
    assert set(actions(machine).values()) == {"enable"}


def test_nvidia_without_ollama_offers_the_download_and_no_kira_local():
    machine = Machine(local_accelerator="cuda", ram=32 * GIB, ollama_installed=False, ollama_models=0)
    assert actions(machine) == {"ollama": "download", "kira_cloud": "enable", "openai_chatgpt": "enable"}
    assert ids(machine) == ["ollama", "kira_cloud", "openai_chatgpt"]
    machine = Machine(local_accelerator="cuda", ram=32 * GIB, ollama_models=0, codex=True)
    assert ids(machine) == ["ollama", "kira_cloud", "codex"]


def test_amd_or_intel_with_vulkan_follows_kira_locals_own_engine_choice():
    # Kira Local would run its Vulkan engine on this computer: it is recommended.
    machine = Machine(local_accelerator="vulkan", ollama_installed=True, ollama_models=2)
    assert ids(machine) == ["kira_local", "ollama", "kira_cloud"]


def test_no_graphics_card_with_ollama_models_skips_kira_local():
    machine = Machine(local_accelerator="cpu", ram=16 * GIB, ollama_installed=True, ollama_models=2,
                      claude_code=True)
    assert ids(machine) == ["ollama", "kira_cloud", "claude_code"]


def test_modest_computer_without_ollama():
    plain = Machine(local_accelerator="cpu", ram=8 * GIB)
    assert ids(plain) == ["kira_cloud", "openai_chatgpt"]
    both = Machine(local_accelerator="cpu", ram=8 * GIB, codex=True, claude_code=True)
    assert ids(both) == ["kira_cloud", "codex", "claude_code"]
    # 16 GB of memory suit local models even without a graphics card.
    roomy = Machine(local_accelerator="cpu", ram=16 * GIB)
    assert actions(roomy)["ollama"] == "download"


def test_installed_ollama_without_models_is_still_recommended():
    machine = Machine(local_accelerator="cpu", ram=8 * GIB, ollama_installed=True, ollama_models=0)
    assert actions(machine)["ollama"] == "enable"
    assert "kira_local" not in ids(machine)


def test_a_failed_check_falls_back_to_kira_cloud_and_chatgpt():
    assert ids(Machine()) == ["kira_cloud", "openai_chatgpt"]


def test_never_more_than_three_and_kira_cloud_always():
    for gpu in (None, "cuda", "vulkan", "cpu"):
        for models in (None, 0, 1):
            for codex in (False, True):
                for claude in (False, True):
                    machine = Machine(local_accelerator=gpu, ollama_installed=models is not None,
                                      ollama_models=models, codex=codex, claude_code=claude, ram=32 * GIB)
                    chosen = ids(machine)
                    assert "kira_cloud" in chosen and 2 <= len(chosen) <= 3
                    assert len(set(chosen)) == len(chosen)


# -- finding programs without running them -------------------------------------------------------
def test_programs_in_the_current_folder_or_relative_path_entries_are_ignored(tmp_path, monkeypatch):
    planted = tmp_path / "here"
    planted.mkdir()
    for name in ("codex", "nvidia-smi"):
        target = planted / name
        target.write_text("#!/bin/sh\necho planted\n")
        target.chmod(target.stat().st_mode | stat.S_IXUSR)
    monkeypatch.chdir(planted)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "here", str(planted), "/nonexistent"]))
    assert not find_program(("codex",))
    assert hardware._nvidia_smi() is None
    elsewhere = tmp_path / "bin"
    elsewhere.mkdir()
    (elsewhere / "codex").write_text("")
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(elsewhere)]))
    assert find_program(("codex",))


def test_nvidia_smi_is_used_by_absolute_path_with_a_time_limit_and_no_shell(tmp_path, monkeypatch):
    folder = tmp_path / "drivers"
    folder.mkdir()
    binary = folder / "nvidia-smi"
    binary.write_text("")
    binary.chmod(0o700)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.chdir(tmp_path)
    calls = []

    def run(command, **options):
        calls.append((command, options))
        return subprocess.CompletedProcess(command, 0, "NVIDIA RTX, 555.10\n", "")

    monkeypatch.setattr(hardware.subprocess, "run", run)
    probe = hardware.probe_gpus(timeout=2.0)
    assert probe.nvidia_gpus == ("NVIDIA RTX",)
    command, options = calls[0]
    assert command[0] == str(binary) and os.path.isabs(command[0])
    assert options["timeout"] == 2.0 and not options.get("shell")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX profile layout")
def test_the_check_reads_only_and_contacts_nothing(tmp_path, monkeypatch):
    """The whole check, with sockets and process starts forbidden apart from nvidia-smi."""
    import socket

    def no_network(*_args, **_kwargs):
        raise AssertionError("the first-start check must not use the network")

    started = []

    def run(command, **options):
        started.append(command[0])
        raise FileNotFoundError(command[0])

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(hardware.subprocess, "run", run)
    from kira.local_engine import machine as machine_module
    monkeypatch.setattr(machine_module.subprocess, "run", run)
    models = tmp_path / "ollama"
    manifest = models / "manifests" / "registry.ollama.ai" / "library" / "qwen3" / "8b"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}")
    monkeypatch.setenv("OLLAMA_MODELS", str(models))
    before = sorted(path for path in tmp_path.rglob("*"))
    machine = provider_choice.probe_machine(timeout=1.0)
    assert machine.ollama_models == 1 and machine.ollama_installed
    assert sorted(path for path in tmp_path.rglob("*")) == before
    assert all(os.path.basename(name).startswith("nvidia-smi") for name in started)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX program layout")
def test_the_check_reports_the_card_nvidia_smi_describes(tmp_path, monkeypatch):
    """The strip shows the real card: name and memory come from the one program the check runs."""
    import subprocess

    binary = tmp_path / "bin" / "nvidia-smi"
    binary.parent.mkdir()
    binary.write_text("")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(binary.parent))
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "none"))

    def run(command, **options):
        assert command[0] == str(binary) and not options.get("shell")
        query = command[1]
        if "memory" in query:
            text = "NVIDIA GeForce RTX 3060, 12288, 9000\n"
        else:
            text = "NVIDIA GeForce RTX 3060, 610.88\n"
        return subprocess.CompletedProcess(command, 0, text, "")

    monkeypatch.setattr(hardware.subprocess, "run", run)
    from kira.local_engine import machine as machine_module
    monkeypatch.setattr(machine_module.subprocess, "run", run)
    machine = provider_choice.probe_machine(timeout=1.0)
    assert machine.gpu_name == "NVIDIA GeForce RTX 3060"
    assert machine.gpu_memory == 12 * 1024 ** 3


def test_every_provider_appears_once_in_the_window(qtbot):
    from PySide6.QtCore import QObject, Signal

    class Workspace(QObject):
        providersChanged = Signal()
        enabledBackends = ["kira_cloud"]
        kiraCloudAccount = type("Account", (), {"connected": False})()

        def _backend_label_for(self, name):
            return name

        def isProviderEnabled(self, name):
            return name in self.enabledBackends

    workspace = Workspace()
    choice = provider_choice.ProviderChoice(workspace, probe=lambda: Machine(), limit_ms=2000)
    assert choice.recommended == []
    assert choice.machine["gpu"] == "Controllo il computer…"
    assert len(choice.others) == len(PROVIDERS)
    choice.check()
    qtbot.waitUntil(lambda: not choice.checking, timeout=3000)
    shown = [row["id"] for row in choice.recommended] + [row["id"] for row in choice.others]
    assert sorted(shown) == sorted(PROVIDERS)
    assert choice.machine == {"gpu": "Non rilevata", "ram": "Non rilevata", "ollama": "Non rilevata"}
    assert next(row for row in choice.recommended if row["id"] == "kira_cloud")["on"] is True
    # Kira Cloud asks for access: «Inizia» opens Models on it.
    assert choice.setupTarget() == "kira_cloud"


def test_a_slow_check_gives_up_and_the_window_stays_usable(qtbot):
    import threading

    from PySide6.QtCore import QObject, Signal

    class Workspace(QObject):
        providersChanged = Signal()
        enabledBackends: list[str] = []

        def _backend_label_for(self, name):
            return name

        def isProviderEnabled(self, name):
            return False

    release = threading.Event()

    def slow():
        release.wait(5)
        return Machine(gpu_name="late", local_accelerator="cuda", ollama_models=3, ollama_installed=True)

    choice = provider_choice.ProviderChoice(Workspace(), probe=slow, limit_ms=100)
    choice.check()
    assert choice.checking
    qtbot.waitUntil(lambda: not choice.checking, timeout=2000)
    assert choice.machine["gpu"] == "Non rilevata" and choice.machine["ollama"] == "Non rilevata"
    assert [row["id"] for row in choice.recommended] == ["kira_cloud", "openai_chatgpt"]
    release.set()
    qtbot.wait(100)
    # The late answer does not change what is shown.
    assert choice.machine["gpu"] == "Non rilevata"


def test_kira_local_card_states_the_real_engine_size():
    from kira.local_engine.builds import VARIANTS

    size = VARIANTS["windows-cuda-12.4-x64"].download_bytes
    assert provider_choice._size(size) == f"{round(size / 1_000_000)} MB"
    assert provider_choice._size(1_500_000_000) == "1.5 GB"


def test_ollama_download_opens_only_the_official_page():
    assert provider_choice.OLLAMA_DOWNLOAD_URL == "https://ollama.com/download"
    source = Path(provider_choice.__file__).read_text()
    assert source.count("browser.open(") == 1 and "allow_http=False" in source


@pytest.mark.skipif(sys.platform == "win32", reason="Linux library layout")
def test_the_vulkan_check_runs_no_program(tmp_path, monkeypatch):
    """find_library would run gcc or ld from PATH; the check only looks for the loader file."""
    started = []
    monkeypatch.setattr(hardware.subprocess, "Popen", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(hardware.subprocess, "run", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(hardware, "_LIBRARY_GLOBS", ())
    monkeypatch.setenv("LD_LIBRARY_PATH", os.pathsep.join(("relative", str(tmp_path))))
    (tmp_path.parent / "relative").mkdir(exist_ok=True)
    monkeypatch.chdir(tmp_path.parent)
    (tmp_path.parent / "relative" / "libvulkan.so.1").write_text("")
    assert not hardware._vulkan_library()
    (tmp_path / "libvulkan.so.1").write_text("")
    assert hardware._vulkan_library()
    assert started == []
