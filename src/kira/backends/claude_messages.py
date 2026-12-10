"""Claude's Messages format, shared by Claude on Vertex AI and the Claude API.

Both providers speak the same Messages API: the same thinking and effort rules per model,
the same tool definitions and cache breakpoints, the same stream events. Vertex AI sends
the request over plain HTTP (``google_cloud``), the Claude API through Anthropic's library
(``claude_api``); what the request carries and how its stream is read lives here.

Thinking and effort per model (platform.claude.com "Effort", "Adaptive thinking" and
"Models overview", checked 2026-12-04):

- ``mandatory``: thinking cannot be turned off (Opus 5.5 and later, Fable, Mythos); effort
  is the only control, and Kira's "off" runs at ``low``.
- ``between_tools``: Sonnet 5.5 and later turn up-front thinking off with
  ``{"type": "between_tools"}``; ``disabled`` is a 400.
- ``adaptive``: Opus 4.7-5, Sonnet 5, Haiku 5.5 and later; ``disabled`` is accepted.
- ``adaptive_legacy``: Opus/Sonnet 4.6 (adaptive, sampling parameters still accepted).
- ``budget``: earlier models, manual ``budget_tokens``.
"""

from __future__ import annotations

import re
from typing import Any

from kira.domain.request_layout import cache_breakpoint

Json = dict[str, Any]

#: Kira's default cap on one Claude answer when the model reports none.
MAX_CLAUDE_OUTPUT_TOKENS = 32_768
# Claude 4.6 and later: 1M-token context, 128K output (platform.claude.com, "Models overview",
# 2026-12-04).
CLAUDE_CONTEXT_1M = 1_000_000
CLAUDE_OUTPUT_128K = 128_000

CLAUDE_ID = re.compile(r"claude-(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d{1,2}))?(?:[-@]\d{8})?$")


def clean_model_id(model: str) -> str:
    """A model id without the publisher prefixes Vertex AI and some catalogs put before it."""
    clean = model.strip()
    for prefix in ("publishers/google/models/", "publishers/anthropic/models/", "models/", "google/", "anthropic/"):
        if clean.startswith(prefix):
            clean = clean[len(prefix):]
    return clean


def claude_mode(model: str) -> str:
    """How a Claude model takes its thinking settings (see the module docstring)."""
    match = CLAUDE_ID.search(clean_model_id(model).lower())
    if match is None:
        return "budget"
    line, major, minor = match.group(1), int(match.group(2)), int(match.group(3) or 0)
    version = (major, minor)
    if line in {"fable", "mythos"} or (line == "opus" and version >= (5, 5)):
        return "mandatory"
    if line == "sonnet" and version >= (5, 5):
        return "between_tools"
    if ((line == "opus" and version >= (4, 7)) or (line == "sonnet" and version >= (5, 0))
            or (line == "haiku" and version >= (5, 5))):
        return "adaptive"
    if line in {"opus", "sonnet"} and version >= (4, 6):
        return "adaptive_legacy"
    return "budget"


def effort_levels(mode: str) -> tuple[list[str], str]:
    """(effort levels Kira offers, default level) for a thinking mode."""
    if mode == "budget":
        return ["off", "low", "medium", "high", "max"], "medium"
    levels = ["off", "low", "medium", "high", "max"] if mode == "adaptive_legacy" else [
        "off", "low", "medium", "high", "xhigh", "max"]
    if mode == "mandatory":
        levels = levels[1:]
    return levels, "high"


def claude_model_row(model_id: str, name: str, family: str = "anthropic_vertex") -> Json:
    """Catalog row for a Claude model whose limits the provider does not report."""
    mode = claude_mode(model_id)
    if mode == "budget":
        context, output = 200_000, MAX_CLAUDE_OUTPUT_TOKENS
    else:
        context, output = CLAUDE_CONTEXT_1M, CLAUDE_OUTPUT_128K
    levels, default = effort_levels(mode)
    return {
        "id": model_id,
        "name": name,
        "family": family,
        "context_window": context,
        "max_output_tokens": output,
        "input_modalities": ["text", "image"],
        "effort": {"supported_levels": levels, "default_level": default},
    }


def thinking_budget_for_effort(effort: str | None) -> int | None:
    if not effort or effort == "off":
        return 0
    return {
        "low": 2048,
        "medium": 8192,
        "high": 24576,
        "max": 32768,
    }.get(effort)


def claude_thinking(model_id: str, effort: str | None, request_cap: int, mode: str | None = None) -> Json:
    """The request fields that set thinking, effort and sampling for a Claude model.

    Returns a dict with any of ``thinking``, ``output_config`` and ``allow_temperature``.
    Claude 4.7 and later reject ``temperature`` and ``budget_tokens``; Opus 5.5 rejects
    ``thinking: disabled`` at every effort, so "off" becomes the lowest effort there.
    ``mode`` comes from the model's reported capabilities when the provider lists them.
    """
    mode = mode or claude_mode(model_id)
    level = effort if isinstance(effort, str) and effort else None
    if mode == "budget":
        budget = thinking_budget_for_effort(level)
        if budget and budget > 0 and request_cap > budget + 1024:
            return {"thinking": {"type": "enabled", "budget_tokens": budget}}
        return {"allow_temperature": True}
    if mode == "adaptive_legacy":
        if level is None or level == "off":
            return {"allow_temperature": True}
        return {"thinking": {"type": "adaptive"},
                "output_config": {"effort": "max" if level == "xhigh" else level}}
    if level == "off":
        if mode == "mandatory":
            return {"output_config": {"effort": "low"}}
        if mode == "between_tools":
            # Accepted at effort high or below; the model default (high) applies.
            return {"thinking": {"type": "between_tools"}}
        return {"thinking": {"type": "disabled"}}
    fields: Json = {"thinking": {"type": "adaptive", "display": "summarized"}}
    if level is not None:
        fields["output_config"] = {"effort": level}
    return fields


def system_blocks(text: str, ttl: str) -> list[Json]:
    """Kira's instructions as one system block, cached up to its end."""
    return [{"type": "text", "text": text, "cache_control": cache_breakpoint(ttl)}]


def claude_tools(tools: Any, ttl: str, *, eager: bool = False) -> list[Json]:
    """Kira's function tools as Claude tool definitions, cached up to the last one.

    With ``eager`` every tool streams its input as it is generated
    (``eager_input_streaming``): the API no longer validates it, Kira does.
    """
    if not isinstance(tools, list):
        return []
    built: list[Json] = []
    for item in tools:
        if not isinstance(item, dict) or not isinstance(item.get("function"), dict):
            continue
        tool: Json = {
            "name": item["function"]["name"],
            "description": item["function"].get("description", ""),
            "input_schema": item["function"].get("parameters", {"type": "object"}),
        }
        if eager:
            tool["eager_input_streaming"] = True
        built.append(tool)
    if built:
        built[-1] = {**built[-1], "cache_control": cache_breakpoint(ttl)}
    return built


def _count(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


class ClaudeStreamReader:
    """Reads the events of one streamed Messages answer, as decoded JSON records.

    ``read`` returns what the caller shows at once: ``("text", chunk)``,
    ``("thinking", chunk)``, ``("tool_input", index)`` while a tool's input grows,
    ``("error", record)`` for an error event and ``("stop", None)`` at ``message_stop``.
    The blocks keep everything else: thinking with its signature, redacted thinking, the
    tool calls and their raw input.

    ``cumulative_usage``: read the input counts again from ``message_delta``, where the
    Claude API repeats them as running totals (Vertex AI reads them from
    ``message_start`` only).
    """

    def __init__(self, *, cumulative_usage: bool = False) -> None:
        self.cumulative_usage = cumulative_usage
        self.text = ""
        self.thinking = ""
        self.blocks: dict[int, Json] = {}
        self.input_tokens: int | None = None
        self.uncached_input_tokens: int | None = None
        self.cached_input_tokens: int | None = None
        self.cache_creation_input_tokens: int | None = None
        self.cache_creation: Json = {}
        self.output_tokens: int | None = None
        self.stop_reason = ""
        self.stop_details: Json | None = None
        self.stopped = False
        self.model = ""
        self.input_transformations: list[Json] | None = None

    def _input_usage(self, usage: Any) -> None:
        if not isinstance(usage, dict):
            return
        raw_in = _count(usage.get("input_tokens"))
        cache_read = _count(usage.get("cache_read_input_tokens"))
        cache_write = _count(usage.get("cache_creation_input_tokens"))
        if raw_in is not None:
            self.uncached_input_tokens = raw_in
        if cache_read is not None:
            self.cached_input_tokens = cache_read
        if cache_write is not None:
            self.cache_creation_input_tokens = cache_write
        if isinstance(usage.get("cache_creation"), dict):
            self.cache_creation = dict(usage["cache_creation"])
        parts = [value for value in (self.uncached_input_tokens, self.cached_input_tokens,
                                     self.cache_creation_input_tokens) if value is not None]
        self.input_tokens = sum(parts) if parts else None

    def read(self, record: Json, event_type: str = "") -> list[tuple[str, Any]]:
        kind = event_type or str(record.get("type") or "")
        if kind == "message_start":
            message = record.get("message", {})
            if isinstance(message, dict):
                self._input_usage(message.get("usage", {}))
                if isinstance(message.get("model"), str):
                    self.model = message["model"]
                if isinstance(message.get("input_transformations"), list):
                    self.input_transformations = list(message["input_transformations"])
            return []
        if kind == "content_block_start":
            index = record.get("index")
            block = record.get("content_block")
            if type(index) is int and isinstance(block, dict):
                self.blocks[index] = dict(block)
                if block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"]:
                    self.text += block["text"]
                    return [("text", block["text"])]
                if block.get("type") == "tool_use":
                    return [("tool_input", index)]
            return []
        if kind == "content_block_delta":
            index = record.get("index")
            delta = record.get("delta")
            if type(index) is not int or not isinstance(delta, dict):
                return []
            block = self.blocks.get(index)
            dtype = delta.get("type")
            if dtype == "text_delta" and isinstance(delta.get("text"), str):
                value = delta["text"]
                self.text += value
                if block is not None and block.get("type") == "text":
                    block["text"] = str(block.get("text", "")) + value
                return [("text", value)] if value else []
            if dtype == "thinking_delta" and isinstance(delta.get("thinking"), str):
                value = delta["thinking"]
                if block is not None and block.get("type") == "thinking":
                    block["thinking"] = str(block.get("thinking", "")) + value
                if value:
                    self.thinking += value
                    return [("thinking", value)]
                return []
            if dtype == "signature_delta" and isinstance(delta.get("signature"), str):
                if block is not None and block.get("type") == "thinking":
                    block["signature"] = delta["signature"]
                return []
            if dtype == "input_json_delta":
                if block is not None and block.get("type") == "tool_use":
                    block["partial_json"] = block.get("partial_json", "") + str(delta.get("partial_json", ""))
                    return [("tool_input", index)]
            return []
        if kind == "message_delta":
            delta = record.get("delta", {})
            usage = record.get("usage", {})
            self.stop_reason = str(delta.get("stop_reason", "")) if isinstance(delta, dict) else ""
            if isinstance(delta, dict) and isinstance(delta.get("stop_details"), dict):
                self.stop_details = dict(delta["stop_details"])
            self.output_tokens = usage.get("output_tokens") if isinstance(usage, dict) else None
            if self.cumulative_usage:
                self._input_usage(usage)
            if isinstance(record.get("input_transformations"), list):
                self.input_transformations = list(record["input_transformations"])
            return []
        if kind == "error":
            return [("error", record)]
        if kind == "message_stop":
            self.stopped = True
            return [("stop", None)]
        return []

    def usage(self) -> Json:
        """The counts of this answer: input (uncached, cache reads and writes) and output."""
        return {"input_tokens": self.uncached_input_tokens,
                "cache_read_input_tokens": self.cached_input_tokens,
                "cache_creation_input_tokens": self.cache_creation_input_tokens,
                "cache_creation": dict(self.cache_creation),
                "output_tokens": _count(self.output_tokens)}
