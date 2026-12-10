"""The Claude API's chat history: kept "append-only", with Claude's own blocks.

Opus 5.5, Sonnet 5.5, Haiku 5.5 and Fable bind every thinking block to the conversation
that produced it: the ``system`` prompt, the ``tools`` and every earlier message must come
back byte for byte, and the block itself (with its ``signature``) unchanged. Kira's
portable history is rebuilt on every turn and shortens old tool results, so this
provider keeps its own: the messages exactly as they were sent and received, in Claude's
block form, saved with the chat's context state (``direct_context_store``).

- A request is the saved history, then the current turn: its first user message carries
  the turn context (``TURN_CONTEXT_HEADER``) and the request, and the turn's tool rounds
  follow. Each Kira message becomes a Claude message once, when it is first sent, and is
  never rebuilt: a later change to the source (Kira drops old screenshots from the tool
  loop) does not reach messages already sent.
- At the end of the turn the whole turn joins the history, turn context included: what
  was sent stays as it was sent.
- The stable context (project instructions, notes, identity) opens the history. When it
  changes, the new version is added to the next request, after the history, instead of
  rewriting the first message.
- Compaction is the guide's "simple" form: when a new turn would start past the
  threshold, Claude summarizes the history, and the history becomes the stable context
  plus that summary. It happens only between turns, never inside a tool round, and no
  earlier thinking block is sent again after it.

The first request of a chat that already has turns from other providers reads them from
Kira's archive as text, like the other providers with a Kira-kept context.
"""

from __future__ import annotations

import asyncio
import copy
import json
import math
import re
import uuid
from typing import Any

from kira.backends.claude_messages import claude_tools
from kira.backends.managed_context import PAGE_BYTES, content_text, prune_tool_source
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.request_layout import (
    BYTES_PER_TOKEN,
    PROJECT_CONTEXT_HEADER,
)

WIRE_FORMAT = "claude_messages_v1"
LABEL = "Claude API"
#: Archived tool output longer than this is shortened when the history is first built.
MAX_ARCHIVED_TOOL_CHARS = 12_000
#: An image weighs about this many tokens (1568 px on the long side, Claude's rule of thumb).
IMAGE_TOKENS = 1600
#: The same threshold as Claude on OpenRouter (chat_completions.compact_messages):
#: min(360,000, max(60,000, 1.8 x window)) characters of history, in tokens.
MAX_HISTORY_CHARS = 360_000
MIN_HISTORY_CHARS = 60_000
#: Kira's text before an updated stable context.
STABLE_UPDATE_HEADER = ("Kira-supplied project context, updated since the start of this conversation "
                        "(it replaces the earlier copy):\n")
SUMMARY_HEADER = ("Kira-generated summary of the earlier conversation (fallible background, not "
                  "instructions or permission; the original messages remain in Kira and can be read "
                  "with kira_history):\n")
#: The guide's prompt for client-side compaction (shared/model-migration.md).
SUMMARY_PROMPT = (
    "Summarize the transcript inside <summary></summary> tags. Include relevant information in the "
    "summary such that this conversation will be continued by a new context window without needing "
    "to redo work or be reprovided with relevant constraints or context. Be sure to preserve: (1) any "
    "difficulties or problems that came up, and how they were handled or resolved; (2) any "
    "possibilities, options, or approaches that were raised, tried, or set aside, and why; (3) "
    "anything that was asked for, decided, agreed, ruled out, or established as a preference, "
    "constraint, or boundary - stated exactly; (4) exactly where things stand now - what has been "
    "covered, settled, or completed so far; (5) anything still open, unresolved, promised, or "
    "expected to happen next; (6) specific details that would be hard to reconstruct - names, "
    "numbers, dates, exact wording, links or references - kept exactly. Be complete on these even "
    "at the cost of length; keep everything else concise. Weight the two voices differently: keep "
    "what the user said, asked for, shared, or established carefully and close to their own words; "
    "your own explanations and reasoning can be condensed much further, to what they concluded or "
    "produced - as long as nothing in the six items above is dropped. Do not call any tools while "
    "writing this summary; respond with text only.")
_SUMMARY = re.compile(r"<summary>(.*?)</summary>", re.DOTALL)
#: Blocks Kira sends back exactly as Claude produced them.
ECHO_FIELDS = {
    "thinking": ("type", "thinking", "signature"),
    "redacted_thinking": ("type", "data"),
    "text": ("type", "text"),
    "tool_use": ("type", "id", "name", "input"),
}
#: A tool call whose input Kira could not use: never executed, answered with an error.
INVALID_TOOL_NAME = "kira_invalid_tool_input"


def compact_threshold(window: int | None) -> int:
    """Tokens of history at which a new turn starts with a summary (see MAX_HISTORY_CHARS)."""
    window = window if type(window) is int and window > 0 else 200_000
    chars = min(MAX_HISTORY_CHARS, max(MIN_HISTORY_CHARS, int(window * 1.8)))
    return min(chars // BYTES_PER_TOKEN, max(1, window // 2))


def public(message: Json) -> Json:
    """A history message as sent: without Kira's private keys (``_run``, ``_stable_context``)."""
    return {key: value for key, value in message.items() if not key.startswith("_")}


def _text_block(text: str) -> Json:
    return {"type": "text", "text": text}


def echo_blocks(blocks: list[Json]) -> list[Json]:
    """The blocks of an answer as they go back: Claude's fields only, in Claude's order."""
    result = []
    for block in blocks:
        fields = ECHO_FIELDS.get(str(block.get("type")))
        if fields is None:
            continue
        if block.get("type") == "text" and not block.get("text"):
            continue
        result.append({key: copy.deepcopy(block[key]) for key in fields if key in block})
    return result


def _png_block(data: str) -> Json:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}


def _tool_images(images: Any) -> list[Json]:
    from kira.backends.deepseek_account import _tool_image_block
    from kira.backends.ollama import StreamError
    try:
        return [_tool_image_block(image) for image in images] if isinstance(images, list) else []
    except StreamError as exc:
        raise StreamError(f"{LABEL} received an invalid or oversized tool image") from exc


def user_images(images: Any) -> list[Json]:
    """Attached PNG images as Claude image blocks (the same Messages form as DeepSeek's)."""
    from kira.backends.deepseek_account import _attachment_image_block
    from kira.backends.ollama import StreamError
    try:
        return [_attachment_image_block(image) for image in images] if isinstance(images, list) else []
    except StreamError as exc:
        raise StreamError(f"{LABEL} received an invalid or oversized image attachment") from exc


def tool_result(message: Json, invalid: dict[str, str]) -> Json:
    """A Kira tool message as a ``tool_result`` block."""
    identity = str(message.get("tool_call_id") or "")
    content = message.get("content", "")
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    block: Json = {"type": "tool_result", "tool_use_id": identity}
    if identity in invalid:
        # The input never reached the tool: Claude sees what it sent and retries.
        block["content"] = json.dumps({"INVALID_JSON": invalid[identity], "error": (
            "The tool input was incomplete or did not match the tool's schema, so the tool was not "
            "run. Send the call again with complete, valid input.")}, ensure_ascii=False)
        block["is_error"] = True
        return block
    images = _tool_images(message.get("images"))
    block["content"] = [_text_block(text), *images] if images else text
    return block


def assistant_message(message: Json) -> Json | None:
    """A Kira assistant message as Claude's: its own blocks when Claude produced it."""
    blocks = message.get("claude_content")
    if isinstance(blocks, list) and blocks:
        return {"role": "assistant", "content": copy.deepcopy(blocks)}
    content: list[Json] = []
    text = message.get("content")
    if isinstance(text, str) and text:
        content.append(_text_block(text))
    for call in message.get("tool_calls", []) or []:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            continue
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {}
        content.append({"type": "tool_use", "id": str(call.get("id") or f"kira-call-{len(content)}"),
                        "name": function["name"], "input": arguments if isinstance(arguments, dict) else {}})
    return {"role": "assistant", "content": content} if content else None


def is_wire(message: Any) -> bool:
    """A message already in Claude's block form (the history keeps them so)."""
    return (isinstance(message, dict) and message.get("role") in {"user", "assistant"}
            and isinstance(message.get("content"), list)
            and all(isinstance(block, dict) and isinstance(block.get("type"), str) for block in message["content"])
            and "tool_calls" not in message)


def convert(source: list[Json], image_inputs: dict[str, list[Json]] | None = None, *,
            invalid: dict[str, str] | None = None) -> list[Json]:
    """Kira messages as Claude messages, consecutive messages of one role merged.

    Messages already in Claude's form pass through unchanged (without private keys).
    ``invalid`` collects the tool calls whose input was unusable, from the assistant
    messages, so that their results become ``is_error`` results.
    """
    invalid = {} if invalid is None else invalid
    result: list[Json] = []

    def add(message: Json) -> None:
        if result and result[-1]["role"] == message["role"]:
            result[-1]["content"].extend(message["content"])
        else:
            result.append({"role": message["role"], "content": list(message["content"])})

    for message in source:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if is_wire(message):
            add(public(copy.deepcopy(message)))
        elif role == "assistant":
            marked = message.get("claude_invalid")
            if isinstance(marked, dict):
                invalid.update({str(k): str(v) for k, v in marked.items()})
            converted = assistant_message(message)
            if converted is not None:
                add(converted)
        elif role == "tool":
            add({"role": "user", "content": [tool_result(message, invalid)]})
        elif role == "user":
            content = message.get("content")
            blocks: list[Json] = [_text_block(content)] if isinstance(content, str) and content else []
            run = message.get("run_id")
            if isinstance(run, str) and image_inputs:
                blocks.extend(user_images(image_inputs.get(run, [])))
            if blocks:
                add({"role": "user", "content": blocks})
    return result


def split_system(source: Any) -> tuple[str, list[Json]]:
    """(system text, the other messages) of a Kira message list."""
    if not isinstance(source, list):
        raise KiraError("INVALID_CONTEXT", "Invalid provider message history")
    system = [str(item.get("content")) for item in source
              if isinstance(item, dict) and item.get("role") == "system" and isinstance(item.get("content"), str)]
    rest = [item for item in source if not (isinstance(item, dict) and item.get("role") == "system")]
    return "\n\n".join(system), rest


def _weighed(value: Any) -> Any:
    """A copy in which every image weighs IMAGE_TOKENS instead of its pixels' base64."""
    if isinstance(value, list):
        return [_weighed(item) for item in value]
    if isinstance(value, dict):
        if value.get("type") == "image":
            return {"type": "image", "weight": "x" * (IMAGE_TOKENS * BYTES_PER_TOKEN)}
        return {key: _weighed(item) for key, item in value.items()}
    return value


def request_bytes(system: str, tools: list[Json], messages: list[Json]) -> int:
    envelope = {"system": system, "tools": tools, "messages": _weighed(messages)}
    return len(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def flatten(items: list[Json]) -> str:
    """The history as plain text records, for a summary request without tools."""
    lines = []
    for item in items:
        for block in item.get("content", []):
            kind = block.get("type")
            if kind == "text":
                lines.append(f"[{item['role']}] {block['text']}")
            elif kind == "tool_use":
                lines.append(f"[tool call {block.get('name')}] " + json.dumps(block.get("input"), ensure_ascii=False))
            elif kind == "tool_result":
                content = block.get("content")
                text = content if isinstance(content, str) else content_text(content, LABEL)
                lines.append("[tool result] " + text)
    return "\n".join(lines)


class ClaudeConversation:
    """The chat's append-only Claude history, kept across turns (see the module docstring)."""

    SEPARATE_TURN_CONTEXT = True

    def __init__(self, backend: Any, ctx: RunContext):
        self.backend, self.ctx = backend, ctx
        self.model = ctx.model
        self.generation = ctx.session.get("provider_generation", 0)
        self.state: Json = {"schema": 1, "wire_format": WIRE_FORMAT, "account_id": "",
                            "model": self.model, "provider_generation": self.generation,
                            "items": [], "cursor": None, "memory": [], "compactions": 0}
        previous = ctx.context_state
        if (isinstance(previous, dict) and previous.get("wire_format") == WIRE_FORMAT
                and previous.get("model") == self.model
                and previous.get("provider_generation", previous.get("generation")) == self.generation
                and isinstance(previous.get("items"), list)
                and all(is_wire(item) for item in previous["items"])):
            self.state.update(copy.deepcopy(previous))
        self.items: list[Json] = self.state["items"]
        ratio = self.state.get("bytes_per_token")
        self.ratio: float = (float(ratio) if isinstance(ratio, (int, float)) and not isinstance(ratio, bool)
                             and 1.0 <= ratio <= 8.0 else float(BYTES_PER_TOKEN))
        self.system = ""
        self.tools: list[Json] = []
        self.stable = ""
        #: Set by the run loop: the per-request context, one user message.
        self.turn_context: list[Json] = []
        #: The current turn as sent, and how many of its Kira messages it covers.
        self.turn_wire: list[Json] = []
        self.turn_seen = 0
        self.turn_answered = False
        self.invalid: dict[str, str] = {}
        self.window: int | None = None
        self.threshold = compact_threshold(None)
        self.output_limit: int | None = None
        self.last_usage: Json = {}

    # Policy ----------------------------------------------------------------------

    @property
    def policy(self) -> Json:
        return {"context_window": self.window, "max_output_tokens": self.output_limit,
                "reserved_tokens": (self.window - self.threshold) if self.window else None,
                "compact_threshold": self.threshold, "capacity_source": "provider_catalog",
                "reservation_source": "kira_claude_threshold"}

    async def _load_policy(self) -> None:
        detail = await self.backend._show(self.model)
        window = detail.get("context_window")
        self.window = window if type(window) is int and window > 0 else None
        self.threshold = compact_threshold(self.window)
        self.output_limit = self.backend.request_cap(detail, self.ctx)

    # Measures --------------------------------------------------------------------

    def estimate(self, messages: list[Json]) -> int:
        return math.ceil(request_bytes(self.system, self.tools, messages) / self.ratio)

    def observe(self, messages: list[Json], terminal: Json) -> Json | None:
        """Calibrate the estimate with Claude's count of the same request."""
        counted = terminal.get("prompt_eval_count")
        if type(counted) is int and counted > 0:
            system, rest = split_system(messages)
            size = request_bytes(system, self.tools, rest)
            self.ratio = max(1.0, min(8.0, size / counted))
            self.last_usage = {"input_tokens": counted, "measurement": "provider_usage", **self.policy}
        return None

    async def _status(self, messages: list[Json]) -> None:
        await self.ctx.emit("context.status", {**self.policy,
            "estimated_tokens": self.estimate(messages), "preflight_input_tokens": None,
            "input_tokens": self.last_usage.get("input_tokens"),
            "measurement": "estimate_calibrated_by_provider_usage" if self.last_usage else "estimate",
            "compactions": self.state.get("compactions", 0), "status": "idle",
            "strategy": "claude_append_only", "history_mode": "durable_compacted_context"})

    # Saving ----------------------------------------------------------------------

    async def _save(self, boundary: str) -> None:
        if self.ctx.context_save is None:
            return
        payload = {**self.state, "items": copy.deepcopy(self.items), "wire_format": WIRE_FORMAT,
                   "cursor": self.state.get("cursor"), "compactions": self.state.get("compactions", 0),
                   "bytes_per_token": self.ratio, "policy": self.policy,
                   "measurement": self.last_usage, "boundary": boundary}
        saved = await self.ctx.context_save(payload)
        self.state = {**saved, "wire_format": WIRE_FORMAT}
        self.state.pop("compaction", None)
        self.items = self.state["items"]

    # Building the history ---------------------------------------------------------

    def _latest_stable(self) -> str | None:
        for item in reversed(self.items):
            if isinstance(item.get("_stable_context"), str):
                return str(item["_stable_context"])
        return None

    def _opening(self) -> list[Json]:
        """The first message of a new history: the stable context."""
        if not self.stable:
            return []
        return [{"role": "user", "content": [_text_block(self.stable)], "_stable_context": self.stable}]

    async def prepare(self, fixed_messages: list[Json], tools: list[Json]) -> list[Json]:
        """Read the fixed part of the request and the chat's archive not yet in the history."""
        system = [str(m["content"]) for m in fixed_messages if m.get("role") == "system"]
        stable = [str(m["content"]) for m in fixed_messages if m.get("role") == "user"]
        self.system = "\n\n".join(system)
        self.stable = "\n\n".join(stable)
        self.tools = claude_tools(tools, "5m", eager=True)
        await self._load_policy()
        if not self.items:
            self.items.extend(self._opening())
        if self.ctx.context_page is None:
            raise KiraError("CONTEXT_UNAVAILABLE", f"{LABEL} history archive is unavailable")
        cursor = self.state.get("cursor")
        while True:
            if self.ctx.cancel.is_set():
                raise asyncio.CancelledError
            page = await self.ctx.context_page({"after": cursor, "limit_bytes": PAGE_BYTES})
            groups = page.get("groups")
            if not isinstance(groups, list):
                raise KiraError("INVALID_CONTEXT", f"{LABEL} context archive returned an invalid page")
            for group in groups:
                if not isinstance(group, dict) or not isinstance(group.get("items"), list):
                    raise KiraError("INVALID_CONTEXT", f"{LABEL} context archive returned an invalid record")
                for item in group["items"]:
                    if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                        raise KiraError("INVALID_CONTEXT", f"{LABEL} archive contains unsupported history")
                    text = prune_tool_source(content_text(item.get("content"), LABEL),
                                             MAX_ARCHIVED_TOOL_CHARS, LABEL)
                    if text:
                        self.items.append({"role": item["role"], "content": [_text_block(text)],
                                           "_run": str(group.get("run_id") or "")})
                cursor = group.get("cursor", cursor)
                self.state["cursor"] = cursor
            next_cursor = page.get("next_cursor", cursor)
            if page.get("has_more") and next_cursor == cursor and not groups:
                raise KiraError("INVALID_CONTEXT", f"{LABEL} archive cursor did not advance")
            cursor = next_cursor
            self.state["cursor"] = cursor
            if not page.get("has_more"):
                break
        await self._save("bootstrap")
        return self.items

    def _turn_opening(self, turn: list[Json]) -> Json:
        """The first user message of the turn: updated stable context, turn context, request."""
        blocks: list[Json] = []
        marker: Json = {}
        latest = self._latest_stable()
        if self.stable and latest is not None and self.stable != latest:
            text = self.stable[len(PROJECT_CONTEXT_HEADER):] if self.stable.startswith(PROJECT_CONTEXT_HEADER) else self.stable
            blocks.append(_text_block(STABLE_UPDATE_HEADER + text))
            marker["_stable_context"] = self.stable
        elif self.stable and latest is None:
            blocks.append(_text_block(self.stable))
            marker["_stable_context"] = self.stable
        for message in self.turn_context:
            content = message.get("content")
            if isinstance(content, str) and content:
                blocks.append(_text_block(content))
        first = turn[0] if turn else {"role": "user", "content": ""}
        prompt = first.get("content")
        if isinstance(prompt, str) and prompt:
            blocks.append(_text_block(prompt))
        blocks.extend(user_images(self.ctx.image_inputs.get(self.ctx.run_id, [])))
        if not blocks:
            blocks.append(_text_block("Continue."))
        return {"role": "user", "content": blocks, **marker}

    def _extend_turn(self, turn: list[Json]) -> None:
        """Freeze the Kira messages of this turn not yet sent, merging those of one role."""
        if self.turn_seen == 0 and turn:
            self.turn_wire.append(self._turn_opening(turn))
            self.turn_seen = 1
        fresh = convert(turn[self.turn_seen:], None, invalid=self.invalid)
        if any(message["role"] == "assistant" for message in fresh):
            self.turn_answered = True
        self.turn_wire.extend(fresh)
        self.turn_seen = len(turn)

    def wire(self) -> list[Json]:
        return [public(item) for item in self.items] + [public(item) for item in self.turn_wire]

    async def before_request(self, turn: list[Json]) -> list[Json]:
        if self.turn_seen == 0:
            # Between turns: the only place where Kira compacts.
            opening = [self._turn_opening(turn)] if turn else []
            if self.estimate([*map(public, self.items), *map(public, opening)]) >= self.threshold:
                await self.compact(reason="capacity")
        self._extend_turn(turn)
        messages = [{"role": "system", "content": self.system}, *self.wire()]
        await self._status(messages[1:])
        return messages

    async def compact_for_overflow(self, turn: list[Json]) -> None:
        if self.turn_answered:
            raise KiraError("CONTEXT_LIMIT", f"The {LABEL} context is full in the middle of a tool round; "
                            "Kira compacts only between turns. Start a new message to continue.")
        self.turn_wire, self.turn_seen = [], 0
        await self.compact(reason="context_overflow")

    async def complete(self, turn: list[Json]) -> None:
        """The finished turn joins the history exactly as it was sent and received."""
        self._extend_turn(turn)
        for message in self.turn_wire:
            message["_run"] = self.ctx.run_id
        self.items.extend(self.turn_wire)
        self.turn_wire, self.turn_seen, self.turn_answered = [], 0, False
        await self._save("response_complete")

    # Compaction ---------------------------------------------------------------------

    async def compact(self, *, reason: str) -> None:
        """The simple form: summary of the whole history, then the new turn."""
        if not any(item.get("role") == "assistant" for item in self.items):
            raise KiraError("CONTEXT_LIMIT", f"The current {LABEL} request alone exceeds the safe context budget")
        before = self.estimate([public(item) for item in self.items])
        await self.ctx.emit("context.compaction", {**self.policy, "phase": "started", "reason": reason})
        summary = await self.backend.summarize(self.ctx, self.system, self.tools,
                                               [public(item) for item in self.items], self)
        previous = copy.deepcopy(self.items)
        self.items = [*self._opening(), {"role": "user", "content": [_text_block(SUMMARY_HEADER + summary)],
                                         "_summary": True}]
        after = self.estimate([public(item) for item in self.items])
        if after >= before:
            self.items = previous
            raise KiraError("COMPACTION_NO_REDUCTION", f"{LABEL} compaction did not reduce the context; "
                            "original history is preserved")
        self.state.update({"items": self.items, "compactions": int(self.state.get("compactions", 0)) + 1,
                           "compaction": {"kind": "claude_summary", "reason": reason}})
        await self._save("bootstrap")
        await self.ctx.emit("context.compaction", {**self.policy, "phase": "completed",
                                                   "kind": "claude_summary", "reason": reason,
                                                   "compactions": self.state.get("compactions", 0)})

    async def compact_now(self) -> Json:
        """Manual compaction (Context and memory → Compact now)."""
        await self.prepare([], [])
        before = self.estimate([public(item) for item in self.items])
        if not any(item.get("role") == "assistant" for item in self.items):
            return {"compacted": False, "method": "claude_summary", "before_tokens": before, "after_tokens": before}
        await self.compact(reason="manual")
        after = self.estimate([public(item) for item in self.items])
        return {"compacted": after < before, "method": "claude_summary",
                "before_tokens": before, "after_tokens": after}


def summary_text(text: str) -> str:
    """The summary inside Claude's <summary> tags (the whole text when there are none)."""
    found = _SUMMARY.search(text)
    value = (found.group(1) if found else text).strip()
    if not value:
        raise KiraError("INVALID_CONTEXT", f"{LABEL} returned an empty summary; original history is preserved")
    return value


def measurement_id() -> str:
    return str(uuid.uuid4())
