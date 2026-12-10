"""OpenAI Chat Completions, shared by Kira's HTTP providers.

Several providers speak the same streamed wire format: OpenRouter, the
generic OpenAI-compatible endpoint (llama-server, LM Studio, Jan, vLLM) and,
later, Kira Local. What they share lives here:

- the translation of Kira's message history and tools into the request;
- the bounding of old tool outputs by characters, for providers whose
  context Kira does not manage;
- the reading of the SSE stream: text, reasoning (``reasoning``,
  ``reasoning_content``, ``reasoning_details``), tool calls that arrive in
  pieces, ``usage`` and ``finish_reason``;
- bounded, redacted error details and the recognition of a full context.

Each provider keeps its own request options, retries and account handling.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from kira.backends.ollama import StreamError
from kira.domain.contracts import Json, RunContext

PNG_DATA_URL = "data:image/png;base64,"
MAX_IMAGE_BASE64_CHARS = 12_000_000
MAX_ERROR_BODY_BYTES = 65_536
MAX_STREAM_RECORD_BYTES = 1_048_576
RECORDED_TOOL_OUTCOME = "Recorded tool outcome (historical data,"
#: Error texts with which servers reject a request that does not fit the model's context.
CONTEXT_OVERFLOW_TERMS = (
    "context length exceeded",
    "context_length_exceeded",
    "context window exceeded",
    "maximum context length",
    "context limit exceeded",
    "input tokens exceed",
    "prompt is too long",
    "maximum prompt length",
    "prompt token count exceeds",
    "too many input tokens",
    # llama-server: "the request exceeds the available context size" (exceed_context_size_error).
    "exceeds the available context size",
    "exceed_context_size_error",
)


# Errors -------------------------------------------------------------------


def safe_error_detail(body: bytes, secret: str = "") -> str:
    """Extract bounded error code/type/message/metadata from a Chat Completions error body."""
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError):
        text = body.decode("utf-8", errors="ignore").strip()
        if secret:
            text = text.replace(secret, "[redacted]")
        return " ".join(text.split())[:360]
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error", payload)
    if isinstance(error, str):
        # Some servers answer {"error": "text"}.
        error = {"message": error}
    if not isinstance(error, dict):
        return ""
    parts: list[str] = []
    for key in ("code", "type", "message"):
        value = error.get(key)
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            continue
        cleaned = " ".join(str(value).split())
        if secret:
            cleaned = cleaned.replace(secret, "[redacted]")
        cleaned = cleaned[:300]
        if cleaned:
            parts.append(f"{key}={cleaned}" if key != "message" else cleaned)
    metadata = error.get("metadata")
    if isinstance(metadata, dict):
        raw_meta = metadata.get("raw") or metadata.get("provider_name")
        if isinstance(raw_meta, str) and raw_meta.strip():
            cleaned_meta = " ".join(raw_meta.split())
            if secret:
                cleaned_meta = cleaned_meta.replace(secret, "[redacted]")
            parts.append(f"upstream={cleaned_meta[:240]}")
    return "; ".join(parts)[:720]


def confirmed_context_overflow(body: bytes) -> bool:
    """Whether an error body says that the request does not fit the model's context."""
    text = body.decode("utf-8", errors="ignore").casefold()
    return any(term in text for term in CONTEXT_OVERFLOW_TERMS)


async def read_error_body(response: httpx.Response) -> bytes:
    """The first 64 KiB of an error response."""
    error_body = bytearray()
    async for chunk in response.aiter_bytes():
        error_body.extend(chunk[: max(0, MAX_ERROR_BODY_BYTES + 1 - len(error_body))])
        if len(error_body) > MAX_ERROR_BODY_BYTES:
            break
    return bytes(error_body[:MAX_ERROR_BODY_BYTES])


async def cancelable_sleep(seconds: float, ctx: RunContext | None) -> bool:
    """Wait, unless the run is cancelled first; returns whether the wait completed."""
    if seconds <= 0:
        return True
    deadline = time.monotonic() + seconds
    while True:
        if ctx is not None and ctx.cancel.is_set():
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        await asyncio.sleep(min(0.25, remaining))


# Requests -------------------------------------------------------------------


def _message_serialized_chars(msg: Json) -> int:
    content = msg.get("content", "")
    total = len(content) if isinstance(content, str) else len(json.dumps(content, ensure_ascii=False))
    tool_calls = msg.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        total += len(json.dumps(tool_calls, ensure_ascii=False))
    return total


def compact_messages(source: Any, max_chars: int = 240_000) -> list[Json]:
    """Bound historical tool outputs so the history fits the selected model's context window.

    For providers whose context Kira does not manage: the last messages stay whole,
    older tool outputs and then older messages keep only their head and tail.
    """
    if not isinstance(source, list):
        return []
    cloned: list[Json] = [dict(m) for m in source if isinstance(m, dict)]
    total = sum(_message_serialized_chars(m) for m in cloned)
    if total <= max_chars:
        return cloned

    non_system_indices = [i for i, m in enumerate(cloned) if m.get("role") != "system"]
    protected_tail = set(non_system_indices[-6:])

    for idx in non_system_indices:
        if total <= max_chars:
            break
        if idx in protected_tail:
            continue
        msg = cloned[idx]
        role = msg.get("role")
        content = msg.get("content")
        if role == "tool" and isinstance(content, str) and len(content) > 1200:
            saved = len(content) - 1050
            cloned[idx] = {
                **msg,
                "content": content[:800] + "\n...[truncated historical tool output]...\n" + content[-200:],
            }
            total -= saved
        elif (
            role == "user"
            and isinstance(content, str)
            and content.startswith(RECORDED_TOOL_OUTCOME)
            and len(content) > 1200
        ):
            saved = len(content) - 1050
            cloned[idx] = {
                **msg,
                "content": content[:800] + "\n...[truncated historical tool outcome]...\n" + content[-200:],
            }
            total -= saved

    if total <= max_chars:
        return cloned

    protected_tail_strict = set(non_system_indices[-4:])
    for idx in non_system_indices:
        if total <= max_chars:
            break
        if idx in protected_tail_strict:
            continue
        msg = cloned[idx]
        content = msg.get("content")
        if isinstance(content, str) and len(content) > 500:
            saved = len(content) - 420
            cloned[idx] = {**msg, "content": content[:320] + "\n...[compacted]...\n" + content[-80:]}
            total -= saved
    return cloned


def attachment_image_part(image: Any, label: str) -> Json:
    if (
        not isinstance(image, dict)
        or image.get("type") != "input_image"
        or not isinstance(image.get("image_url"), str)
        or not image["image_url"].startswith(PNG_DATA_URL)
    ):
        raise StreamError(f"{label} received an invalid Kira image attachment")
    data = image["image_url"][len(PNG_DATA_URL) :]
    if len(data) > MAX_IMAGE_BASE64_CHARS:
        raise StreamError(f"{label} image attachment exceeds size limit")
    return {"type": "image_url", "image_url": {"url": image["image_url"], "detail": "auto"}}


def tool_image_part(image: Any, label: str) -> Json:
    data = image[len(PNG_DATA_URL) :] if isinstance(image, str) and image.startswith(PNG_DATA_URL) else image
    if not isinstance(data, str) or not data or len(data) > MAX_IMAGE_BASE64_CHARS:
        raise StreamError(f"{label} received an invalid or oversized Kira tool image")
    try:
        base64.b64decode(data, validate=True)
    except ValueError as exc:
        raise StreamError(f"{label} received an invalid Kira tool image") from exc
    return {"type": "image_url", "image_url": {"url": f"{PNG_DATA_URL}{data}", "detail": "auto"}}


def bind_active_prompt(source: Any, ctx: RunContext, label: str) -> list[Json]:
    """Mark the user turn of this run, so that its image attachments go with it."""
    if not isinstance(source, list):
        raise StreamError("Invalid provider message history")
    for index in range(len(source) - 1, -1, -1):
        message = source[index]
        if (
            isinstance(message, dict)
            and message.get("role") == "user"
            and "run_id" not in message
            and message.get("content") == ctx.prompt
        ):
            return [*source[:index], {**message, "run_id": ctx.run_id}, *source[index + 1 :]]
    raise StreamError(f"{label} image inputs have no matching user turn")


def chat_messages(
    source: Any,
    image_inputs: dict[str, list[Json]],
    *,
    vision: bool = True,
    label: str = "Chat Completions",
    call_prefix: str = "call",
) -> tuple[list[Json], str]:
    """Translate Kira's internal message history to the Chat Completions format.

    Returns the messages and, apart, the joined system text: each provider decides
    how to send it. ``reasoning_details`` of an earlier answer go back untouched.
    """
    if not isinstance(source, list):
        raise StreamError("Invalid provider message history")
    system_parts: list[str] = []
    result: list[Json] = []
    pending_ids: dict[str, list[str]] = {}

    for message in source:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = message.get("content", "")
        if role == "system":
            if isinstance(content, str) and content.strip():
                system_parts.append(content)
            continue
        if role == "assistant":
            out_calls: list[Json] = []
            for idx, call in enumerate(message.get("tool_calls", [])):
                if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                    continue
                fn = call["function"]
                name = fn.get("name")
                args = fn.get("arguments", {})
                if not isinstance(name, str) or not name:
                    continue
                call_id = call.get("id")
                if not isinstance(call_id, str) or not call_id:
                    call_id = f"{call_prefix}-call-{len(result)}-{idx}"
                args_str = (
                    args
                    if isinstance(args, str)
                    else json.dumps(args if isinstance(args, dict) else {}, ensure_ascii=False)
                )
                out_calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {"name": name, "arguments": args_str},
                    }
                )
                pending_ids.setdefault(name, []).append(call_id)
            text_str = content if isinstance(content, str) else ""
            if not text_str and not out_calls:
                continue
            asst_msg: Json = {"role": "assistant", "content": text_str}
            if out_calls:
                asst_msg["tool_calls"] = out_calls
            reasoning_details = message.get("reasoning_details")
            if isinstance(reasoning_details, list) and reasoning_details:
                asst_msg["reasoning_details"] = reasoning_details
            result.append(asst_msg)
        elif role == "tool":
            name = message.get("tool_name")
            if not isinstance(name, str) or not name:
                continue
            call_id = message.get("tool_call_id")
            candidates = pending_ids.get(name, [])
            if not isinstance(call_id, str) or not call_id:
                call_id = candidates.pop(0) if candidates else f"{call_prefix}-tool-{len(result)}"
            elif call_id in candidates:
                candidates.remove(call_id)
            value = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            images = message.get("images", [])
            image_parts = (
                [tool_image_part(img, label) for img in images]
                if (vision and isinstance(images, list) and images)
                else []
            )
            tool_content: str | list[Json] = (
                [{"type": "text", "text": value}, *image_parts] if image_parts else value
            )
            result.append({"role": "tool", "tool_call_id": call_id, "content": tool_content})
        elif role == "user":
            if isinstance(content, str):
                run_id = message.get("run_id")
                images = image_inputs.get(run_id, []) if (vision and isinstance(run_id, str)) else []
                if images:
                    parts: list[Json] = []
                    if content:
                        parts.append({"type": "text", "text": content})
                    parts.extend(attachment_image_part(img, label) for img in images)
                    result.append({"role": "user", "content": parts})
                elif content:
                    result.append({"role": "user", "content": content})

    if not result:
        result.append({"role": "user", "content": "Continue."})
    return result, "\n\n".join(system_parts)


def tool_definitions(tools: Any) -> list[Json]:
    """Kira's tool schemas as Chat Completions ``tools``."""
    if not isinstance(tools, list):
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": item["function"]["name"],
                "description": item["function"].get("description", ""),
                "parameters": item["function"].get("parameters", {"type": "object"}),
            },
        }
        for item in tools
        if isinstance(item, dict) and isinstance(item.get("function"), dict)
    ]


# Streaming ------------------------------------------------------------------


def merge_reasoning_detail(accumulated: list[Json], item: Json) -> None:
    """Merge a streamed ``reasoning_details`` delta into accumulated blocks."""
    rtype = item.get("type")
    if not isinstance(rtype, str):
        return
    rindex = item.get("index") if isinstance(item.get("index"), int) else 0
    existing = next(
        (b for b in accumulated if b.get("type") == rtype and b.get("index", 0) == rindex),
        None,
    )
    if existing is None:
        entry: Json = {"type": rtype, "index": rindex}
        for k in ("id", "format", "signature"):
            if isinstance(item.get(k), str) and item.get(k):
                entry[k] = item[k]
        if rtype == "reasoning.text":
            entry["text"] = str(item.get("text") or "")
        elif rtype == "reasoning.summary":
            entry["summary"] = str(item.get("summary") or "")
        elif rtype == "reasoning.encrypted":
            entry["data"] = str(item.get("data") or "")
        accumulated.append(entry)
        return
    for k in ("id", "format", "signature"):
        if isinstance(item.get(k), str) and item.get(k):
            existing[k] = item[k]
    if rtype == "reasoning.text" and isinstance(item.get("text"), str):
        existing["text"] = existing.get("text", "") + item["text"]
    elif rtype == "reasoning.summary" and isinstance(item.get("summary"), str):
        existing["summary"] = existing.get("summary", "") + item["summary"]
    elif rtype == "reasoning.encrypted" and isinstance(item.get("data"), str):
        existing["data"] = existing.get("data", "") + item["data"]


class ChatCompletionsStream:
    """One streamed answer: what arrived, the events it published, and the final message.

    Create one per request and call :meth:`reset` before each attempt; the
    "reasoning requested" status is announced once across attempts.
    """

    def __init__(self, *, provider: str, label: str, ctx: RunContext | None, item_id: str | None,
                 call_prefix: str = "call", secret: str = "", activity: Any = None) -> None:
        self.provider = provider
        #: A local model's progress and silence watch (``local_progress.LocalActivity``), or None.
        self.activity = activity
        self.label = label
        self.ctx = ctx
        self.item_id = item_id
        self.call_prefix = call_prefix
        self.secret = secret
        self.summary_item_id = f"{item_id}:summary" if item_id else None
        self.summary_status_emitted = False
        self.reset()

    def reset(self) -> None:
        self.text = ""
        self.thought_text = ""
        self.reasoning_details: list[Json] = []
        self.fragmented_calls: dict[int, Json] = {}
        self.input_tokens: int | None = None
        self.cached_input_tokens: int | None = None
        self.output_tokens: int | None = None
        self.reasoning_output_tokens: int | None = None
        self.total_tokens: int | None = None
        self.finish_reason = ""
        self.total_bytes = 0
        #: Whether text, reasoning or a tool call arrived (not only keep-alives).
        self.received = False

    def error_message(self, error: Json) -> str:
        message = str(error.get("message") or f"{self.label} stream error")
        if self.secret:
            message = message.replace(self.secret, "[redacted]")
        return message

    def stream_error(self, error: Json) -> None:
        """The default for an ``error`` record inside the stream."""
        raise StreamError(f"{self.label} stream error: {self.error_message(error)[:360]}")

    async def read(
        self,
        response: httpx.Response,
        *,
        limit_bytes: int,
        on_comment: Callable[[], None] | None = None,
        on_error: Callable[[Json], None] | None = None,
    ) -> None:
        """Read SSE records until ``[DONE]`` or the end of the response.

        ``on_comment`` runs for every keep-alive comment and may raise to bound the wait for
        the first token; ``on_error`` must raise for an error record.
        """
        ctx = self.ctx
        data_lines: list[str] = []
        lines = response.aiter_lines()
        if self.activity is not None:
            lines = self.activity.watch(lines)
        async for line in lines:
            if ctx is not None and ctx.cancel.is_set():
                raise asyncio.CancelledError
            if len(line.encode("utf-8")) > MAX_STREAM_RECORD_BYTES:
                raise StreamError(f"{self.label} stream record exceeds size limit")
            if line.startswith(":"):
                if on_comment is not None:
                    on_comment()
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
            elif not line and data_lines:
                raw = "\n".join(data_lines)
                data_lines.clear()
                if raw.strip() == "[DONE]":
                    break
                self.total_bytes += len(raw.encode("utf-8"))
                if self.total_bytes > limit_bytes:
                    raise StreamError(f"{self.label} response exceeded configured output limit")
                try:
                    record = json.loads(raw)
                except ValueError as exc:
                    raise StreamError(f"{self.label} emitted invalid JSON chunk") from exc
                if not isinstance(record, dict):
                    continue
                if isinstance(record.get("error"), dict):
                    (on_error or self.stream_error)(record["error"])
                    # An on_error that returns does not let the record through.
                    raise StreamError(f"{self.label} stream error: {self.error_message(record['error'])[:360]}")
                await self.record(record)

    async def record(self, record: Json) -> None:
        """Apply one stream record."""
        ctx = self.ctx
        usage_obj = record.get("usage")
        if isinstance(usage_obj, dict):
            if isinstance(usage_obj.get("prompt_tokens"), int):
                self.input_tokens = usage_obj["prompt_tokens"]
            if isinstance(usage_obj.get("completion_tokens"), int):
                self.output_tokens = usage_obj["completion_tokens"]
            if isinstance(usage_obj.get("total_tokens"), int):
                self.total_tokens = usage_obj["total_tokens"]
            p_details = usage_obj.get("prompt_tokens_details")
            if isinstance(p_details, dict) and isinstance(p_details.get("cached_tokens"), int):
                self.cached_input_tokens = p_details["cached_tokens"]
            c_details = usage_obj.get("completion_tokens_details")
            if isinstance(c_details, dict) and isinstance(c_details.get("reasoning_tokens"), int):
                self.reasoning_output_tokens = c_details["reasoning_tokens"]

        choices = record.get("choices")
        if not isinstance(choices, list) or not choices:
            return
        choice = choices[0]
        if not isinstance(choice, dict):
            return
        if isinstance(choice.get("finish_reason"), str) and choice["finish_reason"]:
            self.finish_reason = choice["finish_reason"]
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            return

        delta_reasoning_text = ""
        if isinstance(delta.get("reasoning"), str) and delta["reasoning"]:
            delta_reasoning_text = delta["reasoning"]
        elif isinstance(delta.get("reasoning_content"), str) and delta["reasoning_content"]:
            delta_reasoning_text = delta["reasoning_content"]

        raw_rdetails = delta.get("reasoning_details")
        if isinstance(raw_rdetails, list):
            for ritem in raw_rdetails:
                if not isinstance(ritem, dict):
                    continue
                merge_reasoning_detail(self.reasoning_details, ritem)
                if not delta_reasoning_text:
                    if ritem.get("type") == "reasoning.text" and isinstance(ritem.get("text"), str):
                        delta_reasoning_text += ritem["text"]
                    elif ritem.get("type") == "reasoning.summary" and isinstance(ritem.get("summary"), str):
                        delta_reasoning_text += ritem["summary"]

        if delta_reasoning_text:
            self.received = True
            self.thought_text += delta_reasoning_text
            if self.activity is not None:
                await self.activity.reasoning(delta_reasoning_text)
            if ctx and self.summary_item_id:
                if not self.summary_status_emitted:
                    self.summary_status_emitted = True
                    await ctx.emit(
                        "reasoning.summary.status",
                        {"source": "provider_summary", "provider": self.provider, "status": "requested"},
                    )
                await ctx.emit(
                    "reasoning.summary.delta",
                    {
                        "source": "provider_summary",
                        "provider": self.provider,
                        "item_id": self.summary_item_id,
                        "content": delta_reasoning_text,
                    },
                )

        content_delta = delta.get("content")
        if isinstance(content_delta, str) and content_delta:
            self.received = True
            self.text += content_delta
            if self.activity is not None:
                self.activity.content(content_delta)
            if ctx:
                await ctx.emit("message.delta", {"content": content_delta, "item_id": self.item_id})

        tc_deltas = delta.get("tool_calls")
        if isinstance(tc_deltas, list) and tc_deltas:
            self.received = True
            for tc in tc_deltas:
                if not isinstance(tc, dict):
                    continue
                tc_idx = tc.get("index", 0)
                if not isinstance(tc_idx, int):
                    tc_idx = 0
                entry = self.fragmented_calls.setdefault(
                    tc_idx,
                    {
                        "id": f"{self.call_prefix}-{tc_idx}",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if isinstance(tc.get("id"), str) and tc["id"]:
                    entry["id"] = tc["id"]
                fn_delta = tc.get("function")
                if isinstance(fn_delta, dict):
                    if isinstance(fn_delta.get("name"), str) and fn_delta["name"]:
                        entry["function"]["name"] += fn_delta["name"]
                    if isinstance(fn_delta.get("arguments"), str) and fn_delta["arguments"]:
                        entry["function"]["arguments"] += fn_delta["arguments"]
                if self.activity is not None:
                    # llama-server streams the arguments while the model writes them.
                    await self.activity.tool_input(entry["function"]["name"], entry["function"]["arguments"])

    def tool_calls(self) -> tuple[list[Json], bool]:
        """The complete tool calls, and whether any call's arguments were incomplete.

        A response cut by its length limit, or with arguments that are not a JSON
        object, executes no tool at all.
        """
        tool_calls: list[Json] = []
        incomplete_tool_input = False
        for tc_idx in sorted(self.fragmented_calls):
            raw_call = self.fragmented_calls[tc_idx]
            fn_obj = raw_call["function"]
            fn_name = fn_obj.get("name", "")
            raw_args = fn_obj.get("arguments", "")
            if not fn_name:
                continue
            if self.finish_reason == "length":
                incomplete_tool_input = True
                continue
            if not raw_args.strip():
                parsed_args: Any = {}
            else:
                try:
                    parsed_args = json.loads(raw_args)
                except ValueError:
                    incomplete_tool_input = True
                    continue
            if not isinstance(parsed_args, dict):
                incomplete_tool_input = True
                continue
            tool_calls.append(
                {
                    "id": raw_call["id"],
                    "type": "function",
                    "function": {"name": fn_name, "arguments": parsed_args},
                }
            )
        if incomplete_tool_input:
            tool_calls.clear()
        return tool_calls, incomplete_tool_input

    async def finish(self) -> tuple[Json, Json]:
        """The assistant message and the terminal record of the answer.

        The terminal record uses Kira's Ollama-shaped names (``prompt_eval_count`` for
        ``usage.prompt_tokens``, ``eval_count`` for ``usage.completion_tokens``); a
        provider adds its own fields to it.
        """
        ctx = self.ctx
        if ctx and self.summary_item_id and self.thought_text:
            await ctx.emit(
                "reasoning.summary.completed",
                {
                    "source": "provider_summary",
                    "provider": self.provider,
                    "item_id": self.summary_item_id,
                    "content": self.thought_text,
                },
            )
        tool_calls, incomplete_tool_input = self.tool_calls()
        text = self.text
        if not text.strip() and not tool_calls and self.thought_text.strip():
            # A model that answered only in its reasoning: its reasoning is the answer.
            text = self.thought_text.strip()
            if ctx:
                await ctx.emit("message.delta", {"content": text, "item_id": self.item_id})

        message: Json = {"role": "assistant", "content": text}
        if tool_calls:
            message["tool_calls"] = tool_calls
        if self.reasoning_details:
            message["reasoning_details"] = self.reasoning_details

        done_reason = (
            "tool_use"
            if tool_calls
            else "tool_input_incomplete"
            if incomplete_tool_input
            else "length"
            if self.finish_reason == "length"
            else self.finish_reason or "stop"
        )
        terminal: Json = {
            "done": True,
            "done_reason": done_reason,
            "prompt_eval_count": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "eval_count": self.output_tokens,
            "reasoning_output_tokens": self.reasoning_output_tokens,
            "total_tokens": self.total_tokens,
            "tool_input_incomplete": incomplete_tool_input,
            "finish_reason": self.finish_reason,
        }
        return message, terminal
