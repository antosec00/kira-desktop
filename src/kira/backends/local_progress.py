"""Long answers of local models: the silence limit, the visible progress and the length cap.

A local model can work for many minutes on one answer: it reads a long request,
reasons for thousands of tokens, then writes a tool call as long as a whole file.
Ollama streams the reasoning but sends a tool call only when it is complete, so the
connection can stay silent for minutes while the model is working normally.
llama-server (Kira Local and the OpenAI-compatible endpoint) streams the arguments
of a tool call while they are written.

For Ollama, Kira Local and an OpenAI-compatible endpoint on this computer or a
private network:

* **Silence limit** (``local_silence_minutes``, 30 by default, 0 = no limit): how long
  the connection may stay without data before Kira closes the request. Stop always
  works. Cloud providers keep their own timeouts.
* **Progress** while the answer streams, as ``backend.notice`` events with
  ``source: "local_progress"`` and a ``phase``, at most every few seconds:
  ``prompt`` (no token yet, after a minute), ``reasoning`` (tokens counted, the text
  stays private), ``tool_input`` (a tool call being written: tool, file, characters)
  and ``silent`` (no data for a minute after the answer started). The chat's status
  line shows them; nothing is added to the conversation.
* **Length cap** (``local_max_output_tokens``, 32768 by default, reasoning included):
  ``num_predict`` for Ollama, ``max_tokens`` for llama-server. Reaching it ends the
  turn with ``LOCAL_OUTPUT_CAP`` instead of a silent truncation.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from collections.abc import AsyncIterable, AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, TypeVar

import httpx

from kira.domain.contracts import Json, RunContext

SILENCE_SETTING = "local_silence_minutes"
DEFAULT_SILENCE_MINUTES = 30
MAX_SILENCE_MINUTES = 1440
OUTPUT_SETTING = "local_max_output_tokens"
DEFAULT_MAX_OUTPUT_TOKENS = 32_768
MIN_MAX_OUTPUT_TOKENS = 1024
MAX_MAX_OUTPUT_TOKENS = 1_048_576
#: Seconds in a minute of the silence setting (shortened by the tests).
MINUTE = 60.0
#: After this much silence the status line says that the model is still working.
SILENCE_NOTICE_SECONDS = 60.0
#: At most one progress event per phase in this many seconds.
PROGRESS_INTERVAL = 10.0
#: httpx's own read timeout stays a little behind Kira's watch, as a safety net.
HTTP_MARGIN = 30.0
SOURCE = "local_progress"
SILENT_CODE = "LOCAL_MODEL_SILENT"
CAP_CODE = "LOCAL_OUTPUT_CAP"
MAX_PATH_CHARS = 200
_PATH = re.compile(r'"(?:path|file|file_path|filename)"\s*:\s*"((?:[^"\\]|\\.){1,400})"')

T = TypeVar("T")
R = TypeVar("R")


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    return value if type(value) is int and low <= value <= high else default


def silence_minutes(settings: Json) -> int:
    """The configured silence limit in minutes; 0 means no limit."""
    return _bounded_int(settings.get(SILENCE_SETTING), DEFAULT_SILENCE_MINUTES, 0, MAX_SILENCE_MINUTES)


def silence_limit(settings: Json) -> float | None:
    """The silence limit in seconds, or None for no limit."""
    minutes = silence_minutes(settings)
    return minutes * MINUTE if minutes else None


def output_cap(settings: Json) -> int:
    """The most tokens one local answer may generate, reasoning included."""
    return _bounded_int(settings.get(OUTPUT_SETTING), DEFAULT_MAX_OUTPUT_TOKENS,
                        MIN_MAX_OUTPUT_TOKENS, MAX_MAX_OUTPUT_TOKENS)


def local_answer_settings(settings: Json) -> Json:
    """The service settings a local-model turn carries (from Settings → Connections and tool limits)."""
    return {SILENCE_SETTING: silence_minutes(settings), OUTPUT_SETTING: output_cap(settings)}


def read_timeout(limit: float | None) -> float | None:
    """httpx's read timeout for a local answer: behind Kira's watch, or none."""
    return None if limit is None else limit + HTTP_MARGIN


def tool_path(arguments: str) -> str:
    """The file a tool call names, read from its (possibly still incomplete) JSON arguments."""
    found = _PATH.search(arguments[:4096])
    if not found:
        return ""
    try:
        path = json.loads('"' + found.group(1) + '"')
    except ValueError:
        path = found.group(1)
    path = " ".join(str(path).split())
    return path if len(path) <= MAX_PATH_CHARS else "…" + path[-(MAX_PATH_CHARS - 1):]


def _minutes(seconds: float) -> int:
    return max(1, int(seconds // MINUTE)) if seconds >= MINUTE else 0


class LocalSilence(Exception):
    """The local server sent nothing for longer than the configured limit."""

    def __init__(self, label: str, provider: str, seconds: float, *, first_token: bool, phase: str,
                 limit_minutes: int, buffers_tool_calls: bool, tool: str = "") -> None:
        self.label = label
        self.provider = provider
        self.seconds = seconds
        self.first_token = first_token
        self.phase = phase
        self.limit_minutes = limit_minutes
        self.buffers_tool_calls = buffers_tool_calls
        self.tool = tool
        super().__init__(self.text())

    def text(self) -> str:
        waited = f"{self.limit_minutes} min" if self.limit_minutes else f"{int(self.seconds)} s"
        if not self.first_token:
            return (f"{self.label} sent no data for {waited} before the first token: reading a long request "
                    "took longer than Kira's silence limit. Raise the limit in Settings → Connections and "
                    "tool limits, choose a smaller context, or start a new chat.")
        if self.buffers_tool_calls:
            return (f"{self.label} sent nothing for {waited} after it had started answering. The model was "
                    "most likely writing a very long tool call (for example a whole file in one write_file), "
                    f"which {self.label} sends only when it is complete. Ask the model to write large files "
                    "in parts, use Kira Local (preview), which shows tool calls while they are written, or "
                    "raise the silence limit in Settings → Connections and tool limits.")
        return (f"{self.label} sent nothing for {waited} after it had started answering. Stop and send the "
                "request again, or raise the silence limit in Settings → Connections and tool limits.")

    def outcome(self) -> Json:
        return {"error_code": SILENT_CODE, "provider": self.provider, "silence_seconds": int(self.seconds),
                "limit_minutes": self.limit_minutes, "first_token_received": self.first_token,
                "last_phase": self.phase, "tool_calls_buffered": self.buffers_tool_calls,
                **({"tool": self.tool} if self.tool else {})}


def cap_result(label: str, cap: int, terminal: Json, *, tool_input: bool) -> Json:
    """The end of a turn whose answer reached Kira's length cap."""
    output_tokens = terminal.get("eval_count")
    prompt_tokens = terminal.get("prompt_eval_count")
    after = f" after reading {prompt_tokens} tokens" if type(prompt_tokens) is int else ""
    tool_note = ("; the tool call it was writing was not executed" if tool_input else "")
    outcome: Json = {"done_reason": "length", "error_code": CAP_CODE, "max_output_tokens": cap,
                     "output_tokens": output_tokens, "prompt_tokens": prompt_tokens}
    if tool_input:
        outcome["tool_execution"] = "not_started"
    return {"state": "interrupted", "outcome": outcome,
            "error": f"{label} reached Kira's limit of {cap} tokens for one answer (reasoning included){after}: "
                     f"the answer is incomplete{tool_note}. Ask for the work in smaller steps, for example one "
                     "file or one part at a time, or raise the maximum length of an answer in Settings → "
                     "Connections and tool limits."}


def cap_reached(terminal: Json, cap: int | None) -> bool:
    """Whether a "length" stop came from Kira's cap rather than from a full context."""
    generated = terminal.get("eval_count")
    return (cap is not None and terminal.get("done_reason") in {"length", "tool_input_incomplete"}
            and type(generated) is int and generated >= cap)


class LocalActivity:
    """What a local model is doing while one answer streams, and the watch on its silence."""

    def __init__(self, ctx: RunContext | None, *, provider: str, label: str, limit: float | None,
                 buffers_tool_calls: bool, clock: Callable[[], float] = time.monotonic) -> None:
        self.ctx = ctx
        self.provider = provider
        self.label = label
        self.limit = limit
        self.buffers_tool_calls = buffers_tool_calls
        self.clock = clock
        self.started = clock()
        self.last_data = self.started
        self.first_token = False
        self.phase = "prompt"
        self.reasoning_tokens = 0
        self.reasoning_started: float | None = None
        self.tool = ""
        self.path = ""
        self.chars = 0
        self._emitted: tuple[str, float] | None = None
        self._silence_reported = 0.0

    # What arrives ---------------------------------------------------------------------
    async def reasoning(self, text: str) -> None:
        if not text:
            return
        self.first_token = True
        self.phase = "reasoning"
        self.reasoning_tokens += 1
        if self.reasoning_started is None:
            self.reasoning_started = self.clock()
        await self._progress("reasoning")

    def content(self, text: str) -> None:
        if text:
            self.first_token = True
            self.phase = "content"

    async def tool_input(self, name: str, arguments: str) -> None:
        self.first_token = True
        self.phase = "tool_input"
        if name:
            self.tool = name[:128]
        self.chars = len(arguments)
        self.path = tool_path(arguments) or self.path
        await self._progress("tool_input")

    def tool_call(self, name: str) -> None:
        """A complete tool call (Ollama sends only those)."""
        self.first_token = True
        self.phase = "tool_call"
        self.tool = name[:128] if isinstance(name, str) else ""

    # Events -----------------------------------------------------------------------------
    async def _progress(self, phase: str) -> None:
        now = self.clock()
        if self._emitted is not None and self._emitted[0] == phase and now - self._emitted[1] < PROGRESS_INTERVAL:
            return
        self._emitted = (phase, now)
        await self._emit(phase, now)

    async def _emit(self, phase: str, now: float) -> None:
        if self.ctx is None:
            return
        payload: Json = {"source": SOURCE, "phase": phase, "provider": self.provider, "label": self.label}
        if phase == "reasoning":
            seconds = int(now - (self.reasoning_started or now))
            payload.update(tokens=self.reasoning_tokens, seconds=seconds)
            message = f"{self.label} is reasoning: {self.reasoning_tokens} tokens in {seconds} s"
        elif phase == "tool_input":
            payload.update(tool=self.tool, chars=self.chars, **({"path": self.path} if self.path else {}))
            message = (f"{self.label} is writing a {self.tool or 'tool'} call"
                       + (f" ({self.path})" if self.path else "") + f": {self.chars} characters")
        else:
            seconds = int(now - self.last_data)
            payload.update(seconds=seconds, first_token_received=self.first_token,
                           tool_calls_buffered=self.buffers_tool_calls)
            message = (f"{self.label} is still reading the request ({seconds} s without data)"
                       if phase == "prompt" else
                       f"{self.label} has sent nothing for {seconds} s while it keeps working"
                       + (f" ({self.label} sends a tool call only when it is complete)"
                          if self.buffers_tool_calls else ""))
        await self.ctx.emit("backend.notice", {"message": message, **payload})

    async def _silent(self) -> None:
        now = self.clock()
        quiet = now - self.last_data
        if self.limit is not None and quiet >= self.limit:
            raise self.silence(quiet)
        if quiet >= SILENCE_NOTICE_SECONDS and now - self._silence_reported >= MINUTE:
            self._silence_reported = now
            phase = "silent" if self.first_token else "prompt"
            self._emitted = (phase, now)
            await self._emit(phase, now)

    def silence(self, seconds: float | None = None) -> LocalSilence:
        quiet = self.clock() - self.last_data if seconds is None else seconds
        return LocalSilence(self.label, self.provider, quiet, first_token=self.first_token, phase=self.phase,
                            limit_minutes=int(self.limit // MINUTE) if self.limit else 0,
                            buffers_tool_calls=self.buffers_tool_calls, tool=self.tool)

    def _wait(self) -> float:
        """Seconds until the next thing to check: a silence notice or the limit."""
        now = self.clock()
        quiet = now - self.last_data
        targets = [max(SILENCE_NOTICE_SECONDS - quiet, self._silence_reported + MINUTE - now)]
        if self.limit is not None:
            targets.append(self.limit - quiet)
        return min(max(0.01, min(targets)), MINUTE)

    async def _arrival(self, pending: asyncio.Future[T]) -> T:
        """Wait for what the server sends next while reporting the silence; past the limit, stop.

        A ``StopAsyncIteration`` passes through; httpx's own read timeout becomes the silence.
        """
        try:
            while True:
                done, _ = await asyncio.wait({pending}, timeout=self._wait())
                if done:
                    break
                await self._silent()
            try:
                item = pending.result()
            except httpx.ReadTimeout as exc:
                raise self.silence() from exc
        except BaseException:
            if not pending.done():
                pending.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await pending
            raise
        self.last_data = self.clock()
        self._silence_reported = 0.0
        return item

    @contextlib.asynccontextmanager
    async def opened(self, stream: AbstractAsyncContextManager[R]) -> AsyncIterator[R]:
        """Enter ``client.stream(...)`` under the watch: servers send their headers with the first token."""
        response = await self._arrival(asyncio.ensure_future(stream.__aenter__()))
        try:
            yield response
        except BaseException as exc:
            if not await stream.__aexit__(type(exc), exc, exc.__traceback__):
                raise
        else:
            await stream.__aexit__(None, None, None)

    async def watch(self, source: AsyncIterable[T]) -> AsyncIterator[T]:
        """Pass on what the server sends; report long silences and end the wait past the limit."""
        iterator = source.__aiter__()
        while True:
            try:
                item = await self._arrival(asyncio.ensure_future(iterator.__anext__()))
            except StopAsyncIteration:
                return
            yield item
