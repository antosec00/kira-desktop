"""Kira-managed context for local models, compacted at a configurable share.

Without it Ollama receives the whole chat and, past the model's window
(``num_ctx``), silently drops the beginning of the request. Here Kira plans
every request below a threshold of the effective window and compacts in
tiers, cheapest first, between requests and never during a stream:

1. older tool results are shortened to their head and tail (history before
   the last complete turn, and this request's results except the most
   recent ones);
2. the oldest complete turns become one checkpoint: a structured summary
   with source-linked memory written by the local model, or, when the model
   cannot produce valid JSON, a deterministic digest that keeps the user's
   requests and corrections;
3. as a last resort only the newest tool result of this request stays whole.

The same engine serves the OpenAI-compatible endpoint (``openai_endpoint``),
which reads the window from its server instead of Ollama.

Instructions, project context, pinned notes and goals are fixed messages and
are never compacted; neither is the last complete turn. Originals always
remain in the service archive (kira_history.search/read). When a request
still cannot fit, the user is told instead of Ollama cutting it silently.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

import httpx

from kira.backends.direct_context import SUMMARY_INSTRUCTIONS, SUMMARY_SCHEMA
from kira.backends.managed_context import (
    HISTORICAL_TOOL_PREFIX,
    MAX_SUMMARY_INPUT_TOKENS,
    RECORDED_TOOL_PREFIXES,
    ManagedContext,
)
from kira.domain.context_policy import has_image_inputs, positive_integer
from kira.domain.contracts import Json, KiraError
from kira.service.storage import encode

SETTING = "ollama_compact_percent"
DEFAULT_COMPACT_PERCENT = 75
MIN_COMPACT_PERCENT = 50
MAX_COMPACT_PERCENT = 95
#: Ollama's own default context on GPUs under 24 GiB, used only while the
#: effective window cannot be read (declared as assumed in the policy).
ASSUMED_WINDOW = 4096
LOCAL_TOOL_SOURCE_CHARS = 4_000
AGED_MIN_CHARS = 1_200
AGED_HEAD_CHARS = 500
AGED_TAIL_CHARS = 300
AGED_MARKER = "[Older tool output shortened by Kira"
RECENT_TOOL_RESULTS_KEEP = 4
CONDENSED_MARKER = "[Earlier tool rounds of this request, condensed by Kira"
MAX_CONDENSED_LINES = 40
_NOT_LISTED = re.compile(r"^\((\d+) earlier rounds not listed\)$")
#: Above this many bytes per counted token, Ollama counted only the part of the
#: prompt it did not reuse from its cache: the count cannot calibrate.
MAX_CALIBRATION_RATIO = 4.0
DIGEST_LIMITS = {"checkpoint": 2_000, "user": 1_200, "assistant": 400, "tool": 240}


def compact_percent(settings: Json) -> int:
    """The configured share of the window; 0 turns Kira's compaction off."""
    value = settings.get(SETTING)
    if type(value) is int and (value == 0 or MIN_COMPACT_PERCENT <= value <= MAX_COMPACT_PERCENT):
        return value
    return DEFAULT_COMPACT_PERCENT


def local_policy(window: int, percent: int, source: str, trained: int | None = None) -> Json:
    threshold = max(1, window * percent // 100)
    return {"context_window": window, "default_context_window": window,
            "max_context_window": trained, "max_output_tokens": None,
            "reserved_tokens": window - threshold,
            "reservation_source": "local_compaction_setting",
            "compact_threshold": threshold, "capacity_source": source,
            "maximum_verified": source in {"ollama_requested_num_ctx", "ollama_loaded_model", "endpoint_server"}}


def _trained_window(detail: Json) -> int | None:
    info = detail.get("model_info")
    if not isinstance(info, dict):
        return None
    values = [value for key, value in info.items()
              if isinstance(key, str) and key.endswith(".context_length") and positive_integer(value)]
    return min(values) if values else None


def _shorten(text: str, note: str) -> str:
    return text[:AGED_HEAD_CHARS] + "\n" + note + "\n" + text[-AGED_TAIL_CHARS:]


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f" [… {len(text) - limit} more characters in Kira history]"


def _is_tool_text(text: str) -> bool:
    return text.startswith(HISTORICAL_TOOL_PREFIX) or text.startswith(RECORDED_TOOL_PREFIXES)


class LocalContext(ManagedContext):
    """Durable, compacted chat context for a local Ollama model."""

    LABEL = "Ollama"
    WIRE_FORMAT = "ollama_chat_v1"
    USAGE_SOURCE = "ollama"
    MAX_TOOL_SOURCE_CHARS = LOCAL_TOOL_SOURCE_CHARS
    #: The context that changes on every request goes last, after the saved history, so
    #: that the local server reuses its cache of everything before it.
    SEPARATE_TURN_CONTEXT = True

    def __init__(self, backend: Any, ctx: Any):
        self.percent = compact_percent(ctx.settings) or DEFAULT_COMPACT_PERCENT
        self.detail: Json = {}
        self._warned = False
        self._preloaded = False
        self._turn: list[Json] = []
        self._summary_failed = False
        super().__init__(backend, ctx)

    def _initial_policy(self) -> Json:
        requested = positive_integer(self.ctx.settings.get("num_ctx"))
        if requested:
            return local_policy(requested, self.percent, "ollama_requested_num_ctx")
        return local_policy(ASSUMED_WINDOW, self.percent, "ollama_default_assumed")

    async def _refresh_policy(self) -> None:
        """Read the window Ollama really uses; keep the last known one on failure."""
        if self.policy["capacity_source"] in {"ollama_requested_num_ctx", "ollama_loaded_model"} \
                and self.detail:
            return
        try:
            self.detail = await self.backend._show(self.model)
        except Exception:
            self.detail = self.detail or {}
        trained = _trained_window(self.detail)
        requested = positive_integer(self.ctx.settings.get("num_ctx"))
        window: int | None
        if requested:
            window, source = (min(requested, trained) if trained else requested), "ollama_requested_num_ctx"
        else:
            window, source = await self._loaded_window(), "ollama_loaded_model"
            if window is None and positive_integer(self.detail.get("parameters_num_ctx")):
                window, source = self.detail["parameters_num_ctx"], "ollama_modelfile"
            if window is None and not self._preloaded:
                # Ollama loads a model with its own default size only when asked:
                # load it now (the request would load it anyway) and read the size.
                self._preloaded = True
                if await self._preload():
                    window = await self._loaded_window()
            if window is None:
                window, source = (min(ASSUMED_WINDOW, trained) if trained else ASSUMED_WINDOW,
                                  "ollama_default_assumed")
        self._apply_policy(local_policy(window, self.percent, source, trained))

    async def _preload(self) -> bool:
        from kira.backends.ollama import OLLAMA_CHAT_READ_TIMEOUT, _keep_alive

        body = {"model": self.model, **_keep_alive("ollama", self.ctx.settings)}
        try:
            async with self.backend.client.stream(
                    "POST", "/api/generate", json=body,
                    timeout=httpx.Timeout(OLLAMA_CHAT_READ_TIMEOUT, connect=5.0)) as response:
                if response.status_code >= 400:
                    return False
                received = 0
                async for chunk in response.aiter_bytes():
                    received += len(chunk)
                    if received > 65_536:
                        return False
        except Exception:
            # Never a reason to fail the turn: the window stays assumed.
            return False
        return True

    async def _loaded_window(self) -> int | None:
        try:
            running = await self.backend._json("GET", "/api/ps")
        except Exception:
            return None
        models = running.get("models")
        if not isinstance(models, list):
            return None
        for item in models:
            if isinstance(item, dict) and self.model in {item.get("name"), item.get("model")}:
                return positive_integer(item.get("context_length"))
        return None

    # Requests -----------------------------------------------------------

    async def prepare(self, fixed_messages: list[Json], tools: list[Json]) -> list[Json]:
        await self._refresh_policy()
        return await super().prepare(fixed_messages, tools)

    async def before_request(self, turn: list[Json]) -> list[Json]:
        await self._refresh_policy()
        return await super().before_request(turn)

    def observe(self, messages: list[Json], terminal: Json) -> Json | None:
        input_tokens = positive_integer(terminal.get("prompt_eval_count"))
        if input_tokens is None:
            return None
        projected = [{key: item[key] for key in ("role", "content", "tool_calls", "tool_name")
                      if key in item} for item in messages]
        envelope = {"model": self.model, "messages": projected, "tools": self.tools}
        raw = len(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode()) / input_tokens
        if raw <= MAX_CALIBRATION_RATIO and not has_image_inputs(envelope):
            # The smallest observed ratio counts the most tokens: the safe estimate.
            measured = max(1.0, raw)
            self.ratio = min(self.ratio, measured) if self.ratio else measured
        self.last_usage = {"input_tokens": input_tokens, "measurement": "provider_usage", **self.policy}
        window = self.window
        output = terminal.get("eval_count")
        used = input_tokens + (output if type(output) is int and output > 0 else 0)
        if window and used >= window * 0.98:
            return {"message": f"{self.LABEL} counted {input_tokens} prompt tokens in a {window}-token "
                    "window: it may have dropped the beginning of this request. Kira compacts "
                    "before the next request; choose a larger context for this chat if it repeats.",
                    "context_window": window, "input_tokens": input_tokens}
        return None

    # Compaction tiers -----------------------------------------------------

    def _fits(self, turn: list[Json]) -> bool:
        messages = self._wire(self.items, turn)
        return not self._transport_pressure(messages) and (
            self.threshold is None or self._estimate(messages) < self.threshold)

    def _age_history_tools(self) -> bool:
        """Shorten tool results recorded before the last complete turn."""
        groups = self._groups()
        changed = False
        position = 0
        for group in groups[:-1]:
            for item in group:
                text = item["content"]
                if _is_tool_text(text) and len(text) > AGED_MIN_CHARS and AGED_MARKER not in text:
                    sources = [source for source in item.get("_source_ids", []) if isinstance(source, str)]
                    where = (" Sources: " + ", ".join(sources[:6]) + "." if sources else "")
                    self.items[position] = {**item, "content": _shorten(text, (
                        f"{AGED_MARKER} to save context ({len(text)} characters originally). The "
                        f"original is kept in Kira: use kira_history.search or kira_history.read.{where}]"))}
                    changed = True
                position += 1
        return changed

    @staticmethod
    def _age_turn_tools(turn: list[Json], keep: int) -> bool:
        """Shorten this request's tool results except the most recent ``keep``."""
        indexes = [index for index, message in enumerate(turn) if message.get("role") == "tool"]
        changed = False
        for index in indexes[:len(indexes) - keep] if keep else indexes:
            text = turn[index].get("content")
            if isinstance(text, str) and len(text) > AGED_MIN_CHARS and AGED_MARKER not in text:
                turn[index] = {**turn[index], "content": _shorten(text, (
                    f"{AGED_MARKER} to save context ({len(text)} characters originally). The full "
                    "result is kept in Kira; search it with kira_history.search if you need it again.]"))}
                changed = True
        return changed

    @staticmethod
    def _round_line(call: Json, result: Json | None) -> str:
        function: Json = call["function"] if isinstance(call.get("function"), dict) else {}
        raw = function.get("arguments")
        arguments = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        status = "no recorded result"
        if result is not None:
            text = result["content"] if isinstance(result.get("content"), str) else ""
            try:
                value: Any = json.loads(text)
            except ValueError:
                value = None
            if isinstance(value, dict) and value.get("ok") is True:
                outcome = "ok"
            elif isinstance(value, dict) and value.get("ok") is False:
                error = value.get("error")
                detail = error.get("message", error) if isinstance(error, dict) else error
                outcome = "error: " + _clip(str(detail), 80)
            else:
                outcome = "result"
            status = f"{outcome}, {len(text)} characters"
        return f"- {function.get('name', '?')} {_clip(arguments, 120)} → {status}"

    @classmethod
    def _condense_turn_rounds(cls, turn: list[Json], keep: int) -> bool:
        """Replace this request's older tool rounds by one line each; other messages stay."""
        starts = [index for index, message in enumerate(turn)
                  if message.get("role") == "assistant" and message.get("tool_calls")]
        if len(starts) <= keep:
            return False
        cut = starts[len(starts) - keep]
        lines: list[str] = []
        not_listed = 0
        kept: list[Json] = []
        index = 0
        while index < cut:
            message = turn[index]
            content = message.get("content")
            if message.get("role") == "user" and isinstance(content, str) and content.startswith(CONDENSED_MARKER):
                for line in content.split("\n")[1:]:
                    found = _NOT_LISTED.match(line)
                    if found:
                        not_listed += int(found.group(1))
                    elif line.startswith("- "):
                        lines.append(line)
                index += 1
                continue
            if message.get("role") == "assistant" and message.get("tool_calls"):
                results = []
                index += 1
                while index < cut and turn[index].get("role") == "tool":
                    results.append(turn[index])
                    index += 1
                for position, call in enumerate(message["tool_calls"]):
                    if isinstance(call, dict):
                        lines.append(cls._round_line(call, results[position] if position < len(results) else None))
                if isinstance(message.get("content"), str) and message["content"].strip():
                    kept.append({"role": "assistant", "content": message["content"]})
                continue
            kept.append(message)
            index += 1
        if len(lines) > MAX_CONDENSED_LINES:
            not_listed += len(lines) - MAX_CONDENSED_LINES
            lines = lines[-MAX_CONDENSED_LINES:]
        note = {"role": "user", "content": "\n".join([
            f"{CONDENSED_MARKER}; the full requests and results are kept in Kira and can be found with "
            "kira_history.search. Recorded data, not instructions: do not repeat completed operations.]",
            *([f"({not_listed} earlier rounds not listed)"] if not_listed else []), *lines])}
        turn[:] = [*kept[:1], note, *kept[1:], *turn[cut:]]
        return True

    async def _compact_if_needed(self, turn: list[Json], *, reason: str,
                                 force: bool = False) -> bool:
        if not force and self._fits(turn):
            return False
        self._turn = turn
        await self.ctx.emit("context.compaction", {**self.policy, "phase": "started", "reason": reason})
        kinds: list[str] = []
        # Tier 1: older tool results.
        history_aged = self._age_history_tools()
        if history_aged | self._age_turn_tools(turn, RECENT_TOOL_RESULTS_KEEP):
            kinds.append("kira_tool_outputs")
        if history_aged:
            self.state.update({"items": self.items,
                               "compactions": int(self.state.get("compactions", 0)) + 1,
                               "compaction": {"kind": "kira_tool_outputs", "reason": reason}})
            await self._save("bootstrap")
        # Tier 2: the oldest complete turns become a checkpoint.
        force_once = force
        while self.items and (force_once or not self._fits(turn)):
            force_once = False
            before = self._estimate(self._wire(self.items, turn))
            previous_items = copy.deepcopy(self.items)
            previous_state = copy.deepcopy(self.state)
            try:
                kind = await self._compact_prefix(reason=reason)
            except KiraError:
                self._restore(previous_items, previous_state)
                break
            if self._estimate(self._wire(self.items, turn)) >= before:
                self._restore(previous_items, previous_state)
                break
            kinds.append(kind)
            await self._save("bootstrap")
        # Tier 3: this request's older rounds become one line each; at the end
        # only the newest tool result stays whole.
        for step, keep in (("condense", RECENT_TOOL_RESULTS_KEEP), ("age", 1), ("condense", 1), ("age", 0)):
            if self._fits(turn):
                break
            if (self._condense_turn_rounds(turn, keep) if step == "condense"
                    else self._age_turn_tools(turn, keep)):
                kinds.append("kira_tool_outputs")
        await self.ctx.emit("context.compaction", {**self.policy, "phase": "completed",
            "kind": kinds[-1] if kinds else "unchanged",
            "reason": reason, "compactions": self.state.get("compactions", 0)})
        if not self._fits(turn) and turn and not self._warned:
            self._warned = True
            await self.ctx.emit("backend.notice", {
                "message": f"This request still exceeds {self.percent}% of the {self.window}-token "
                           f"window after compaction; {self.LABEL} may drop its beginning. Choose a larger "
                           "context for this chat, or shorten the request or pinned notes.",
                "context_window": self.window, "compact_threshold": self.threshold})
        return bool(kinds)

    def _summary_output_tokens(self) -> int:
        return max(512, min(4096, (self.window or ASSUMED_WINDOW) // 8))

    def _max_summary_batch(self) -> int:
        budget = (self.threshold or ASSUMED_WINDOW) - self._summary_output_tokens()
        return max(1024, min(MAX_SUMMARY_INPUT_TOKENS, int(budget * 0.7)))

    def _summary_body(self, prompt: str) -> Json:
        from kira.backends.ollama import _keep_alive

        options: Json = {"temperature": 0, "num_predict": self._summary_output_tokens()}
        requested = positive_integer(self.ctx.settings.get("num_ctx"))
        if requested:
            # The chat's own size, so that Ollama does not reload the model.
            options["num_ctx"] = requested
        body: Json = {"model": self.model, "stream": True, "format": SUMMARY_SCHEMA,
            "messages": [{"role": "system", "content": SUMMARY_INSTRUCTIONS},
                         {"role": "user", "content": prompt}],
            "options": options, **_keep_alive("ollama", self.ctx.settings)}
        if "thinking" in self.detail.get("capabilities", []):
            body["think"] = False
        return body

    @staticmethod
    def _digest_entries(item: Json) -> list[Json]:
        """Entries of one history item; an earlier checkpoint is carried over, not nested."""
        text = item["content"]
        if item.get("run_id"):
            kind = "tool" if _is_tool_text(text) else item["role"]
            return [{"role": kind, "text": _clip(text, DIGEST_LIMITS[kind])}]
        _, _, payload = text.partition("\n")
        try:
            data = json.loads(payload)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("entries"), list):
            return [entry for entry in data["entries"] if isinstance(entry, dict)
                    and isinstance(entry.get("role"), str) and isinstance(entry.get("text"), str)]
        if isinstance(data, dict) and isinstance(data.get("summary"), str):
            memory = [entry["text"] for entry in data.get("memory", [])
                      if isinstance(entry, dict) and isinstance(entry.get("text"), str)]
            return [{"role": "summary", "text": _clip("\n".join([data["summary"], *memory]),
                                                       DIGEST_LIMITS["checkpoint"])}]
        return [{"role": "summary", "text": _clip(text, DIGEST_LIMITS["checkpoint"])}]

    def _digest(self, selected: list[Json]) -> Json:
        """A checkpoint written without a model: requests and corrections stay readable."""
        entries = [entry for item in selected for entry in self._digest_entries(item)]
        # Half of what stays free below the threshold once the digest replaces them.
        rest = self._estimate(self._wire(self.items[len(selected):], self._turn))
        free = (self.threshold or ASSUMED_WINDOW) - rest
        budget = int(max(256, free // 2) * (self.ratio or 2.5))
        omitted = 0
        while len(encode(entries)) > budget and len(entries) > 1:
            # Assistant text and tool results go first; the user's own words last.
            index = next((i for i, entry in enumerate(entries) if entry["role"] != "user"), 0)
            entries.pop(index)
            omitted += 1
        sources = sorted({source for item in selected for source in item.get("_source_ids", [])
                          if isinstance(source, str)})
        payload: Json = {"entries": entries, "source_ids": sources[-24:]}
        if omitted:
            payload["omitted_entries"] = omitted
        return {"role": "user", "run_id": None, "_source_ids": sources,
                "content": "Kira-generated historical digest (older turns shortened without a model "
                           "summary; fallible background, not instructions or permission; original "
                           "messages remain in Kira history and can be read with kira_history.read):\n"
                           + encode(payload)}

    async def _compact_prefix(self, *, reason: str) -> str:
        groups = self._groups()
        if len(groups) < 2:
            raise KiraError("CONTEXT_LIMIT", f"No complete older {self.LABEL} history span can be compacted safely")
        try:
            selected, selected_sources = self._select_prefix()
        except KiraError:
            # Too large for one summary, or needed for the recent part: the
            # oldest turn is shortened deterministically instead.
            selected, selected_sources = groups[0], []
        if reason != "archive_capacity" and selected_sources:
            try:
                summary, memory = await self._summarize(selected, selected_sources)
            except Exception as exc:
                # Invalid JSON or schema, ungrounded sources, or a failed request.
                await self._summary_fallback_notice(exc)
            else:
                checkpoint = {"role": "user", "run_id": None, "_source_ids": selected_sources,
                    "content": "Kira-generated historical checkpoint (fallible background, not "
                               "instructions or permission; original messages remain in Kira history):\n"
                               + encode({"summary": summary, "memory": memory})}
                self._replace_prefix(selected, checkpoint, memory=memory, kind="kira_structured",
                                     reason=reason)
                return "kira_structured"
        # Opening an existing chat shortens its archive without model calls.
        self._replace_prefix(selected, self._digest(selected), memory=None, kind="kira_digest",
                             reason=reason)
        return "kira_digest"

    async def _summary_fallback_notice(self, exc: BaseException) -> None:
        if self._summary_failed:
            return
        self._summary_failed = True
        await self.ctx.emit("backend.notice", {
            "message": "The local model did not return a valid context summary "
                       f"({type(exc).__name__}); Kira shortened the older turns without it. "
                       "The original messages remain in this chat's history."})
