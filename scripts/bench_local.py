#!/usr/bin/env python3
"""Measurement bench for a local model server, with requests shaped like Kira's.

Two kinds of server:

* ``--server ollama``: Ollama's native API (``/api/chat``, ``/api/ps``, ``/api/show``),
  the one Kira uses today;
* ``--server openai``: any OpenAI-compatible server (``/v1/chat/completions`` with
  streaming, ``/v1/models``), such as llama-server;
* ``--server kira-local``: Kira Local as the app runs it, from an Ollama model name: the
  pinned llama.cpp engine (installed in the Kira profile when missing, with its progress),
  the model linked with hard links, Kira Tune's load plan for ``--num-ctx`` (with manual
  overrides: ``--n-cpu-moe``, ``--ubatch-size``, ``--projector``, ``--threads``), then
  llama-server started on 127.0.0.1 with a new key, measured in OpenAI mode and stopped.
  The report adds the plan's estimates next to what llama-server logged (compute buffer,
  KV cache, layers and experts on the GPU, MTP head) and the measured VRAM and RAM peaks.
  ``--plan-only`` prints the plan, and whether it may start, without starting anything.
  See ``bench_kira_local.py``.

For every request it records the time to the first token, the prompt reading and the
writing speed (from the server's own counters when it reports them), the model load
time, the total time, the peak of GPU memory (``nvidia-smi``) and the RAM of the server
processes and of the whole system, sampled while the request runs.

Scenarios (``--scenarios``, comma separated):

* ``short``: a short message and a short answer;
* ``kira_tool``: Kira's real system instructions and tool definitions, captured from this
  copy of the app (a disposable Kira service with a stand-in model, nothing leaves the
  computer), and a request that needs a tool: share of valid tool calls over ``--reps``;
* ``long``: long prompts (``--long-sizes`` tokens, approximate) to measure reading;
* ``prefix_cache``: two requests with the same Kira prefix: what the server cache saves;
* ``agentic``: three short tool loops on a test project (read a file, search the files,
  edit a file), executed with Kira's own file tools in a temporary folder;
* ``cold_load`` (Ollama only, not in the default set): unload the model, then time a load.

Only the standard library is needed for the measurements; the Kira scenarios also import
this copy's ``src/kira`` (and httpx), which the app's own Python environment provides.

Results: a JSON report (``--output``, default ``build/bench-local/``) and a Markdown table
next to it. ``--compare A.json B.json`` compares two reports (for example Ollama against
llama-server) and ``--preflight`` checks the probes and the Kira request without
contacting any model server.

From WSL, with Ollama listening on Windows: run the app's Windows Python (WSL cannot
reach Windows' 127.0.0.1 in NAT mode) through WSL interoperability, with Windows paths::

    PY="/mnt/c/Users/<user>/AppData/Local/Programs/Kira Desktop/venv/Scripts/python.exe"
    OUT=build/bench-local; mkdir -p "$OUT"     # any folder; Windows reads it via \\wsl.localhost
    "$PY" -B "$(wslpath -w scripts/bench_local.py)" --preflight
    "$PY" -B "$(wslpath -w scripts/bench_local.py)" --server ollama --model qwen4-35b-iq2s \\
        --output "$(wslpath -wa "$OUT")\\ollama-64k.json"

``--preflight`` starts a disposable Kira service in the temporary folder and reads the
GPU and RAM probes once; it never contacts a model server.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import ctypes
import hashlib
import io
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

Json = dict[str, Any]
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
DEFAULT_MODEL = "qwen4-35b-iq2s"
DEFAULT_URLS = {"ollama": "http://127.0.0.1:11434", "openai": "http://127.0.0.1:8080"}
ALL_SCENARIOS = ("short", "kira_tool", "long", "prefix_cache", "agentic", "cold_load")
DEFAULT_SCENARIOS = "short,kira_tool,long,prefix_cache,agentic"
KIRA_SCENARIOS = {"kira_tool", "prefix_cache", "agentic"}
# Recent Ollama versions run models through their own llama-server(.exe) in lib/ollama.
PROCESS_NAMES = {"ollama": "ollama,ollama app,ollama_llama_server,llama-server", "openai": "llama-server",
                 "kira-local": "llama-server"}
MAX_TOKENS = {"short": 512, "kira_tool": 2048, "long": 256, "prefix_cache": 256, "agentic": 2048,
              "cold_load": 16}
CHARS_PER_TOKEN = 3.6  # Italian prose with numbers; the server reports the real count
AGENT_MAX_ROUNDS = 6
MIB = 1024 * 1024

# The test project: invented text only.
PROJECT_CODE = "ORTO-4821"
NOTE_BEFORE = "Stato: versione 1\nAutore: banco di misura\n"
NOTE_AFTER = "Stato: versione 2\nAutore: banco di misura\n"
PROJECT_FILES = {
    "README.md": "# Orto Demo\n\nApp dimostrativa per pianificare un orto sul balcone.\n"
                 f"Codice del progetto: {PROJECT_CODE}.\n\n"
                 + "".join(f"- Funzione {i}: calendario delle semine per la pianta numero {i}.\n"
                           for i in range(30)),
    "src/orto.py": "".join(f"def pianta_{i}(giorni):\n"
                           + ("    # TODO: controllare l'annaffiatura\n" if i % 10 == 3 else "")
                           + f"    return giorni * {i}\n\n" for i in range(30)),
    "docs/guida.md": "Guida dimostrativa.\n" + "Riga di esempio sul terriccio e sui vasi.\n" * 40,
    "note.txt": NOTE_BEFORE,
}
KIRA_TOOL_PROMPT = "Leggi il file README.md del progetto e dimmi qual è il codice del progetto."
AGENT_TASKS = [
    ("read", KIRA_TOOL_PROMPT),
    ("search", "Cerca nei file del progetto i commenti TODO: in quale file si trovano e quanti sono?"),
    ("edit", "Nel file note.txt sostituisci «versione 1» con «versione 2», senza cambiare altro."),
]
PREFIX_QUESTIONS = ("Rispondi in una frase: a cosa serve questo progetto?",
                    "Rispondi in una frase: quali strumenti di Kira puoi usare sui file?")
MISSING_USER_QUERY = "no user query found in messages"


# Small helpers -----------------------------------------------------------------------

def median(values: list[Any]) -> float | None:
    numbers = [v for v in values if isinstance(v, (int, float))]
    return round(statistics.median(numbers), 3) if numbers else None


def peak(values: list[Any], digits: int = 1) -> float | None:
    numbers = [v for v in values if isinstance(v, (int, float))]
    return round(max(numbers), digits) if numbers else None


def ratio(part: float, whole: float) -> float | None:
    return round(100.0 * part / whole, 1) if whole else None


def rate(count: Any, seconds: Any) -> float | None:
    if not isinstance(count, (int, float)) or not isinstance(seconds, (int, float)) or seconds <= 0:
        return None
    return round(count / seconds, 2)


def _ns(value: Any) -> float | None:
    return value / 1e9 if isinstance(value, (int, float)) else None


def _ms(value: Any) -> float | None:
    return value / 1e3 if isinstance(value, (int, float)) else None


def schema_problem(value: Any, schema: Any, where: str = "arguments") -> str | None:
    """The first way ``value`` breaks a JSON schema (the subset tools use), or None."""
    if not isinstance(schema, dict):
        return None
    for key in ("anyOf", "oneOf"):
        if isinstance(schema.get(key), list):
            if all(schema_problem(value, branch, where) for branch in schema[key]):
                return f"{where}: matches none of {key}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where}: not one of the allowed values"
    if "const" in schema and value != schema["const"]:
        return f"{where}: not the required value"
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds] if kinds else []
    checks = {"string": lambda v: isinstance(v, str),
              "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
              "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
              "boolean": lambda v: isinstance(v, bool), "null": lambda v: v is None,
              "array": lambda v: isinstance(v, list), "object": lambda v: isinstance(v, dict)}
    if kinds and not any(checks.get(kind, lambda v: True)(value) for kind in kinds):
        return f"{where}: expected {'/'.join(map(str, kinds))}"
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        missing = [name for name in schema.get("required") or [] if name not in value]
        if missing:
            return f"{where}: missing {', '.join(missing)}"
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            return f"{where}: unexpected {', '.join(sorted(set(value) - set(properties)))}"
        for name, item in value.items():
            problem = schema_problem(item, properties.get(name), f"{where}.{name}")
            if problem:
                return problem
    if isinstance(value, list):
        if isinstance(schema.get("minItems"), int) and len(value) < schema["minItems"]:
            return f"{where}: too few items"
        for index, item in enumerate(value):
            problem = schema_problem(item, schema.get("items"), f"{where}[{index}]")
            if problem:
                return problem
    return None


def call_problem(name: Any, arguments: Any, tools: list[Json]) -> str | None:
    """Why a tool call would be refused: unknown tool or arguments outside its schema."""
    schema = next((t["function"].get("parameters") for t in tools
                   if t.get("function", {}).get("name") == name), None)
    if schema is None:
        return "unknown tool"
    if not isinstance(arguments, dict):
        return "arguments are not an object"
    return schema_problem(arguments, schema)


# Memory and hardware probes -----------------------------------------------------------

def _normal(name: str) -> str:
    name = name.strip().lower()
    return name[:-4] if name.endswith(".exe") else name


def parse_nvidia_used(text: str) -> float | None:
    """Sum of ``memory.used`` over the GPUs (MiB) from ``nvidia-smi`` csv,noheader,nounits."""
    values = []
    for line in text.splitlines():
        try:
            values.append(float(line.split(",")[0].strip()))
        except ValueError:
            continue
    return sum(values) if values else None


def parse_tasklist(text: str, names: set[str]) -> float | None:
    """Working set (MiB) of the processes named ``names`` from ``tasklist /FO CSV /NH``."""
    total, found = 0, False
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 5 and _normal(row[0]) in names:
            digits = re.sub(r"\D", "", row[4])
            if digits:
                total += int(digits)  # KiB, with the separators of the Windows locale
                found = True
    return round(total / 1024, 1) if found else None


class Probes:
    """Reads GPU memory, the RAM of the server processes and the RAM used by the system."""

    def __init__(self, process_names: str) -> None:
        self.names = {_normal(n) for n in process_names.split(",") if n.strip()}
        self.nvidia = shutil.which("nvidia-smi")
        try:
            import psutil  # type: ignore[import-not-found]
        except ImportError:
            psutil = None
        self.psutil = psutil
        if psutil is not None:
            self.ram_method = "psutil"
        elif sys.platform == "win32":
            self.ram_method = "tasklist"
        elif Path("/proc/self/status").exists():
            self.ram_method = "proc"
        else:
            self.ram_method = None

    def _run(self, argv: list[str]) -> str:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(argv, capture_output=True, timeout=10, creationflags=flags)
        return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else ""

    def gpus(self) -> list[Json]:
        if not self.nvidia:
            return []
        text = self._run([self.nvidia, "--query-gpu=name,memory.total,driver_version",
                          "--format=csv,noheader,nounits"])
        gpus = []
        for row in csv.reader(io.StringIO(text)):
            if len(row) >= 3:
                try:
                    gpus.append({"name": row[0].strip(), "memory_total_mib": float(row[1]),
                                 "driver": row[2].strip()})
                except ValueError:
                    continue
        return gpus

    def vram_used_mib(self) -> float | None:
        if not self.nvidia:
            return None
        return parse_nvidia_used(self._run([self.nvidia, "--query-gpu=memory.used",
                                            "--format=csv,noheader,nounits"]))

    def server_ram_mib(self) -> float | None:
        if self.ram_method == "psutil":
            total, found = 0, False
            for process in self.psutil.process_iter(["name", "memory_info"]):
                info = process.info
                if info.get("name") and _normal(info["name"]) in self.names and info.get("memory_info"):
                    total += info["memory_info"].rss
                    found = True
            return round(total / MIB, 1) if found else None
        if self.ram_method == "tasklist":
            return parse_tasklist(self._run(["tasklist", "/FO", "CSV", "/NH"]), self.names)
        if self.ram_method == "proc":
            total, found = 0, False
            for entry in Path("/proc").iterdir():
                if not entry.name.isdigit():
                    continue
                try:
                    if _normal((entry / "comm").read_text()) not in self.names:
                        continue
                    for line in (entry / "status").read_text().splitlines():
                        if line.startswith("VmRSS:"):
                            total += int(line.split()[1])
                            found = True
                except (OSError, ValueError, IndexError):
                    continue
            return round(total / 1024, 1) if found else None
        return None

    def system_ram_mib(self) -> tuple[float | None, float | None]:
        """(used, total) physical memory of the whole system in MiB."""
        if self.psutil is not None:
            memory = self.psutil.virtual_memory()
            return round((memory.total - memory.available) / MIB, 1), round(memory.total / MIB, 1)
        if sys.platform == "win32":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            *((name, ctypes.c_ulonglong) for name in (
                                "total", "available", "page_total", "page_available",
                                "virtual_total", "virtual_available", "extended"))]
            status = Status()
            status.length = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return (round((status.total - status.available) / MIB, 1),
                        round(status.total / MIB, 1))
            return None, None
        try:
            fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            total = int(fields["MemTotal"].split()[0]) / 1024
            return round(total - int(fields["MemAvailable"].split()[0]) / 1024, 1), round(total, 1)
        except (OSError, KeyError, ValueError):
            return None, None

    def system_commit_mib(self) -> float | None:
        """Memory committed by the whole system (Windows: RAM plus page file; Linux: Committed_AS)."""
        return system_commit_mib()

    def sample(self) -> Json:
        return {"vram_mib": self.vram_used_mib(), "ram_server_mib": self.server_ram_mib(),
                "ram_system_mib": self.system_ram_mib()[0], "commit_system_mib": self.system_commit_mib()}


def system_commit_mib() -> float | None:
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                        *((name, ctypes.c_ulonglong) for name in (
                            "total", "available", "page_total", "page_available",
                            "virtual_total", "virtual_available", "extended"))]
        status = Status()
        status.length = ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return round((status.page_total - status.page_available) / MIB, 1)
        return None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("Committed_AS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return None


class NoProbes(Probes):
    """Memory sampling switched off (``--no-memory``)."""

    def __init__(self) -> None:
        self.names, self.nvidia, self.psutil, self.ram_method = set(), None, None, None

    def gpus(self) -> list[Json]:
        return []

    def system_ram_mib(self) -> tuple[float | None, float | None]:
        return None, None

    def system_commit_mib(self) -> float | None:
        return None


def _windows_process_memory(pid: int) -> Json | None:
    """Working set, its private part (``PrivateWorkingSetSize``, the RAM only this process holds) and
    the commit (``PrivateUsage``: what it reserved, its VRAM included). PROCESS_MEMORY_COUNTERS_EX2
    has the private working set since Windows 10 21H2 / 11; older systems fall back to _EX."""
    from ctypes import wintypes

    class Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX2
        _fields_ = [("cb", wintypes.DWORD), ("page_faults", wintypes.DWORD),
                    *((name, ctypes.c_size_t) for name in (
                        "peak_working_set", "working_set", "quota_peak_paged", "quota_paged",
                        "quota_peak_non_paged", "quota_non_paged", "pagefile", "peak_pagefile", "private",
                        "private_working_set")),
                    ("shared_commit", ctypes.c_ulonglong)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
    if not handle:
        return None
    try:
        counters = Counters()
        extended = True
        counters.cb = ctypes.sizeof(Counters)
        if not kernel32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            extended = False
            counters.cb = Counters.private_working_set.offset  # PROCESS_MEMORY_COUNTERS_EX
            if not kernel32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return None
        return {"rss_mib": round(counters.working_set / MIB, 1),
                "peak_rss_mib": round(counters.peak_working_set / MIB, 1),
                "private_mib": round(counters.private / MIB, 1),
                "private_resident_mib": round(counters.private_working_set / MIB, 1) if extended else None,
                "commit_mib": round(counters.private / MIB, 1),
                "peak_commit_mib": round(counters.peak_pagefile / MIB, 1)}
    finally:
        kernel32.CloseHandle(handle)


def process_memory(pid: int) -> Json | None:
    """Memory of one process in MiB: resident now and its peak; ``private_resident_mib``, the RAM
    only it holds (mapped weights excluded); ``commit_mib``, what it reserved (Windows only: its
    VRAM is part of it). ``private_mib`` is the commit on Windows and RssAnon on Linux."""
    try:
        if sys.platform == "win32":
            reading = _windows_process_memory(pid)
            if reading is not None:
                return reading
            import psutil  # type: ignore[import-not-found]
            info = psutil.Process(pid).memory_info()
            return {"rss_mib": round(info.rss / MIB, 1), "peak_rss_mib": round(info.peak_wset / MIB, 1),
                    "private_mib": round(info.private / MIB, 1), "private_resident_mib": None,
                    "commit_mib": round(info.private / MIB, 1), "peak_commit_mib": None}
        fields = {}
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            key, _, value = line.partition(":")
            if key in ("VmRSS", "VmHWM", "RssAnon"):
                fields[key] = round(int(value.split()[0]) / 1024, 1)
        return {"rss_mib": fields.get("VmRSS"), "peak_rss_mib": fields.get("VmHWM"),
                "private_mib": fields.get("RssAnon"), "private_resident_mib": fields.get("RssAnon"),
                "commit_mib": None, "peak_commit_mib": None} if fields else None
    except Exception:  # the process may have ended: no reading, never an error
        return None


class PidProbes(Probes):
    """GPU and system probes, and the RAM of one server process found by its pid (Kira Local)."""

    def __init__(self, pid: Callable[[], int | None]) -> None:
        super().__init__("llama-server")
        self.pid = pid
        self.ram_method = "pid"

    def server_ram_mib(self) -> float | None:
        pid = self.pid()
        reading = process_memory(pid) if pid else None
        return reading.get("rss_mib") if reading else None

    def sample(self) -> Json:
        pid = self.pid()
        reading = (process_memory(pid) if pid else None) or {}
        return {"vram_mib": self.vram_used_mib(), "ram_server_mib": reading.get("rss_mib"),
                "ram_server_private_mib": reading.get("private_resident_mib"),
                "commit_server_mib": reading.get("commit_mib"),
                "ram_system_mib": self.system_ram_mib()[0], "commit_system_mib": self.system_commit_mib()}


class Sampler:
    """Samples the probes in a thread while one request runs; keeps the peaks."""

    def __init__(self, probes: Probes, interval: float) -> None:
        self.probes, self.interval = probes, interval
        self.samples: list[Json] = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.before: Json = {}

    def _loop(self) -> None:
        while not self.stop.is_set():
            try:
                self.samples.append(self.probes.sample())
            except Exception:  # a failing probe must never break a measurement
                pass
            self.stop.wait(self.interval)

    def __enter__(self) -> Sampler:
        try:
            self.before = self.probes.sample()
        except Exception:
            self.before = {}
        self.thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop.set()
        self.thread.join(timeout=15)

    def result(self) -> Json:
        samples = [self.before, *self.samples]
        return {"vram_before_mib": self.before.get("vram_mib"),
                "vram_peak_mib": peak([s.get("vram_mib") for s in samples]),
                "ram_server_peak_mib": peak([s.get("ram_server_mib") for s in samples]),
                "ram_system_before_mib": self.before.get("ram_system_mib"),
                "ram_system_peak_mib": peak([s.get("ram_system_mib") for s in samples]),
                "ram_server_private_peak_mib": peak([s.get("ram_server_private_mib") for s in samples]),
                "commit_server_peak_mib": peak([s.get("commit_server_mib") for s in samples]),
                "commit_system_before_mib": self.before.get("commit_system_mib"),
                "commit_system_peak_mib": peak([s.get("commit_system_mib") for s in samples]),
                "samples": len(self.samples)}


# Model servers -----------------------------------------------------------------------

class ServerUnavailable(RuntimeError):
    """The server cannot be reached or does not have the model: nothing was measured."""


def _request(url: str, body: Any = None, headers: dict[str, str] | None = None) -> urllib.request.Request:
    data = None if body is None else json.dumps(body).encode()
    sent = {"content-type": "application/json"} if data is not None else {}
    return urllib.request.Request(url, data=data, headers={**sent, **(headers or {})},
                                  method="POST" if data else "GET")


def http_json(url: str, body: Any = None, timeout: float = 30.0, headers: dict[str, str] | None = None) -> Any:
    with urllib.request.urlopen(_request(url, body, headers), timeout=timeout) as response:
        return json.loads(response.read() or b"null")


def _http_error(exc: urllib.error.HTTPError) -> str:
    try:
        detail = exc.read(4096).decode("utf-8", "replace")
    except OSError:
        detail = ""
    return f"HTTP {exc.code}: {detail.strip()[:500]}"


class Server:
    kind = ""

    def __init__(self, url: str, model: str, *, num_ctx: int | None = None, keep_alive: str = "",
                 temperature: float | None = None, think: bool | None = None,
                 timeout: float = 1800.0, headers: dict[str, str] | None = None) -> None:
        self.url, self.model, self.num_ctx = url.rstrip("/"), model, num_ctx
        self.keep_alive, self.temperature, self.think, self.timeout = keep_alive, temperature, think, timeout
        self.headers = headers or {}

    def _stream(self, path: str, body: Json, parse: Callable[[Json, Json, float], None]) -> Json:
        """POST a streaming request; ``parse`` folds every record into the reply."""
        reply: Json = {"content": "", "thinking": "", "tool_calls": [], "final": {}, "error": None,
                       "ttft_s": None, "first_content_s": None}
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(_request(self.url + path, body, self.headers),
                                        timeout=self.timeout) as response:
                for raw in response:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    if self.kind == "openai":
                        if not line.startswith("data:"):
                            continue
                        line = line[5:].strip()
                        if line == "[DONE]":
                            break
                    record = json.loads(line)
                    if isinstance(record, dict) and record.get("error"):
                        reply["error"] = str(record["error"])[:500]
                        break
                    parse(reply, record, time.perf_counter() - started)
        except urllib.error.HTTPError as exc:
            reply["error"] = _http_error(exc)
        except (OSError, ValueError) as exc:
            reply["error"] = f"{type(exc).__name__}: {exc}"[:500]
        reply["total_s"] = round(time.perf_counter() - started, 3)
        return reply

    @staticmethod
    def _seen(reply: Json, elapsed: float, *, content: bool) -> None:
        if reply["ttft_s"] is None:
            reply["ttft_s"] = round(elapsed, 3)
        if content and reply["first_content_s"] is None:
            reply["first_content_s"] = round(elapsed, 3)


class OllamaServer(Server):
    kind = "ollama"

    def describe(self) -> Json:
        try:
            version = http_json(self.url + "/api/version", timeout=10).get("version")
        except (OSError, ValueError) as exc:
            raise ServerUnavailable(f"Ollama non risponde su {self.url}: {exc}") from exc
        try:
            show = http_json(self.url + "/api/show", {"model": self.model}, timeout=60)
        except urllib.error.HTTPError as exc:
            raise ServerUnavailable(f"Modello {self.model} non disponibile: {_http_error(exc)}") from exc
        details = show.get("details") or {}
        info = show.get("model_info") or {}
        trained = next((v for k, v in info.items() if k.endswith(".context_length")), None)
        match = re.search(r"^num_ctx\s+(\d+)", str(show.get("parameters") or ""), re.MULTILINE)
        default_ctx = int(match.group(1)) if match else None
        return {"kind": self.kind, "url": self.url, "version": version, "model": self.model,
                "details": {k: details.get(k) for k in ("family", "parameter_size", "quantization_level",
                                                        "format")},
                "capabilities": show.get("capabilities"), "context_trained": trained,
                "num_ctx_requested": self.num_ctx, "num_ctx_model_default": default_ctx,
                "context_length": self.num_ctx or default_ctx}

    def loaded(self) -> Json | None:
        try:
            models = http_json(self.url + "/api/ps", timeout=10).get("models") or []
        except (OSError, ValueError):
            return None
        for row in models:
            if row.get("name") in (self.model, f"{self.model}:latest") or row.get("model") == self.model:
                size, vram = row.get("size"), row.get("size_vram")
                return {"size_mib": round(size / MIB) if size else None,
                        "size_vram_mib": round(vram / MIB) if vram else None,
                        "vram_share_pct": ratio(vram or 0, size or 0),
                        "context_length": row.get("context_length")}
        return None

    def unload(self) -> None:
        http_json(self.url + "/api/generate", {"model": self.model, "keep_alive": 0}, timeout=120)
        deadline = time.monotonic() + 60
        while self.loaded() is not None and time.monotonic() < deadline:
            time.sleep(0.5)

    def chat(self, messages: list[Json], tools: list[Json] | None, max_tokens: int) -> Json:
        body: Json = {"model": self.model, "stream": True, "messages": [
            {k: v for k, v in m.items() if k in ("role", "content", "tool_calls", "tool_name")}
            for m in messages]}
        for message in body["messages"]:
            if "tool_calls" in message:
                message["tool_calls"] = [{"function": c["function"]} for c in message["tool_calls"]]
        if tools:
            body["tools"] = tools
        options: Json = {"num_predict": max_tokens}
        if self.num_ctx:
            options["num_ctx"] = self.num_ctx
        if self.temperature is not None:
            options["temperature"] = self.temperature
        body["options"] = options
        if self.keep_alive:
            body["keep_alive"] = self.keep_alive
        if self.think is not None:
            body["think"] = self.think

        def parse(reply: Json, record: Json, elapsed: float) -> None:
            part = record.get("message") or {}
            for field in ("content", "thinking"):
                if part.get(field):
                    self._seen(reply, elapsed, content=field == "content")
                    reply[field] += part[field]
            for call in part.get("tool_calls") or []:
                self._seen(reply, elapsed, content=True)
                function = call.get("function") or {}
                arguments = function.get("arguments")
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except ValueError:
                        pass
                reply["tool_calls"].append({"name": function.get("name"), "arguments": arguments})
            if record.get("done"):
                reply["final"] = {k: v for k, v in record.items() if k != "message"}

        return self._stream("/api/chat", body, parse)

    @staticmethod
    def metrics(reply: Json) -> Json:
        final = reply.get("final") or {}
        prompt_s, gen_s = _ns(final.get("prompt_eval_duration")), _ns(final.get("eval_duration"))
        prompt, generated = final.get("prompt_eval_count"), final.get("eval_count")
        return {"ttft_s": reply.get("ttft_s"), "first_content_s": reply.get("first_content_s"),
                "total_s": reply.get("total_s"), "load_s": _ns(final.get("load_duration")),
                "prompt_tokens": prompt, "prompt_processed_tokens": prompt, "cached_tokens": None,
                "prompt_s": prompt_s, "prompt_tps": rate(prompt, prompt_s),
                "gen_tokens": generated, "gen_s": gen_s, "gen_tps": rate(generated, gen_s),
                "server_total_s": _ns(final.get("total_duration")),
                "finish": final.get("done_reason"), "estimated": []}


class OpenAIServer(Server):
    kind = "openai"

    def describe(self) -> Json:
        try:
            listing = http_json(self.url + "/v1/models", timeout=10, headers=self.headers)
        except (OSError, ValueError) as exc:
            raise ServerUnavailable(f"Il server non risponde su {self.url}: {exc}") from exc
        rows = listing.get("data") or [] if isinstance(listing, dict) else []
        row = next((r for r in rows if r.get("id") == self.model), rows[0] if rows else {})
        try:
            props = http_json(self.url + "/props", timeout=10, headers=self.headers)
        except (OSError, ValueError):
            props = {}
        props = props if isinstance(props, dict) else {}
        settings = props.get("default_generation_settings") or {}
        n_ctx = settings.get("n_ctx") or props.get("n_ctx")
        return {"kind": self.kind, "url": self.url, "version": props.get("build_info"),
                "model": self.model, "served_models": [r.get("id") for r in rows][:20],
                "model_found": any(r.get("id") == self.model for r in rows),
                "details": {"model_path": props.get("model_path"), "meta": row.get("meta")},
                "capabilities": props.get("modalities"), "context_trained": (row.get("meta") or {}).get(
                    "n_ctx_train"), "num_ctx_requested": self.num_ctx, "num_ctx_model_default": n_ctx,
                "context_length": n_ctx or self.num_ctx}

    def loaded(self) -> Json | None:
        return None

    def unload(self) -> None:
        raise ServerUnavailable("cold_load needs Ollama: an OpenAI-compatible server loads at start")

    @staticmethod
    def wire_messages(messages: list[Json]) -> list[Json]:
        result = []
        for message in messages:
            item = {"role": message["role"], "content": message.get("content") or ""}
            if message.get("tool_calls"):
                item["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                    "name": c["function"]["name"],
                    "arguments": json.dumps(c["function"]["arguments"], ensure_ascii=False)}}
                    for c in message["tool_calls"]]
            if message["role"] == "tool":
                item["tool_call_id"] = message.get("tool_call_id", "")
            result.append(item)
        return result

    def chat(self, messages: list[Json], tools: list[Json] | None, max_tokens: int) -> Json:
        body: Json = {"model": self.model, "stream": True, "stream_options": {"include_usage": True},
                      "messages": self.wire_messages(messages), "max_tokens": max_tokens}
        if tools:
            body["tools"] = tools
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.think is not None:
            body["chat_template_kwargs"] = {"enable_thinking": self.think}
        fragments: dict[int, Json] = {}

        def parse(reply: Json, record: Json, elapsed: float) -> None:
            for choice in record.get("choices") or []:
                delta = choice.get("delta") or {}
                for field, key in (("content", "content"), ("reasoning_content", "thinking")):
                    if delta.get(field):
                        self._seen(reply, elapsed, content=key == "content")
                        reply[key] += delta[field]
                for call in delta.get("tool_calls") or []:
                    self._seen(reply, elapsed, content=True)
                    slot = fragments.setdefault(call.get("index", 0), {"name": "", "arguments": ""})
                    function = call.get("function") or {}
                    slot["name"] += function.get("name") or ""
                    slot["arguments"] += function.get("arguments") or ""
                if choice.get("finish_reason"):
                    reply["final"]["finish_reason"] = choice["finish_reason"]
            for key in ("usage", "timings"):
                if record.get(key):
                    reply["final"][key] = record[key]

        reply = self._stream("/v1/chat/completions", body, parse)
        for index in sorted(fragments):
            text = fragments[index]["arguments"]
            try:
                arguments: Any = json.loads(text) if text else {}
            except ValueError:
                arguments = text  # invalid JSON: counted as an invalid call
            reply["tool_calls"].append({"name": fragments[index]["name"], "arguments": arguments})
        return reply

    @staticmethod
    def metrics(reply: Json) -> Json:
        final = reply.get("final") or {}
        usage, timings = final.get("usage") or {}, final.get("timings") or {}
        ttft, total = reply.get("ttft_s"), reply.get("total_s")
        prompt = usage.get("prompt_tokens") or timings.get("prompt_n")
        cached = timings.get("cache_n")
        if cached is None:
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        processed = timings.get("prompt_n")
        if processed is None and isinstance(prompt, int):
            processed = prompt - (cached or 0)
        generated = timings.get("predicted_n") or usage.get("completion_tokens")
        estimated = []
        prompt_s = _ms(timings.get("prompt_ms"))
        if prompt_s is None and ttft is not None:
            prompt_s, estimated = ttft, [*estimated, "prompt_s"]
        gen_s = _ms(timings.get("predicted_ms"))
        if gen_s is None and ttft is not None and total is not None:
            gen_s, estimated = max(total - ttft, 0.0), [*estimated, "gen_s"]
        return {"ttft_s": ttft, "first_content_s": reply.get("first_content_s"), "total_s": total,
                "load_s": None, "prompt_tokens": prompt, "prompt_processed_tokens": processed,
                "cached_tokens": cached, "prompt_s": prompt_s, "prompt_tps": rate(processed, prompt_s),
                "gen_tokens": generated, "gen_s": gen_s, "gen_tps": rate(generated, gen_s),
                "server_total_s": None, "finish": final.get("finish_reason"), "estimated": estimated}


SERVERS: dict[str, type[Server]] = {"ollama": OllamaServer, "openai": OpenAIServer}


# The test project and Kira's request ------------------------------------------------------

def reset_project(root: Path) -> None:
    if root.exists():
        shutil.rmtree(root)
    for name, text in PROJECT_FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(text.encode("utf-8"))


def _import_kira() -> None:
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))


def capture_kira_request(root: Path, model: str, permission: str, vision: bool) -> Json:
    """The first request Kira sends to Ollama for a chat on ``root``: instructions and tools.

    A disposable Kira service runs one turn against a stand-in Ollama (the one of
    ``request_bench.py``) and the body it would send is captured: nothing leaves the
    computer. The last message (the user's request) is left out; scenarios add their own.
    """
    _import_kira()
    import httpx
    import request_bench
    from kira import __version__
    from kira.backends.ollama import OllamaBackend
    from kira.domain.paths import Paths
    from kira.service.server import Service

    recorder = request_bench.Recorder()
    stand_in = request_bench.ollama_handler(recorder)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/show":
            capabilities = ["completion", "tools", *(["vision"] if vision else [])]
            return httpx.Response(200, json={"capabilities": capabilities, "model_info": {},
                                             "details": {}, "modified_at": "2026-01-01T00:00:00Z"})
        return stand_in(request)

    def factory(*_: Any) -> OllamaBackend:
        backend = OllamaBackend("http://127.0.0.1:11434")
        backend.client = httpx.AsyncClient(base_url=backend.endpoint, transport=httpx.MockTransport(handler))
        return backend

    async def turn() -> None:
        with tempfile.TemporaryDirectory(prefix="kira-bench-service-", ignore_cleanup_errors=True) as directory:
            base = Path(directory)
            service = Service(Paths(*(base / n for n in ("config", "data", "state", "runtime"))),
                              backend_factory=factory)
            await service.start()
            try:
                # A new profile starts with every provider off (Kira 0.42): the disposable
                # service turns Ollama on, as the user would, before the captured turn.
                await service.dispatch("settings.update", {"ollama_enabled": True})
                project = (await service.dispatch("project.create", {
                    "name": "Banco di misura", "root": str(root), "permission": permission}))["project"]
                chat = (await service.dispatch("session.create", {
                    "project_id": project["id"], "backend": "ollama", "model": model,
                    "settings": {"tools": True}}))["session"]
                await request_bench.run_turn(service, recorder, chat, "capture", 0, KIRA_TOOL_PROMPT, [])
            finally:
                await service.close()

    asyncio.run(turn())
    body = recorder.requests[0]["body"]
    messages, tools = body["messages"][:-1], body.get("tools") or []
    stable = json.dumps({"system": messages[0]["content"], "tools": tools}, sort_keys=True)
    return {"messages": messages, "tools": tools, "kira_version": __version__,
            "permission": permission, "vision": vision, "tool_names": [t["function"]["name"] for t in tools],
            "system_chars": len(messages[0]["content"]) if messages else 0,
            "bytes": len(json.dumps(body["messages"][:-1] + tools, ensure_ascii=False).encode()),
            "stable_sha256": hashlib.sha256(stable.encode()).hexdigest()}


def kira_messages(kira: Json, prompt: str, nonce: str = "") -> list[Json]:
    """Kira's messages for ``prompt``: the request anchor in the turn context follows it."""
    captured = json.dumps(KIRA_TOOL_PROMPT, ensure_ascii=False)[1:-1]
    wanted = json.dumps(prompt, ensure_ascii=False)[1:-1]
    messages = [dict(m, content=m["content"].replace(captured, wanted)) for m in kira["messages"]]
    if nonce and messages:
        messages[0]["content"] = f"Sessione di misura {nonce}.\n" + messages[0]["content"]
    return [*messages, {"role": "user", "content": prompt}]


def long_prompt(tokens: int, nonce: str) -> tuple[str, str]:
    """About ``tokens`` tokens of varied text with one fact to find, and that fact."""
    lines, size, index = [f"Sessione di misura {nonce}. Leggi il registro e rispondi alla domanda finale."], 0, 0
    goods = ("pomodori", "basilico", "zucchine", "fragole", "peperoni", "lattuga", "carote")
    target = int(tokens * CHARS_PER_TOKEN)
    while size < target:
        line = (f"Riga {index}: il magazzino {index % 97} ha ricevuto {(index * 37) % 1000} casse di "
                f"{goods[index % len(goods)]} il giorno {1 + index % 28}/{1 + index % 12}.")
        lines.append(line)
        size += len(line) + 1
        index += 1
    needle = max(1, index // 2)
    question = f"Quante casse ha ricevuto il magazzino nella riga {needle}? Rispondi solo con il numero."
    return "\n".join([*lines, question]), str((needle * 37) % 1000)


# Running the scenarios -----------------------------------------------------------------

class Bench:
    def __init__(self, args: argparse.Namespace, server: Server, probes: Probes,
                 log: Callable[[str], None]) -> None:
        self.args, self.server, self.probes, self.log = args, server, probes, log
        self.kira: Json | None = None
        self.context: int | None = None
        self.root: Path | None = None
        self.file_tools: Any = None

    def max_tokens(self, scenario: str) -> int:
        return self.args.max_tokens or MAX_TOKENS[scenario]

    def measure(self, scenario: str, label: str, messages: list[Json], tools: list[Json] | None) -> Json:
        with Sampler(self.probes, self.args.sample_interval) as sampler:
            reply = self.server.chat(messages, tools, self.max_tokens(scenario))
        metrics = self.server.metrics(reply)
        record = {"scenario": scenario, "label": label, "metrics": metrics, "memory": sampler.result(),
                  "error": reply["error"], "tool_calls": reply["tool_calls"],
                  "content": reply["content"][:400], "thinking_chars": len(reply["thinking"])}
        self.log(f"  [{scenario} {label}] "
                 + (f"ERRORE {reply['error']}" if reply["error"] else
                    f"primo token {metrics['ttft_s']} s · lettura {metrics['prompt_tps']} tok/s "
                    f"({metrics['prompt_processed_tokens']} tok) · scrittura {metrics['gen_tps']} tok/s "
                    f"· totale {metrics['total_s']} s"))
        return record

    # Scenarios ---------------------------------------------------------------------

    def short(self) -> Json:
        prompt = [{"role": "user", "content": "Ciao! Rispondi solo con una parola: pronto?"}]
        requests = [self.measure("short", f"{i + 1}/{self.args.reps}", prompt, None)
                    for i in range(self.args.reps)]
        return {"requests": requests, "summary": summarize(requests)}

    def cold_load(self) -> Json:
        self.server.unload()
        record = self.measure("cold_load", "1/1", [{"role": "user", "content": "Ciao"}], None)
        return {"requests": [record], "summary": summarize([record])}

    def kira_tool(self) -> Json:
        assert self.kira is not None
        tools = self.kira["tools"]
        requests = []
        for i in range(self.args.reps):
            record = self.measure("kira_tool", f"{i + 1}/{self.args.reps}",
                                  kira_messages(self.kira, KIRA_TOOL_PROMPT), tools)
            calls = record["tool_calls"]
            for call in calls:
                call["problem"] = call_problem(call["name"], call["arguments"], tools)
            record["valid_call"] = bool(calls) and all(c["problem"] is None for c in calls)
            record["expected_call"] = any(
                c["problem"] is None and c["name"] == "read_file"
                and str(c["arguments"].get("path", "")).replace("\\", "/").endswith("README.md")
                for c in calls)
            requests.append(record)
        summary = summarize(requests)
        summary.update(valid_rate=ratio(sum(r["valid_call"] for r in requests), len(requests)),
                       expected_rate=ratio(sum(r["expected_call"] for r in requests), len(requests)))
        return {"requests": requests, "summary": summary}

    def long(self, tokens: int) -> Json:
        context = self.context
        if context and tokens + self.max_tokens("long") + 256 > context:
            return {"requests": [], "summary": {"skipped": f"{tokens} token non entrano nel contesto "
                                                          f"di {context}"}}
        requests = []
        for i in range(self.args.long_reps):
            text, answer = long_prompt(tokens, uuid.uuid4().hex[:12])
            record = self.measure("long", f"{tokens} tok {i + 1}/{self.args.long_reps}",
                                  [{"role": "user", "content": text}], None)
            record["target_tokens"], record["answer_found"] = tokens, answer in record["content"]
            requests.append(record)
        summary = summarize(requests)
        summary.update(target_tokens=tokens,
                       answer_found_rate=ratio(sum(r["answer_found"] for r in requests), len(requests)))
        return {"requests": requests, "summary": summary}

    def prefix_cache(self) -> Json:
        assert self.kira is not None
        requests, pairs = [], []
        for i in range(self.args.reps):
            nonce = uuid.uuid4().hex[:12]
            first, second = (self.measure("prefix_cache", f"{n} {i + 1}/{self.args.reps}",
                                          kira_messages(self.kira, question, nonce), self.kira["tools"])
                             for n, question in zip(("prima", "seconda"), PREFIX_QUESTIONS))
            requests += [first, second]
            a, b = first["metrics"], second["metrics"]
            pairs.append({
                "first_ttft_s": a["ttft_s"], "second_ttft_s": b["ttft_s"],
                "first_processed_tokens": a["prompt_processed_tokens"],
                "second_processed_tokens": b["prompt_processed_tokens"],
                "second_cached_tokens": b["cached_tokens"],
                "ttft_saved_pct": (round(100 * (1 - b["ttft_s"] / a["ttft_s"]), 1)
                                   if a["ttft_s"] and b["ttft_s"] is not None else None),
                "processed_saved_pct": (round(100 * (1 - b["prompt_processed_tokens"]
                                                     / a["prompt_processed_tokens"]), 1)
                                        if a["prompt_processed_tokens"]
                                        and b["prompt_processed_tokens"] is not None else None)})
        summary = summarize(requests)
        for key in pairs[0] if pairs else []:
            summary[key] = median([p[key] for p in pairs])
        return {"requests": requests, "pairs": pairs, "summary": summary}

    def agentic(self) -> Json:
        assert self.kira is not None and self.root is not None
        runs = []
        for i in range(self.args.reps):
            for task, prompt in AGENT_TASKS:
                runs.append(self.agent_task(task, prompt, f"{task} {i + 1}/{self.args.reps}"))
        requests = [r for run in runs for r in run.pop("requests")]
        summary = summarize(requests)
        calls = [c for run in runs for c in run["calls"]]
        summary.update(success_rate=ratio(sum(r["success"] for r in runs), len(runs)),
                       valid_call_rate=ratio(sum(c["problem"] is None for c in calls), len(calls)),
                       tasks={task: {"success_rate": ratio(sum(r["success"] for r in runs if r["task"] == task),
                                                           sum(r["task"] == task for r in runs)),
                                     "rounds": median([r["rounds"] for r in runs if r["task"] == task]),
                                     "total_s": median([r["total_s"] for r in runs if r["task"] == task])}
                              for task, _ in AGENT_TASKS})
        return {"requests": requests, "runs": runs, "summary": summary}

    def agent_task(self, task: str, prompt: str, label: str) -> Json:
        assert self.kira is not None and self.root is not None
        reset_project(self.root)
        tools = self.kira["tools"]
        messages = kira_messages(self.kira, prompt)
        requests: list[Json] = []
        calls: list[Json] = []
        final, restated = "", False
        started = time.perf_counter()
        for round_index in range(AGENT_MAX_ROUNDS):
            record = self.measure("agentic", f"{label} giro {round_index + 1}", messages, tools)
            requests.append(record)
            if record["error"]:
                if MISSING_USER_QUERY in record["error"] and not restated:
                    # What Kira does when a Qwen template refuses a tool continuation.
                    messages.append({"role": "user", "content": "Continua la richiesta originale: " + prompt})
                    restated = True
                    continue
                break
            if not record["tool_calls"]:
                final = record["content"]
                break
            ids = [f"call_{round_index}_{n}" for n in range(len(record["tool_calls"]))]
            messages.append({"role": "assistant", "content": record["content"], "tool_calls": [
                {"id": call_id, "function": {"name": c["name"], "arguments": c["arguments"]}}
                for call_id, c in zip(ids, record["tool_calls"])]})
            for call_id, call in zip(ids, record["tool_calls"]):
                call["problem"] = call_problem(call["name"], call["arguments"], tools)
                result = self.execute(call)
                calls.append({"name": call["name"], "arguments": call["arguments"],
                              "problem": call["problem"], "ok": result.get("ok") is True})
                messages.append({"role": "tool", "tool_name": call["name"], "tool_call_id": call_id,
                                 "content": json.dumps(result, ensure_ascii=False)})
        return {"task": task, "label": label, "rounds": len(requests), "calls": calls,
                "success": self.task_done(task, calls, final), "final": final[:400],
                "total_s": round(time.perf_counter() - started, 3), "requests": requests}

    def execute(self, call: Json) -> Json:
        """Kira's own file tools on the test project; everything else is refused."""
        if call["problem"] is not None:
            return {"ok": False, "error": {"code": "INVALID_TOOL", "message": call["problem"]}}
        if call["name"] not in {"list_files", "search_files", "read_file", "write_file"}:
            return {"ok": False, "error": {"code": "UNAVAILABLE", "message":
                    "Not available in this measurement; use the project file tools."}}
        from kira.domain.contracts import KiraError
        try:
            return getattr(self.file_tools, call["name"])(call["arguments"])
        except KiraError as exc:
            return {"ok": False, "error": {"code": exc.code, "message": str(exc)}}
        except OSError as exc:
            return {"ok": False, "error": {"code": "FILE_ERROR", "message": str(exc)}}

    def task_done(self, task: str, calls: list[Json], final: str) -> bool:
        assert self.root is not None

        def called(name: str, check: Callable[[Json], bool]) -> bool:
            return any(c["name"] == name and c["ok"] and check(c["arguments"]) for c in calls)

        if task == "read":
            return called("read_file", lambda a: str(a.get("path", "")).replace("\\", "/")
                          .endswith("README.md")) \
                and PROJECT_CODE in final
        if task == "search":
            return called("search_files", lambda a: "todo" in str(a.get("query", "")).lower()) \
                and "orto.py" in final
        return (self.root / "note.txt").read_bytes().decode("utf-8", "replace") == NOTE_AFTER


def summarize(requests: list[Json]) -> Json:
    metrics = [r["metrics"] for r in requests if not r["error"]]
    memory = [r["memory"] for r in requests]
    return {"requests": len(requests), "errors": sum(1 for r in requests if r["error"]),
            "ttft_s": median([m["ttft_s"] for m in metrics]),
            "prompt_tps": median([m["prompt_tps"] for m in metrics]),
            "gen_tps": median([m["gen_tps"] for m in metrics]),
            "load_s": peak([m["load_s"] for m in metrics], 3),
            "total_s": median([m["total_s"] for m in metrics]),
            # Tokens read (what the cache did not cover) and the largest whole prompt seen.
            "prompt_read_tokens": median([m["prompt_processed_tokens"] for m in metrics]),
            "prompt_tokens_max": peak([m["prompt_tokens"] for m in metrics], 0),
            "vram_before_mib": min((m["vram_before_mib"] for m in memory
                                    if isinstance(m["vram_before_mib"], (int, float))), default=None),
            "vram_peak_mib": peak([m["vram_peak_mib"] for m in memory]),
            "ram_server_peak_mib": peak([m["ram_server_peak_mib"] for m in memory]),
            "ram_system_peak_mib": peak([m["ram_system_peak_mib"] for m in memory]),
            "estimated": sorted({e for m in metrics for e in m["estimated"]})}


def host_info(probes: Probes) -> Json:
    used, total = probes.system_ram_mib()
    return {"os": platform.platform(), "machine": platform.machine(), "cpu": platform.processor(),
            "cpu_count": os.cpu_count(), "ram_total_mib": total, "ram_used_at_start_mib": used,
            "gpus": probes.gpus(), "python": platform.python_version(),
            "memory_methods": {"vram": "nvidia-smi" if probes.nvidia else None, "ram": probes.ram_method,
                               "server_processes": sorted(probes.names)}}


def scenario_list(text: str) -> list[str]:
    names = [s.strip() for s in text.split(",") if s.strip()]
    unknown = [n for n in names if n not in ALL_SCENARIOS]
    if unknown:
        raise SystemExit(f"Scenari sconosciuti: {', '.join(unknown)} (validi: {', '.join(ALL_SCENARIOS)})")
    return names


def kira_local_module() -> Any:
    """``bench_kira_local``, imported once with this copy's ``src`` and ``scripts`` on the path."""
    _import_kira()
    import bench_kira_local
    return bench_kira_local


def run(args: argparse.Namespace, probes: Probes | None = None,
        log: Callable[[str], None] = print, *, session_factory: Callable[..., Any] | None = None) -> Json:
    """Run the selected scenarios and return the report (also written to ``args.output``)."""
    scenarios = scenario_list(args.scenarios)
    if "cold_load" in scenarios and args.server != "ollama":
        raise SystemExit("cold_load needs Ollama: an OpenAI-compatible server loads the model at start")
    if args.server == "kira-local":
        return run_kira_local(args, probes, log, scenarios, session_factory)
    server = SERVERS[args.server](args.url or DEFAULT_URLS[args.server], args.model, num_ctx=args.num_ctx,
                                  keep_alive=args.keep_alive, temperature=args.temperature,
                                  think=args.think, timeout=args.timeout)
    probes = probes or (NoProbes() if args.no_memory else Probes(args.process_names
                                                                  or PROCESS_NAMES[args.server]))
    return measure_server(args, server, probes, log, scenarios, {})


def run_kira_local(args: argparse.Namespace, probes: Probes | None, log: Callable[[str], None],
                   scenarios: list[str], session_factory: Callable[..., Any] | None) -> Json:
    """Kira Local: plan, engine and links, llama-server started, the scenarios, stopped, calibrated."""
    local = (session_factory or kira_local_module().KiraLocalSession)(args, log)
    local.prepare()
    probes = probes or (NoProbes() if args.no_memory else PidProbes(lambda: local.pid))
    # The whole run, loading included, is sampled more slowly next to the per-request samplers.
    whole = Sampler(probes, max(args.sample_interval, 2.0))
    holder: Json = {}
    process: Json | None = None
    loaded: Json | None = None
    try:
        with whole:
            try:
                local.start()
                # Right after loading: the prompt cache and the checkpoints are still empty.
                loaded = process_memory(local.pid) if local.pid else None
                server = OpenAIServer(local.base_url, args.model, num_ctx=args.num_ctx,
                                      temperature=args.temperature, think=args.think, timeout=args.timeout,
                                      headers=local.headers)
                measure_server(args, server, probes, log, scenarios, holder,
                               extra=lambda: {"kira_local": local.report()}, kind="kira-local")
            finally:
                process = process_memory(local.pid) if local.pid else None
                local.stop()
    finally:
        report = holder.get("report")
        if report is not None:
            sampled = whole.result()
            memory = {"vram_before_mib": sampled["vram_before_mib"], "vram_peak_mib": sampled["vram_peak_mib"],
                      "vram_delta_mib": _delta(sampled["vram_peak_mib"], sampled["vram_before_mib"]),
                      "ram_system_before_mib": sampled["ram_system_before_mib"],
                      "ram_system_peak_mib": sampled["ram_system_peak_mib"],
                      "ram_system_delta_mib": _delta(sampled["ram_system_peak_mib"],
                                                     sampled["ram_system_before_mib"]),
                      "process_sampled_peak_mib": sampled["ram_server_peak_mib"],
                      "process_peak_mib": peak([(process or {}).get("peak_rss_mib"), sampled["ram_server_peak_mib"]]),
                      "process_private_mib": (process or {}).get("private_mib"),
                      "process_private_resident_loaded_mib": (loaded or {}).get("private_resident_mib"),
                      "process_private_resident_peak_mib": peak([
                          sampled["ram_server_private_peak_mib"], (process or {}).get("private_resident_mib")]),
                      "process_commit_loaded_mib": (loaded or {}).get("commit_mib"),
                      "process_commit_peak_mib": peak([sampled["commit_server_peak_mib"],
                                                       (process or {}).get("peak_commit_mib")]),
                      "commit_system_delta_mib": _delta(sampled["commit_system_peak_mib"],
                                                        sampled["commit_system_before_mib"]),
                      "samples": sampled["samples"]}
            report["meta"]["kira_local"] = local.report(memory, final=True)
            write_report(report, args.output)
    return report


def _delta(after: Any, before: Any) -> float | None:
    if isinstance(after, (int, float)) and isinstance(before, (int, float)):
        return round(after - before, 1)
    return None


def measure_server(args: argparse.Namespace, server: Server, probes: Probes, log: Callable[[str], None],
                   scenarios: list[str], holder: Json, *, extra: Callable[[], Json] | None = None,
                   kind: str | None = None) -> Json:
    """The scenarios against a running server; ``holder["report"]`` always has the latest report."""
    started_at, started = datetime.now(timezone.utc), time.perf_counter()
    meta: Json = {"tool": "bench_local", "schema": SCHEMA, "label": args.label,
                  "started_at": started_at.isoformat(timespec="seconds"),
                  "args": {k: v for k, v in vars(args).items() if k not in ("compare", "output")},
                  "host": host_info(probes), "server": server.describe()}
    if kind:
        meta["server"]["kind"] = kind
    if extra:
        meta.update(extra())
    if meta["server"].get("model_found") is False:
        log(f"Attenzione: il server non elenca {args.model}; risponde con il modello che ha caricato")
    log(f"{meta['server']['kind']} {meta['server'].get('version')} · {args.model} · contesto "
        f"{meta['server'].get('context_length')} · scenari {', '.join(scenarios)}")
    bench = Bench(args, server, probes, log)
    bench.context = meta["server"].get("context_length")
    results: Json = {}
    holder["report"] = {"schema": SCHEMA, "meta": {**meta, "complete": False}, "scenarios": results}
    with tempfile.TemporaryDirectory(prefix="kira-bench-local-", ignore_cleanup_errors=True) as directory:
        bench.root = Path(directory) / "progetto"
        reset_project(bench.root)
        if KIRA_SCENARIOS & set(scenarios):
            bench.kira = capture_kira_request(bench.root, args.model, args.kira_permission, args.kira_vision)
            from kira.tools.filesystem import FileTools
            bench.file_tools = FileTools(bench.root)
            meta["kira_request"] = {k: v for k, v in bench.kira.items() if k not in ("messages", "tools")}
            log(f"Richiesta Kira: {len(bench.kira['tools'])} strumenti, {bench.kira['bytes']} byte")
        for name in scenarios:
            log(f"Scenario {name}")
            if name == "long":
                for tokens in args.long_sizes:
                    results[f"long_{tokens // 1000}k" if tokens >= 1000 else f"long_{tokens}"] = bench.long(tokens)
            else:
                results[name] = getattr(bench, name)()
            if "loaded" not in meta["server"] and name != "cold_load":
                meta["server"]["loaded"] = server.loaded()
            # Saved after every scenario: an interrupted run keeps what it measured.
            meta["duration_s"] = round(time.perf_counter() - started, 1)
            holder["report"] = {"schema": SCHEMA, "meta": {**meta, "complete": False}, "scenarios": results}
            write_report(holder["report"], args.output)
    meta.update(duration_s=round(time.perf_counter() - started, 1), complete=True)
    report = {"schema": SCHEMA, "meta": meta, "scenarios": results}
    holder["report"] = report
    write_report(report, args.output)
    return report


# Reports -------------------------------------------------------------------------------

def _fmt(value: Any, digits: int = 1) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


SUMMARY_COLUMNS = [("ttft_s", "Primo token (s)", 2), ("prompt_tps", "Lettura (tok/s)", 0),
                   ("gen_tps", "Scrittura (tok/s)", 1), ("load_s", "Caricamento (s)", 2),
                   ("total_s", "Totale (s)", 1), ("prompt_read_tokens", "Token letti", 0),
                   ("prompt_tokens_max", "Prompt max (tok)", 0),
                   ("vram_peak_mib", "VRAM picco (MiB)", 0), ("ram_server_peak_mib", "RAM server (MiB)", 0),
                   ("ram_system_peak_mib", "RAM sistema (MiB)", 0)]


def outcome(name: str, summary: Json) -> str:
    if summary.get("skipped"):
        return "saltato: " + summary["skipped"]
    if name == "kira_tool":
        return f"chiamate valide {_fmt(summary.get('valid_rate'))}%, attese {_fmt(summary.get('expected_rate'))}%"
    if name == "prefix_cache":
        return (f"risparmio sulla seconda richiesta: primo token {_fmt(summary.get('ttft_saved_pct'))}%, "
                f"token letti {_fmt(summary.get('processed_saved_pct'))}%")
    if name == "agentic":
        return (f"compiti riusciti {_fmt(summary.get('success_rate'))}%, "
                f"chiamate valide {_fmt(summary.get('valid_call_rate'))}%")
    if name.startswith("long"):
        return f"risposta giusta {_fmt(summary.get('answer_found_rate'))}%"
    return ""


def markdown(report: Json) -> str:
    meta, server, host = report["meta"], report["meta"]["server"], report["meta"]["host"]
    loaded = server.get("loaded") or {}
    gpus = ", ".join(f"{g['name']} {g['memory_total_mib']:.0f} MiB (driver {g['driver']})"
                     for g in host.get("gpus") or []) or "non rilevata"
    kira = meta.get("kira_request")
    lines = [f"# Banco di misura locale · {server['model']} su {server['kind']}", "",
             *([] if meta.get("complete", True) else ["**Esecuzione interrotta: risultati parziali.**", ""]),
             f"- Data: {meta['started_at']} · durata {meta.get('duration_s')} s"
             + (f" · etichetta «{meta['label']}»" if meta.get("label") else ""),
             f"- Server: {server['kind']} {server.get('version') or ''} su {server['url']}",
             f"- Modello: {server['model']} · {json.dumps(server.get('details'), ensure_ascii=False)}",
             f"- Contesto: richiesto {_fmt(server.get('num_ctx_requested'))}, di serie "
             f"{_fmt(server.get('num_ctx_model_default'))}, addestramento {_fmt(server.get('context_trained'))}"
             + (f"; caricato con {_fmt(loaded.get('context_length'))}" if loaded else ""),
             (f"- Caricato: {_fmt(loaded.get('size_mib'))} MiB, di cui in VRAM {_fmt(loaded.get('size_vram_mib'))}"
              f" MiB ({_fmt(loaded.get('vram_share_pct'))}%)") if loaded else "- Caricato: –",
             f"- Hardware: {host['os']} · CPU {host.get('cpu') or host.get('machine')} ({host['cpu_count']} thread)"
             f" · RAM {_fmt(host.get('ram_total_mib'), 0)} MiB · GPU {gpus}",
             f"- Memoria misurata con: VRAM {host['memory_methods']['vram'] or 'no'}, RAM "
             f"{host['memory_methods']['ram'] or 'no'} (processi {', '.join(host['memory_methods']['server_processes'])})"]
    if kira:
        lines.append(f"- Richiesta Kira {kira['kira_version']}: {len(kira['tool_names'])} strumenti, "
                     f"{kira['system_chars']} caratteri di istruzioni, {kira['bytes']} byte in tutto "
                     f"(permesso {kira['permission']}, immagini {'sì' if kira['vision'] else 'no'})")
    note = (" Con Ollama i token del prompt sono solo quelli letti: la parte già in cache non è contata."
            if server["kind"] == "ollama" else "")
    lines += ["", "Valori: mediana per richiesta; picchi, caricamento e prompt max: massimo. "
              "«–» = non riportato." + note, "",
              "| Scenario | Richieste | Errori | " + " | ".join(c[1] for c in SUMMARY_COLUMNS) + " | Esito |",
              "|---|---:|---:|" + "---:|" * len(SUMMARY_COLUMNS) + "---|"]
    for name, result in report["scenarios"].items():
        summary = result["summary"]
        cells = [_fmt(summary.get(key), digits) for key, _, digits in SUMMARY_COLUMNS]
        lines.append(f"| {name} | {summary.get('requests', 0)} | {summary.get('errors', 0)} | "
                     + " | ".join(cells) + f" | {outcome(name, summary)} |")
    agentic = report["scenarios"].get("agentic")
    if agentic:
        lines += ["", "Compiti agentici:", "", "| Compito | Riusciti | Giri (mediana) | Tempo (s) |",
                  "|---|---:|---:|---:|"]
        for task, row in agentic["summary"].get("tasks", {}).items():
            lines.append(f"| {task} | {_fmt(row['success_rate'])}% | {_fmt(row['rounds'])} | "
                         f"{_fmt(row['total_s'])} |")
    estimated = sorted({e for r in report["scenarios"].values() for e in r["summary"].get("estimated", [])})
    if estimated:
        lines += ["", f"Stimati dal client (il server non li riporta): {', '.join(estimated)}."]
    if meta.get("kira_local"):
        lines += kira_local_module().markdown_section(meta["kira_local"])
    return "\n".join(lines) + "\n"


COMPARE_METRICS = [*SUMMARY_COLUMNS,
                   ("valid_rate", "Chiamate valide (%)", 1), ("expected_rate", "Chiamate attese (%)", 1),
                   ("ttft_saved_pct", "Primo token risparmiato (%)", 1),
                   ("processed_saved_pct", "Token letti risparmiati (%)", 1),
                   ("success_rate", "Compiti riusciti (%)", 1), ("answer_found_rate", "Risposta giusta (%)", 1)]


def compare(a: Json, b: Json) -> str:
    """A Markdown table of the same measures in two reports, with B/A."""
    for report in (a, b):
        if report.get("schema") != SCHEMA or "scenarios" not in report:
            raise SystemExit("Non è un rapporto di bench_local con lo schema atteso")
    lines = ["# Confronto bench_local", ""]
    for tag, report in (("A", a), ("B", b)):
        server = report["meta"]["server"]
        kira = report["meta"].get("kira_request") or {}
        lines.append(f"- **{tag}**: {server['kind']} {server.get('version') or ''} · {server['model']} · contesto "
                     f"{_fmt(server.get('context_length'))} · {report['meta']['started_at']}"
                     + (f" · «{report['meta']['label']}»" if report["meta"].get("label") else ""))
        if kira:
            lines[-1] += f" · richiesta Kira {kira.get('stable_sha256', '')[:12]}"
        local = report["meta"].get("kira_local")
        if local:
            launched = local["launched"]
            lines[-1] += (f" · Kira Local {local['engine']['variant']}: --n-cpu-moe {launched['n_cpu_moe']}, "
                          f"ubatch {launched['estimate']['ubatch']}, proiettore {launched['projector']}"
                          + (f", modifiche {json.dumps(launched['overrides'])}" if launched["overrides"] else ""))
    ka, kb = (r["meta"].get("kira_request") or {} for r in (a, b))
    if ka and kb and ka.get("stable_sha256") != kb.get("stable_sha256"):
        lines.append("- Attenzione: istruzioni o strumenti di Kira diversi tra A e B.")
    lines += ["", "| Scenario | Misura | A | B | B/A |", "|---|---|---:|---:|---:|"]
    for name in [*a["scenarios"], *(n for n in b["scenarios"] if n not in a["scenarios"])]:
        sa = (a["scenarios"].get(name) or {}).get("summary", {})
        sb = (b["scenarios"].get(name) or {}).get("summary", {})
        for key, label, digits in COMPARE_METRICS:
            va, vb = sa.get(key), sb.get(key)
            if va is None and vb is None:
                continue
            factor = f"{vb / va:.2f}×" if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and va else "–"
            lines.append(f"| {name} | {label} | {_fmt(va, digits)} | {_fmt(vb, digits)} | {factor} |")
    lines += ["", "B/A sopra 1: B più alto (meglio per velocità e percentuali, peggio per tempi e memoria)."]
    ratio_values, names = [], []
    for name, result in a["scenarios"].items():
        va = (result.get("summary") or {}).get("gen_tps")
        vb = ((b["scenarios"].get(name) or {}).get("summary") or {}).get("gen_tps")
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and va > 0:
            ratio_values.append(vb / va)
            names.append(name)
    if ratio_values:
        middle = statistics.median(ratio_values)
        lines.append(f"Scrittura, B/A mediano sugli scenari comuni ({', '.join(names)}): {middle:.2f}× "
                     f"({'+' if middle >= 1 else ''}{100 * (middle - 1):.0f}%). Decisione del ciclo 4: almeno 1.30×, "
                     "oppure una quantizzazione migliore a velocità simile.")
    return "\n".join(lines) + "\n"


def write_report(report: Json, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    output.with_suffix(".md").write_text(markdown(report), encoding="utf-8")


def preflight(args: argparse.Namespace) -> Json:
    """What can be measured here, without contacting any model server."""
    probes = Probes(args.process_names or PROCESS_NAMES[args.server])
    result: Json = {"host": host_info(probes), "sample": probes.sample()}
    with tempfile.TemporaryDirectory(prefix="kira-bench-local-", ignore_cleanup_errors=True) as directory:
        root = Path(directory) / "progetto"
        reset_project(root)
        kira = capture_kira_request(root, args.model, args.kira_permission, args.kira_vision)
    result["kira_request"] = {k: v for k, v in kira.items() if k not in ("messages", "tools")}
    return result


# Command line ------------------------------------------------------------------------

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", choices=sorted([*SERVERS, "kira-local"]), default="ollama")
    p.add_argument("--url", default="", help="default: Ollama 127.0.0.1:11434, OpenAI 127.0.0.1:8080")
    p.add_argument("--model", default=DEFAULT_MODEL, help="for kira-local: the name of an Ollama model")
    p.add_argument("--num-ctx", type=int, default=None,
                   help="Ollama num_ctx for every request; kira-local: the context asked to the plan "
                        "(default: the model's own)")
    p.add_argument("--scenarios", default=DEFAULT_SCENARIOS, help=f"among {', '.join(ALL_SCENARIOS)}")
    p.add_argument("--reps", type=int, default=3, help="repetitions of short, kira_tool, prefix_cache, agentic")
    p.add_argument("--long-sizes", default="16000,32000", help="approximate prompt tokens of long")
    p.add_argument("--long-reps", type=int, default=1)
    p.add_argument("--max-tokens", type=int, default=None, help="output limit for every request")
    p.add_argument("--keep-alive", default="10m", help="Ollama keep_alive, as Kira sends it")
    p.add_argument("--temperature", type=float, default=None)
    p.add_argument("--think", choices=("on", "off"), default=None, help="default: what the model does")
    p.add_argument("--kira-permission", default="trusted_host",
                   choices=("read_only", "project_write", "trusted_host", "full_access"))
    p.add_argument("--no-kira-vision", dest="kira_vision", action="store_false",
                   help="capture Kira's request for a model without image input")
    p.add_argument("--process-names", default="", help="server processes whose RAM is sampled")
    p.add_argument("--sample-interval", type=float, default=0.5)
    p.add_argument("--no-memory", action="store_true", help="do not sample VRAM and RAM")
    p.add_argument("--timeout", type=float, default=1800.0, help="seconds without data before giving up")
    p.add_argument("--label", default="")
    p.add_argument("--output", type=Path, default=None, help="report .json (a .md is written next to it)")
    p.add_argument("--compare", nargs=2, type=Path, metavar=("A_JSON", "B_JSON"))
    p.add_argument("--preflight", action="store_true", help="check probes and Kira's request, no server")
    local = p.add_argument_group("kira-local", "Kira Local: engine, plan and manual overrides")
    local.add_argument("--plan-only", action="store_true",
                       help="print Kira Tune's plan and whether it may start; install and start nothing")
    local.add_argument("--n-cpu-moe", type=int, default=None, help="expert layers kept in RAM (overrides the plan)")
    local.add_argument("--ubatch-size", type=int, default=None,
                       help="micro-batch (overrides the plan's 512 or 1024)")
    local.add_argument("--projector", choices=("plan", "gpu", "ram", "off"), default="plan",
                       help="image projector where the plan puts it, forced on the GPU, forced in RAM "
                            "(--no-mmproj-offload) or not loaded")
    local.add_argument("--threads", type=int, default=None, help="CPU threads (default: physical cores)")
    local.add_argument("--mtp", action="store_true", help="load the MTP head for speculative decoding (draft-mtp)")
    local.add_argument("--kira-home", default="", help="Kira profile (default: the app's, where the engine goes)")
    local.add_argument("--ollama-models", default="", help="Ollama's models folder (default: Ollama's own)")
    local.add_argument("--engine-variant", default="", help="force an engine variant, e.g. windows-vulkan-x64")
    local.add_argument("--ollama-url", default="http://127.0.0.1:11434",
                       help="refuse to start while this Ollama keeps a model loaded ('' to skip the check)")
    local.add_argument("--startup-timeout", type=float, default=1200.0, help="seconds to wait for the model load")
    local.add_argument("--llama-log", default="", help="llama-server log (default: next to --output)")
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    args = parser().parse_args(argv)
    args.think = None if args.think is None else args.think == "on"
    args.long_sizes = [int(s) for s in args.long_sizes.split(",") if s.strip()]
    if args.reps < 1 or args.long_reps < 1:
        raise SystemExit("--reps e --long-reps devono essere almeno 1")
    for name in ("n_cpu_moe", "ubatch_size", "threads"):
        value = getattr(args, name)
        if value is not None and value < (0 if name == "n_cpu_moe" else 1):
            raise SystemExit(f"--{name.replace('_', '-')} non valido: {value}")
    if args.output is None and not args.compare:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", args.model)
        args.output = ROOT / "build" / "bench-local" / f"{stamp}-{args.server}-{safe}.json"
    return args


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    if args.compare:
        text = compare(*(json.loads(path.read_text(encoding="utf-8")) for path in args.compare))
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        print(text, end="")
        return 0
    if args.preflight:
        print(json.dumps(preflight(args), ensure_ascii=False, indent=1))
        return 0
    log = lambda text: print(text, flush=True)  # noqa: E731
    refused: tuple[type[BaseException], ...] = ()
    if args.server == "kira-local":
        kl = kira_local_module()
        refused = (kl.LocalRefused, kl.LocalEngineError)
        if args.plan_only:
            try:
                result = kl.plan_only(args, log)
            except refused as exc:
                print(f"Kira Local: {exc}", file=sys.stderr)
                return 3
            return 0 if result["can_start"] else 3
    try:
        report = run(args, log=log)
    except ServerUnavailable as exc:
        print(f"Nessuna misura: {exc}", file=sys.stderr)
        return 2
    except refused as exc:
        print(f"Kira Local non avviato: {exc}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print(f"Interrotto: il server è stato fermato; risultati parziali in {args.output}", file=sys.stderr)
        return 130
    print(markdown(report), end="")
    print(f"Rapporto: {args.output} (e .md)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
