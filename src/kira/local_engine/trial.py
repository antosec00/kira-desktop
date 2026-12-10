"""One measured start of a configuration, for Kira Tune.

For each candidate Kira starts llama-server, sends one fixed request (about 900 tokens to
read, then exactly 128 tokens written: ``ignore_eos``, temperature 0, no prompt cache) and
takes the speeds llama-server itself reports in ``timings`` (``prompt_per_second``,
``predicted_per_second``). Then it stops the server. The request and the answer are not
kept; the server's log goes to its own file, so the chat log is not rotated away.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import time
from typing import Any

import httpx

from kira.domain.paths import Paths
from kira.local_engine import LocalEngineError
from kira.local_engine.supervisor import LlamaServer
from kira.local_engine.tune import Measurement, TuneCandidate

TRIAL_PREDICT = 128
TRIAL_START_TIMEOUT = 300.0
TRIAL_REQUEST_TIMEOUT = 180.0
_OUT_OF_MEMORY = ("out of memory", "failed to allocate", "unable to allocate", "erroroutofdevicememory",
                  "cudamalloc failed", "not enough memory")


def trial_prompt() -> str:
    """The same text for every candidate and every computer: long enough to fill a 512-token micro-batch."""
    lines = [f"Item {index}: Kira measures how quickly this computer reads a prompt and writes an answer."
             for index in range(1, 61)]
    return "\n".join(lines) + "\n\nContinue the list with new items in the same style."


def trial_request(alias: str | None) -> dict[str, Any]:
    return {"model": alias or "model", "messages": [{"role": "user", "content": trial_prompt()}],
            "max_tokens": TRIAL_PREDICT, "temperature": 0, "stream": False, "ignore_eos": True,
            "cache_prompt": False}


def default_trial_log_path(paths: Paths) -> Path:
    return paths.state / "local-engine" / "kira-tune.log"


def _failure(error: LocalEngineError, server: LlamaServer) -> str:
    text = f"{error}\n{server.last_log_lines(40)}".lower()
    if any(marker in text for marker in _OUT_OF_MEMORY):
        return "out_of_memory"
    return "timeout" if error.code == "LOCAL_ENGINE_START_TIMEOUT" else "start_failed"


async def measure_launch(server_path: Path, candidate: TuneCandidate, *, log_path: Path,
                         server_options: dict[str, Any] | None = None,
                         track: Callable[[LlamaServer | None], None] | None = None) -> Measurement:
    """Start ``candidate``, time the fixed request, stop; a failure is a Measurement, not an exception."""
    options = dict(server_options or {})
    options["startup_timeout"] = min(float(options.get("startup_timeout", TRIAL_START_TIMEOUT)),
                                     TRIAL_START_TIMEOUT)
    server = LlamaServer(server_path, candidate.launch, log_path=log_path, **options)
    began = time.monotonic()
    if track:
        track(server)
    try:
        try:
            await server.start()  # on the service's event loop thread, like every start
        except LocalEngineError as exc:
            return Measurement(False, seconds=time.monotonic() - began, error=_failure(exc, server))
        try:
            async with httpx.AsyncClient(base_url=server.base_url, timeout=TRIAL_REQUEST_TIMEOUT,
                                         trust_env=False) as client:
                response = await client.post("/v1/chat/completions", json=trial_request(candidate.launch.alias),
                                             headers={"Authorization": f"Bearer {server.api_key}"})
            timings = response.json().get("timings") if response.status_code == 200 else None
            if not isinstance(timings, dict):
                raise TypeError("no timings")
            prompt = float(timings["prompt_per_second"])
            generation = float(timings["predicted_per_second"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return Measurement(False, seconds=time.monotonic() - began, error="measure_failed")
        if not generation > 0:
            return Measurement(False, seconds=time.monotonic() - began, error="measure_failed")
        return Measurement(True, generation_tps=generation, prompt_tps=max(0.0, prompt),
                           seconds=time.monotonic() - began)
    finally:
        await server.stop()
        if track:
            track(None)
