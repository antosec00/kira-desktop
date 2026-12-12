"""Kira Local supervises llama-server: private key, loopback port, health wait, bounded log, clean stop."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import httpx
import pytest

from kira.local_engine import LocalEngineError
from kira.local_engine.supervisor import LlamaServer, ModelLaunch, build_command, server_environment

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process supervision")

FAKE = Path(__file__).parent / "fixtures" / "fake_llama_server.py"
SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture
def engine(tmp_path):
    server = tmp_path / "engine" / "llama-server"
    server.parent.mkdir()
    server.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{FAKE}" "$@"\n')
    server.chmod(0o755)
    model = tmp_path / "model-00001-of-00002.gguf"
    model.write_bytes(b"GGUF")
    return server, model


@pytest.fixture
def fake_env(monkeypatch):
    def configure(**values):
        for key, value in values.items():
            monkeypatch.setenv(f"FAKE_LLAMA_{key.upper()}", str(value))
    return configure


def _alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state not in ("Z", "X")


def _supervisor(engine, tmp_path, **options) -> LlamaServer:
    server, model = engine
    launch = options.pop("launch", ModelLaunch(model, ctx_size=8192, n_gpu_layers=99, n_cpu_moe=4, threads=2,
                                               override_tensor=("per_layer_token_embd=CPU",), alias="kira-local"))
    return LlamaServer(server, launch, log_path=tmp_path / "state" / "llama-server.log", poll_interval=0.05,
                       **options)


def test_command_line_is_local_only_and_never_carries_the_key(tmp_path):
    launch = ModelLaunch(tmp_path / "m.gguf", ctx_size=65536, n_gpu_layers="all", n_cpu_moe=2, threads=8,
                         override_tensor=("per_layer_token_embd=CPU", "ffn_up_exps=CPU"),
                         mmproj=tmp_path / "mmproj.gguf")
    command = build_command(tmp_path / "llama-server", launch, 41234)
    text = " ".join(command)
    for expected in ("--host 127.0.0.1", "--port 41234", "--no-webui", "--jinja", "--ctx-size 65536",
                     "--n-gpu-layers all", "--n-cpu-moe 2", "--threads 8", "--cache-type-k q8_0",
                     "--cache-type-v q8_0", "--flash-attn on", "--parallel 1",
                     "--override-tensor per_layer_token_embd=CPU,ffn_up_exps=CPU", "--mmproj"):
        assert expected in text
    assert "--api-key" not in text and "--slot-save-path" not in text
    # llama.cpp's own --fit is on by default in b13120: Kira turns it off so its plan is what runs.
    assert "--fit off" in text and "--ubatch-size" not in text and "--no-mmproj-offload" not in text
    tuned = build_command(tmp_path / "llama-server", ModelLaunch(
        tmp_path / "m.gguf", ubatch_size=1024, batch_size=2048, mmproj=tmp_path / "p.gguf",
        mmproj_offload=False), 1)
    assert "--ubatch-size 1024 --batch-size 2048" in " ".join(tuned) and tuned[-1] == "--no-mmproj-offload"
    # The plan always passes the prompt cache and the checkpoints; -1 (no limit) is never sent.
    memory = " ".join(build_command(tmp_path / "s", ModelLaunch(tmp_path / "m", cache_ram_mib=0, ctx_checkpoints=16), 1))
    assert "--cache-ram 0 --ctx-checkpoints 16" in memory
    with pytest.raises(ValueError):
        build_command(tmp_path / "s", ModelLaunch(tmp_path / "m", cache_ram_mib=-1), 1)
    with pytest.raises(ValueError):
        build_command(tmp_path / "s", ModelLaunch(tmp_path / "m", extra=("--cache-ram", "-1")), 1)
    with pytest.raises(ValueError):
        build_command(tmp_path / "s", ModelLaunch(tmp_path / "m", extra=("--fit", "on")), 1)
    with pytest.raises(ValueError):
        build_command(tmp_path / "s", ModelLaunch(tmp_path / "m", extra=("--slot-save-path=/tmp",)), 1)
    with pytest.raises(ValueError):
        build_command(tmp_path / "s", ModelLaunch(tmp_path / "m", n_gpu_layers="many"), 1)


def test_environment_drops_inherited_llama_settings():
    env = server_environment("secret", {"PATH": "/bin", "LLAMA_ARG_HOST": "0.0.0.0",
                                        "LLAMA_ARG_SLOT_SAVE_PATH": "/tmp", "llama_api_key": "old"})
    assert env == {"PATH": "/bin", "LLAMA_API_KEY": "secret"}


async def test_start_waits_for_health_reads_props_and_stops_gently(engine, tmp_path, fake_env, monkeypatch):
    record = tmp_path / "record.json"
    fake_env(load_seconds=0.4, record=record)
    monkeypatch.setenv("LLAMA_ARG_HOST", "0.0.0.0")
    supervisor = _supervisor(engine, tmp_path)
    started = time.monotonic()
    await supervisor.start()
    try:
        assert time.monotonic() - started >= 0.35
        assert supervisor.running and supervisor.n_ctx == 8192
        assert supervisor.base_url.startswith("http://127.0.0.1:")
        key = supervisor.api_key
        assert len(key) >= 32 and key not in repr(supervisor)
        details = json.loads(record.read_text())
        assert details["llama_env"] == ["LLAMA_API_KEY"] and details["unknown"] == []
        assert key not in " ".join(details["argv"])
        assert key.encode() not in Path(f"/proc/{details['pid']}/cmdline").read_bytes()
        async with httpx.AsyncClient(base_url=supervisor.base_url, trust_env=False) as client:
            answer = await client.post("/v1/chat/completions", headers={"Authorization": f"Bearer {key}"},
                                       json={"messages": [{"role": "user", "content": "ciao"}]})
            assert answer.json()["choices"][0]["message"]["content"] == "ok: ciao"
            assert (await client.post("/v1/chat/completions", json={})).status_code == 401
        pid = details["pid"]
    finally:
        await supervisor.stop()
    assert not supervisor.running and not _alive(pid)
    log = (tmp_path / "state" / "llama-server.log").read_text()
    assert "main: loading model" in log and key not in log
    assert supervisor.port is None


async def test_every_start_gets_a_new_key_and_port(engine, tmp_path):
    first = _supervisor(engine, tmp_path)
    second = _supervisor(engine, tmp_path / "other")
    await first.start()
    await second.start()
    try:
        assert first.api_key != second.api_key and first.port != second.port
    finally:
        await first.stop()
        await second.stop()


async def test_a_crash_while_loading_reports_the_last_log_lines(engine, tmp_path, fake_env):
    fake_env(mode="crash")
    supervisor = _supervisor(engine, tmp_path)
    with pytest.raises(LocalEngineError) as error:
        await supervisor.start()
    assert error.value.code == "LOCAL_ENGINE_START_FAILED"
    assert "exit code 3" in str(error.value) and "synthetic failure" in str(error.value)
    assert not supervisor.running


async def test_a_server_that_never_gets_ready_is_stopped_after_the_timeout(engine, tmp_path, fake_env):
    record = tmp_path / "record.json"
    fake_env(load_seconds="inf", record=record)
    supervisor = _supervisor(engine, tmp_path, startup_timeout=0.5)
    with pytest.raises(LocalEngineError) as error:
        await supervisor.start()
    assert error.value.code == "LOCAL_ENGINE_START_TIMEOUT"
    assert not _alive(json.loads(record.read_text())["pid"])


async def test_a_server_without_key_checks_is_refused(engine, tmp_path, fake_env):
    fake_env(mode="no_auth")
    supervisor = _supervisor(engine, tmp_path)
    with pytest.raises(LocalEngineError) as error:
        await supervisor.start()
    assert "without Kira's key" in str(error.value)
    assert not supervisor.running


async def test_a_taken_port_is_retried_on_another_one(engine, tmp_path, fake_env):
    fake_env(mode="bind_fail", marker=tmp_path / "marker")
    supervisor = _supervisor(engine, tmp_path)
    await supervisor.start()
    try:
        assert supervisor.running and (tmp_path / "marker").exists()
    finally:
        await supervisor.stop()


async def test_stop_forces_a_server_that_ignores_the_polite_signal(engine, tmp_path, fake_env):
    fake_env(mode="ignore_term")
    supervisor = _supervisor(engine, tmp_path, stop_timeout=0.3)
    await supervisor.start()
    pid = supervisor.pid
    started = time.monotonic()
    await supervisor.stop()
    assert time.monotonic() - started >= 0.25
    assert supervisor.process.returncode == -signal.SIGKILL and not _alive(pid)


async def test_log_is_size_limited_and_never_contains_the_key(engine, tmp_path, fake_env):
    fake_env(mode="leak")
    supervisor = _supervisor(engine, tmp_path)
    await supervisor.start()
    key = supervisor.api_key
    await supervisor.stop()
    log = (tmp_path / "state" / "llama-server.log").read_text()
    assert "api key is [redacted]" in log and key not in log
    fake_env(mode="chatty")
    chatty = _supervisor(engine, tmp_path, log_limit=64 * 1024)
    await chatty.start()
    await chatty.stop()
    assert (tmp_path / "state" / "llama-server.log").stat().st_size <= 64 * 1024
    assert (tmp_path / "state" / "llama-server.previous.log").stat().st_size <= 64 * 1024


async def test_idle_interface_never_stops_a_request_in_flight(engine, tmp_path):
    supervisor = _supervisor(engine, tmp_path)
    await supervisor.start()
    try:
        future = time.monotonic() + 1000
        async with supervisor.use():
            assert supervisor.idle_seconds(future) == 0.0
            assert not await supervisor.stop_if_idle(60, now=future)
        assert supervisor.idle_seconds(future) > 900
        assert not await supervisor.stop_if_idle(60)
        assert await supervisor.stop_if_idle(60, now=future)
        assert not supervisor.running
    finally:
        await supervisor.stop()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_PDEATHSIG is Linux only")
def test_llama_server_dies_with_a_crashed_service(engine, tmp_path):
    server, model = engine
    record = tmp_path / "record.json"
    script = (
        "import asyncio, sys\n"
        "from pathlib import Path\n"
        "from kira.local_engine.supervisor import LlamaServer, ModelLaunch\n"
        "async def main():\n"
        f"    s = LlamaServer(Path({str(server)!r}), ModelLaunch(Path({str(model)!r})),\n"
        f"                    log_path=Path({str(tmp_path / 'svc.log')!r}), poll_interval=0.05)\n"
        "    await s.start()\n"
        "    print('ready', flush=True)\n"
        "    await asyncio.sleep(60)\n"
        "asyncio.run(main())\n")
    env = {**os.environ, "PYTHONPATH": str(SRC), "FAKE_LLAMA_RECORD": str(record)}
    service = subprocess.Popen([sys.executable, "-c", script], env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert service.stdout.readline().strip() == "ready"
        pid = json.loads(record.read_text())["pid"]
        assert _alive(pid)
        service.send_signal(signal.SIGKILL)
        service.wait(5)
        deadline = time.monotonic() + 5
        while _alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _alive(pid)
    finally:
        if service.poll() is None:
            service.kill()
            service.wait(5)
