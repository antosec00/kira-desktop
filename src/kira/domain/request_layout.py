"""What Kira sends to a model with each request, part by part, and how much it weighs.

Kira's own context reaches providers without a provider thread (Kira Cloud, OpenRouter,
Google Cloud, Ollama) as ordinary messages. ``SuppliedContext`` keeps track of which part
of that text is which, so a request can be broken down without copying the text again.

Order of a request, so that the provider can reuse its prompt cache (and Ollama its KV
cache) from one request to the next:

1. tool definitions and Kira's instructions (system message): the same on every request;
2. the stable context (``PROJECT_CONTEXT_HEADER``): project instructions, identity, notes,
   handoff, copied context, the service data that stays the same for the chat;
3. the history of earlier turns, which only grows at the end;
4. the turn context (``TURN_CONTEXT_HEADER``): service data of the run (identifiers,
   mode, permission, active runs), the anchor of the current request, excerpts of the
   other chats, the saved goal;
5. the current request, then this turn's tool rounds.

The turn context is an ordinary user message placed right before the current request, not
a second system message: some providers and conversions move every system message to the
top, which would put changing data back in front of the history. Earlier turns are rebuilt
from the recorded history, where it never appears, so a request of turn N+1 repeats a
request of turn N byte for byte up to the end of turn N's history, and every tool round
repeats the previous round entirely.

``estimate_request`` weighs a request in UTF-8 bytes per part and converts bytes into an
estimated token count. It is an estimate, not the provider's count: one token every
``BYTES_PER_TOKEN`` bytes of text (a rule of thumb close to what the providers report for
Kira's mix of prose, JSON and code), images from the
pixel size in their header. Message framing, tool-definition formatting added by the
provider and the model's own template are not counted.

When the provider counted the input tokens of the very request that was measured, the
backend records that count on the estimate (``counted_by_provider``): the total shown is
then the provider's, and ``apportion`` spreads it over the parts in proportion to the
estimate. A count that belongs to another request (a retry that changed what was sent) or
that leaves out part of the request (a local model that skips the prefix it reuses) is
not recorded there, and the estimate is shown as it is.

Claude caches only at explicit breakpoints (``mark_cache_breakpoints`` for requests in chat
form, ``mark_block_breakpoints`` for Vertex's block form). They ask for 5 minutes, or for an
hour when the message comes after a pause longer than the life of a 5-minute entry
(``choose_cache_ttl``): every explicit breakpoint of a request asks for the same duration,
and a request-level marker, where the request has one, covers the end of the request and
stays at 5 minutes, after them.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import struct
import time
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kira.domain.contracts import RunContext

Json = dict[str, Any]

#: The message that carries Kira's stable context: project instructions, notes, identity.
PROJECT_CONTEXT_HEADER = "Kira-supplied project context:\n"
#: The message that carries what changes on every request: service data, the anchor of the
#: current request, excerpts of the other chats. It sits right before the current request
#: and is not kept in the history of later turns.
TURN_CONTEXT_HEADER = ("Kira context for the current request (refreshed on every request, "
                       "not kept in the conversation history):\n")
#: How earlier turns' tool results appear in the portable history.
RECORDED_TOOL_PREFIX = "Recorded tool outcome (historical data,"

#: Where a part of Kira's supplied context comes from.
CONTEXT_CATEGORIES = ("project", "other_chats", "service", "history")
#: The parts of a request, in the order they are shown.
CATEGORIES = ("tools", "instructions", "project", "other_chats", "service", "history",
              "history_tool_results", "prompt", "turn", "turn_tool_results", "images")
METHOD = "kira_estimate_v1"
BYTES_PER_TOKEN = 3
#: Image tokens: pixels / 750 (the common rule for large images), within these bounds.
PIXELS_PER_TOKEN = 750
IMAGE_TOKENS_MIN = 85
IMAGE_TOKENS_MAX = 1600
#: An image whose size cannot be read from its header.
IMAGE_TOKENS_UNKNOWN = 1000
#: The provider's input count of the same request, recorded on the estimate.
PROVIDER_INPUT = "provider_input_tokens"
_PNG = b"\x89PNG\r\n\x1a\n"


class SuppliedContext:
    """Kira's supplied context as text, remembering the category of every piece."""

    def __init__(self) -> None:
        self._parts: list[tuple[str, str]] = []

    def add(self, category: str, text: str) -> None:
        if category not in CONTEXT_CATEGORIES:
            raise ValueError(f"Unknown context category: {category}")
        if text:
            self._parts.append((category, text))

    @property
    def text(self) -> str:
        return "".join(text for _, text in self._parts)

    def sizes(self, position: str) -> tuple[tuple[str, str, int], ...]:
        """(position, category, UTF-8 bytes) for each piece, consecutive pieces merged."""
        merged: list[list[Any]] = []
        for category, text in self._parts:
            size = len(text.encode("utf-8"))
            if merged and merged[-1][1] == category:
                merged[-1][2] += size
            else:
                merged.append([position, category, size])
        return tuple((str(p), str(c), int(s)) for p, c, s in merged)


def split_turn_context(supplied: str, turn: str) -> tuple[str, str]:
    """(stable context, turn context) of ``RunContext.supplied_context``."""
    if turn and supplied.endswith(turn):
        return supplied[:len(supplied) - len(turn)], turn
    return supplied, ""


def turn_context_message(turn: str) -> Json:
    return {"role": "user", "content": TURN_CONTEXT_HEADER + turn.lstrip("\n")}


def _utf8(value: str) -> int:
    return len(value.encode("utf-8"))


def _image_tokens(data: str) -> int:
    """Estimated tokens of one base64 image (optionally a data URL)."""
    if data.startswith("data:"):
        data = data.split(",", 1)[-1]
    try:
        head = base64.b64decode(data[:32] + "=" * (-len(data[:32]) % 4), validate=False)
    except (binascii.Error, ValueError):
        return IMAGE_TOKENS_UNKNOWN
    if len(head) >= 24 and head.startswith(_PNG) and head[12:16] == b"IHDR":
        width, height = struct.unpack(">II", head[16:24])
        if width and height:
            return max(IMAGE_TOKENS_MIN, min(IMAGE_TOKENS_MAX, math.ceil(width * height / PIXELS_PER_TOKEN)))
    return IMAGE_TOKENS_UNKNOWN


def _image_data(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        url = value.get("image_url")
        if isinstance(url, dict):
            url = url.get("url")
        if isinstance(url, str):
            return url
    return ""


def _measure(message: Json, attached: Iterable[Any]) -> tuple[int, list[str]]:
    """Text bytes of one message and the images it carries."""
    content = message.get("content")
    size = 0
    images: list[str] = []
    if isinstance(content, str):
        size += _utf8(content)
    elif isinstance(content, list):
        for part in content:
            if not isinstance(part, dict):
                continue
            if isinstance(part.get("text"), str):
                size += _utf8(part["text"])
            elif part.get("type") in {"image_url", "input_image"}:
                images.append(_image_data(part))
    calls = message.get("tool_calls")
    if isinstance(calls, list) and calls:
        size += _utf8(json.dumps(calls, ensure_ascii=False, separators=(",", ":")))
    for image in message.get("images") or ():
        images.append(_image_data(image))
    images.extend(_image_data(image) for image in attached)
    return size, [image for image in images if image]


def _text(message: Json) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part["text"] for part in content
                       if isinstance(part, dict) and isinstance(part.get("text"), str))
    return ""


def _allocate(total: int, parts: list[tuple[str, int]], fallback: str) -> dict[str, int]:
    """Spread a message's bytes over its parts in proportion (headers, compaction)."""
    known = sum(size for _, size in parts)
    if total <= 0:
        return {}
    if known <= 0:
        return {fallback: total}
    result: dict[str, int] = {}
    for category, size in parts:
        result[category] = result.get(category, 0) + total * size // known
    remainder = total - sum(result.values())
    if remainder:
        largest = max(result, key=lambda key: result[key])
        result[largest] += remainder
    return result


def is_turn_context(message: Any) -> bool:
    return (isinstance(message, dict) and message.get("role") == "user"
            and _text(message).startswith(TURN_CONTEXT_HEADER))


def is_project_context(message: Any) -> bool:
    return (isinstance(message, dict) and message.get("role") == "user"
            and _text(message).startswith(PROJECT_CONTEXT_HEADER))


def _is_tool_result(message: Json) -> bool:
    return message.get("role") == "tool" or (
        message.get("role") == "user" and _text(message).startswith(RECORDED_TOOL_PREFIX))


def estimate_request(messages: Any, tools: Any = None, *, prompt: str = "",
                     parts: Iterable[tuple[str, str, int]] = (),
                     run_images: Mapping[str, list[Any]] | None = None) -> Json:
    """Break a chat request (Kira's message form) into parts, in bytes and estimated tokens.

    ``parts`` are the (position, category, bytes) of Kira's supplied context, as in
    ``RunContext.supplied_parts``; ``run_images`` are images attached to user messages by
    their ``run_id`` (Kira Cloud and OpenRouter send them with the message).
    """
    rows = [m for m in messages if isinstance(m, dict)] if isinstance(messages, list) else []
    sizes: dict[str, int] = dict.fromkeys(CATEGORIES, 0)
    tokens: dict[str, int] = dict.fromkeys(CATEGORIES, 0)
    image_count = 0
    if isinstance(tools, list) and tools:
        sizes["tools"] = _utf8(json.dumps(tools, ensure_ascii=False, separators=(",", ":")))
    turn_index = next((i for i, m in enumerate(rows) if is_turn_context(m)), None)
    prompt_index = next((i for i in range(len(rows) - 1, -1, -1)
                         if rows[i].get("role") == "user" and i != turn_index
                         and prompt and _text(rows[i]) == prompt), None)
    if prompt_index is None:
        prompt_index = next((i for i in range(len(rows) - 1, -1, -1)
                             if rows[i].get("role") == "user" and i != turn_index
                             and not is_project_context(rows[i]) and not _is_tool_result(rows[i])),
                            len(rows))
    static_parts = [(c, s) for p, c, s in parts if p == "static" or (p == "turn" and turn_index is None)]
    turn_parts = [(c, s) for p, c, s in parts if p == "turn"]
    images_by_run = run_images or {}
    for index, message in enumerate(rows):
        run_id = message.get("run_id")
        attached = images_by_run.get(run_id, []) if isinstance(run_id, str) and message.get("role") == "user" else []
        size, images = _measure(message, attached)
        for image in images:
            image_count += 1
            sizes["images"] += len(image)
            tokens["images"] += _image_tokens(image)
        role = message.get("role")
        if role == "system":
            share = {"instructions": size}
        elif index == turn_index:
            share = _allocate(size, turn_parts, "service")
        elif is_project_context(message):
            share = _allocate(size, static_parts, "project")
        elif index < prompt_index:
            share = {"history_tool_results" if _is_tool_result(message) else "history": size}
        elif index == prompt_index:
            share = {"prompt": size}
        else:
            share = {"turn_tool_results" if _is_tool_result(message) else "turn": size}
        for category, value in share.items():
            sizes[category] += value
    for category in CATEGORIES:
        if category != "images":
            tokens[category] = math.ceil(sizes[category] / BYTES_PER_TOKEN)
    return {
        "method": METHOD,
        "bytes_per_token": BYTES_PER_TOKEN,
        "bytes": {key: value for key, value in sizes.items() if value},
        "tokens": {key: value for key, value in tokens.items() if value},
        "estimated_tokens": sum(tokens.values()),
        "images": image_count,
    }


def counted_by_provider(estimate: Json | None, input_tokens: Any) -> Json | None:
    """The estimate with the provider's input count of the same request, when there is one.

    Only a backend that sent exactly the request it measured, once, records the count: the
    count of a retry that changed the request, or a sum over several requests, does not
    belong to this estimate.
    """
    if not estimate or type(input_tokens) is not int or input_tokens <= 0:
        return estimate
    return {**estimate, PROVIDER_INPUT: input_tokens}


def apportion(tokens: Mapping[str, Any], total: int) -> dict[str, int]:
    """Spread ``total`` over the parts in proportion to their estimated tokens.

    Largest remainders: whole numbers that add up to ``total`` exactly, none negative; a
    part estimated at zero stays at zero; equal remainders go to the part shown first.
    """
    weights = {key: value for key in CATEGORIES
               if type(value := tokens.get(key)) is int and value > 0}
    known = sum(weights.values())
    if type(total) is not int or total <= 0 or known <= 0:
        return {}
    shares = {key: total * weight // known for key, weight in weights.items()}
    left = total - sum(shares.values())
    # Fewer units are left than parts with a remainder, so a zero part never gets one.
    order = sorted(weights, key=lambda key: (-(total * weights[key] % known), CATEGORIES.index(key)))
    for key in order[:left]:
        shares[key] += 1
    return shares


#: How long Claude keeps a cache entry by default, and the other duration Kira may ask for.
CACHE_TTL_SHORT = "5m"
CACHE_TTL_LONG = "1h"
#: The life of a default (5-minute) cache entry. It runs from the START of the last request
#: that wrote or read the entry, not from its end: the time spent generating counts against it.
SHORT_CACHE_SECONDS = 5 * 60


def clock() -> float:
    """Seconds since the epoch: when a request starts, and when the duration is chosen.

    Wall-clock time, so that a request recorded by an earlier run (or an earlier start of
    the app) can be compared with now.
    """
    return time.time()


def choose_cache_ttl(previous_request_at: float | None, now: float) -> str:
    """How long Claude should keep Kira's explicit cache entries for a new message.

    ``previous_request_at`` is when the chat's last request to the model started. With no
    earlier request the default 5 minutes apply. With one less than ``SHORT_CACHE_SECONDS``
    ago, its entries are still alive and every message refreshes them: 5 minutes cost
    least. After a longer pause they have expired and this message writes them again: then
    it asks for an hour, which costs more to write (2x instead of 1.25x the input price) but
    survives the next pauses of up to an hour. A clock that went back counts as no pause.
    """
    if previous_request_at is None:
        return CACHE_TTL_SHORT
    return CACHE_TTL_LONG if now - previous_request_at >= SHORT_CACHE_SECONDS else CACHE_TTL_SHORT


def message_cache_ttl(ctx: RunContext | None) -> str:
    """The duration chosen for this message: decided at its first request to the model.

    The tool rounds of the same message keep the choice of the first round (it is kept on
    the run's context), so the whole message asks for one duration.
    """
    if ctx is None:
        return CACHE_TTL_SHORT
    if ctx.cache_ttl not in {CACHE_TTL_SHORT, CACHE_TTL_LONG}:
        ctx.cache_ttl = choose_cache_ttl(ctx.previous_request_at, clock())
    return ctx.cache_ttl


def cache_breakpoint(ttl: str = CACHE_TTL_SHORT) -> Json:
    """An explicit cache marker; the 5-minute one stays exactly as it always was."""
    return {"type": "ephemeral", "ttl": CACHE_TTL_LONG} if ttl == CACHE_TTL_LONG else {"type": "ephemeral"}


def _with_breakpoint(message: Json, ttl: str) -> Json:
    content = message["content"]
    if isinstance(content, str):
        return {**message, "content": [{"type": "text", "text": content, "cache_control": cache_breakpoint(ttl)}]}
    parts = list(content)
    parts[-1] = {**parts[-1], "cache_control": cache_breakpoint(ttl)}
    return {**message, "content": parts}


def _markable(message: Json) -> bool:
    content = message.get("content")
    if isinstance(content, str):
        return bool(content)
    return isinstance(content, list) and bool(content) and isinstance(content[-1], dict)


def mark_cache_breakpoints(messages: list[Json], *, stable_context: bool,
                           ttl: str = CACHE_TTL_SHORT, automatic_ttl: str | None = CACHE_TTL_SHORT) -> list[Json]:
    """Explicit cache breakpoints for models that cache only where they are told (Claude).

    One on the last stable block, at the end of the history right before the turn context:
    the next turn repeats the request up to there and finds it in the cache. With
    ``stable_context``, one more on the stable context message, which every later turn
    repeats whatever the history. Only messages with content are marked; nothing else
    changes.

    ``automatic_ttl`` is the duration of the request-level marker sent with these messages
    (None without one). That marker falls on the last block, where an explicit marker of
    another duration is refused: the last message is then never marked.
    """
    turn_index = next((i for i, m in enumerate(messages) if is_turn_context(m)), None)
    marked = set()
    if turn_index is not None:
        for index in range(turn_index - 1, -1, -1):
            candidate = messages[index]
            if candidate.get("role") in {"user", "assistant", "tool"} and _markable(candidate):
                marked.add(index)
                break
            if candidate.get("role") not in {"user", "assistant", "tool"}:
                break
    if stable_context:
        marked.update(i for i, m in enumerate(messages) if is_project_context(m) and _markable(m))
    if automatic_ttl is not None and ttl != automatic_ttl:
        marked.discard(len(messages) - 1)
    return [_with_breakpoint(m, ttl) if i in marked else m for i, m in enumerate(messages)]


def mark_block_breakpoints(messages: list[Json], *, ttl: str = CACHE_TTL_SHORT) -> list[Json]:
    """The same two breakpoints for a request already in Anthropic's block form (Vertex).

    Consecutive messages of one role are merged there, so the turn context can share a
    message with the end of the history: the breakpoint goes on the block right before it.
    """
    blocks = [(mi, bi) for mi, message in enumerate(messages)
              for bi, block in enumerate(message.get("content") or ())
              if isinstance(message.get("content"), list) and isinstance(block, dict)]

    def text(position: tuple[int, int]) -> str:
        value = messages[position[0]]["content"][position[1]].get("text")
        return value if isinstance(value, str) else ""

    marked = {p for p in blocks if text(p).startswith(PROJECT_CONTEXT_HEADER)}
    turn = next((n for n, p in enumerate(blocks) if text(p).startswith(TURN_CONTEXT_HEADER)), None)
    if turn:
        before = blocks[turn - 1]
        if messages[before[0]]["content"][before[1]].get("type") not in {"thinking", "redacted_thinking"}:
            marked.add(before)
    if not marked:
        return messages
    result = []
    for mi, message in enumerate(messages):
        if any(p[0] == mi for p in marked):
            message = {**message, "content": [
                {**block, "cache_control": cache_breakpoint(ttl)} if (mi, bi) in marked else block
                for bi, block in enumerate(message["content"])]}
        result.append(message)
    return result
