"""Long answers of local models: silence limit, visible progress and the length cap.

Every server here is an ``httpx.MockTransport`` that sends its records with short
pauses: a simulated Ollama that streams reasoning and then stays silent while it
"writes" a tool call, and a simulated llama-server that streams tool-call arguments
in pieces. Minutes are shortened to fractions of a second; no model runs.
"""

import asyncio
import json
import re

import httpx
import pytest

from kira.backends import local_progress
from kira.backends.local_progress import (
    CAP_CODE,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_SILENCE_MINUTES,
    HTTP_MARGIN,
    SILENT_CODE,
    LocalSilence,
    local_answer_settings,
    output_cap,
    silence_minutes,
    tool_path,
)
from kira.backends.ollama import LARGE_FILE_GUIDANCE, OllamaBackend
from kira.backends.openai_endpoint import OpenAIEndpointBackend
from kira.domain.contracts import KiraError, RunContext
from kira.service.server import DEFAULT_SETTINGS, Service

MODEL = "qwen-fixture"
MINUTE = 0.25


@pytest.fixture(autouse=True)
def short_minutes(monkeypatch):
    """A "minute" of 0.25 s; the first silence notice after 0.15 s; every progress event kept."""
    monkeypatch.setattr(local_progress, "MINUTE", MINUTE)
    monkeypatch.setattr(local_progress, "SILENCE_NOTICE_SECONDS", 0.15)
    monkeypatch.setattr(local_progress, "PROGRESS_INTERVAL", 0.0)


class Paced(httpx.AsyncByteStream):
    """Bytes sent with pauses: ``(seconds, data)`` steps."""

    def __init__(self, steps):
        self.steps = steps
        self.closed = False

    async def __aiter__(self):
        for pause, data in self.steps:
            if pause:
                await asyncio.sleep(pause)
            yield data

    async def aclose(self):
        self.closed = True


def ndjson(record):
    return json.dumps(record).encode() + b"\n"


def sse(record):
    return f"data: {json.dumps(record)}\n\n".encode()


def run_context(backend, settings, *, prompt="Write the game"):
    events, executed = [], []

    async def emit(kind, payload):
        events.append((kind, payload))

    async def execute(name, args):
        executed.append((name, args))
        return {"ok": True, "sha256": "0" * 64}

    async def approve(_request):
        return {"decision": "decline"}

    ctx = RunContext("run-long", {"root": "/tmp/kira-fixture", "permission": "trusted_host"},
                     {"backend": backend, "model": MODEL, "settings": {"tools": True, **settings}},
                     prompt, "fixture context", emit, execute, approve, asyncio.Event())
    return ctx, events, executed


def progress(events, phase=None):
    return [payload for kind, payload in events if kind == "backend.notice"
            and payload.get("source") == "local_progress" and (phase is None or payload["phase"] == phase)]


# Settings -----------------------------------------------------------------------------------


def test_settings_have_defaults_bounds_and_validation():
    assert DEFAULT_SETTINGS["local_silence_minutes"] == DEFAULT_SILENCE_MINUTES == 30
    assert DEFAULT_SETTINGS["local_max_output_tokens"] == DEFAULT_MAX_OUTPUT_TOKENS == 32_768
    assert silence_minutes({}) == 30 and silence_minutes({"local_silence_minutes": 0}) == 0
    assert silence_minutes({"local_silence_minutes": -1}) == 30 and silence_minutes({"local_silence_minutes": True}) == 30
    assert output_cap({"local_max_output_tokens": 100}) == 32_768 and output_cap({"local_max_output_tokens": 8192}) == 8192
    assert local_answer_settings({"local_silence_minutes": 5}) == {"local_silence_minutes": 5,
                                                                  "local_max_output_tokens": 32_768}
    Service._validate_settings(None, {"local_silence_minutes": 0, "local_max_output_tokens": 1024})
    for wrong in ({"local_silence_minutes": 1441}, {"local_silence_minutes": "30"},
                  {"local_max_output_tokens": 1000}, {"local_max_output_tokens": 2_000_000}):
        with pytest.raises(KiraError):
            Service._validate_settings(None, wrong)


def test_the_file_of_a_tool_call_is_read_from_incomplete_arguments():
    assert tool_path('{"path": "giochi/index.html", "content": "<!doc') == "giochi/index.html"
    assert tool_path('{"path": "a\\\\b.txt"') == "a\\b.txt"
    assert tool_path('{"content": "<html>') == ""


@pytest.mark.parametrize(("backend", "url", "local"), [
    ("ollama", None, True), ("deepseek_account", None, False),
    ("openai_compatible", "http://127.0.0.1:8080/v1", True),
    ("openai_compatible", "http://192.168.1.20:8000/v1", True),
    ("openai_compatible", "https://models.example.org/v1", False)])
async def test_only_local_model_servers_get_the_long_wait(backend, url, local):
    server = OllamaBackend() if url is None else OpenAIEndpointBackend(url)
    ctx, _, _ = run_context(backend, {"local_silence_minutes": 3})
    server.configure_local(ctx)
    await server.close()
    assert server.local_answers is local
    assert server.silence_limit == (3 * MINUTE if local else 600.0)
    assert server.output_cap == (32_768 if local else None)


# Ollama: reasoning, then silence while it writes a tool call ---------------------------------


class SilentOllama:
    """Reasoning, a sentence, a long silence, then the complete tool call; then the final answer."""

    def __init__(self, silence, *, before_first=0.0, done=None):
        self.silence = silence
        self.before_first = before_first
        self.done = done
        self.bodies = []
        self.timeouts = []
        self.streams = []

    async def __call__(self, request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools", "thinking"]})
        body = json.loads(request.content)
        self.bodies.append(body)
        self.timeouts.append(request.extensions["timeout"]["read"])
        if self.before_first and len(self.bodies) == 1:
            # Like Ollama, the headers come with the first token: reading the request is silent.
            await asyncio.sleep(self.before_first)
        if self.done is not None:
            steps = [(0, ndjson({"message": {"thinking": "Penso"}}))] + [(0, ndjson(self.done))]
        elif len(self.bodies) == 1:
            steps = [(0, ndjson({"message": {"thinking": "Devo "}}))]
            steps += [(0.01, ndjson({"message": {"thinking": f"pensare {index} "}})) for index in range(5)]
            steps += [(0, ndjson({"message": {"content": "Ecco il gioco. Procedo:"}})),
                      (self.silence, ndjson({"message": {"tool_calls": [{"function": {
                          "name": "write_file", "arguments": {"path": "index.html", "content": "<html></html>",
                                                              "expected_sha256": None}}}]}})),
                      (0, ndjson({"done": True, "done_reason": "stop", "eval_count": 900,
                                  "prompt_eval_count": 100}))]
        else:
            steps = [(0, ndjson({"message": {"content": "Fatto."}, "done": True, "done_reason": "stop"}))]
        stream = Paced(steps)
        self.streams.append(stream)
        return httpx.Response(200, stream=stream)


async def ollama_run(server, settings):
    backend = OllamaBackend()
    backend._probed[MODEL] = True
    await backend.client.aclose()
    backend.client = httpx.AsyncClient(base_url=backend.endpoint, transport=httpx.MockTransport(server))
    ctx, events, executed = run_context("ollama", settings)
    try:
        result = await asyncio.wait_for(backend.run(ctx), 10)
    finally:
        await backend.close()
    return result, events, executed


async def test_ollama_reasoning_is_counted_and_a_silent_tool_call_is_awaited():
    server = SilentOllama(silence=0.35)
    result, events, executed = await ollama_run(server, {"local_silence_minutes": 2,
                                                         "local_max_output_tokens": 8192})
    assert result["state"] == "completed"
    assert executed == [("write_file", {"path": "index.html", "content": "<html></html>",
                                        "expected_sha256": None})]
    reasoning = progress(events, "reasoning")
    assert [item["tokens"] for item in reasoning] == [1, 2, 3, 4, 5, 6]
    assert all("Penso" not in json.dumps(item) and "pensare" not in json.dumps(item) for item in reasoning)
    (silent, *_) = progress(events, "silent")
    assert silent["first_token_received"] is True and silent["tool_calls_buffered"] is True
    assert silent["provider"] == "ollama" and silent["label"] == "Ollama"
    # The wait is Kira's (2 "minutes"), with httpx a little behind it; the cap goes in num_predict.
    assert server.timeouts[0] == 2 * MINUTE + HTTP_MARGIN
    assert server.bodies[0]["options"]["num_predict"] == 8192
    assert LARGE_FILE_GUIDANCE in server.bodies[0]["messages"][0]["content"]


async def test_ollama_silence_past_the_limit_explains_the_tool_call():
    server = SilentOllama(silence=5.0)
    result, events, executed = await ollama_run(server, {"local_silence_minutes": 1})
    assert result["state"] == "interrupted" and not executed
    outcome = result["outcome"]
    assert outcome["error_code"] == SILENT_CODE and outcome["first_token_received"] is True
    assert outcome["tool_calls_buffered"] is True and outcome["limit_minutes"] == 1
    assert outcome["last_phase"] == "content"
    assert "tool call" in result["error"] and "Kira Local (preview)" in result["error"]
    assert "write large files in parts" in result["error"] and "prompt" not in result["error"]
    assert server.streams[0].closed


async def test_ollama_silence_before_the_first_token_is_a_long_prompt():
    server = SilentOllama(silence=0, before_first=5.0)
    result, events, _ = await ollama_run(server, {"local_silence_minutes": 2})
    assert result["state"] == "interrupted"
    assert result["outcome"]["error_code"] == SILENT_CODE and result["outcome"]["first_token_received"] is False
    assert "before the first token" in result["error"] and "tool call" not in result["error"]
    assert progress(events, "prompt") and not progress(events, "silent")


async def test_zero_minutes_means_no_limit():
    server = SilentOllama(silence=0.6)
    result, events, _ = await ollama_run(server, {"local_silence_minutes": 0})
    assert result["state"] == "completed" and server.timeouts[0] is None
    assert progress(events, "silent")


async def test_ollama_cap_is_reported_instead_of_a_silent_truncation():
    server = SilentOllama(silence=0, done={"done": True, "done_reason": "length", "eval_count": 4096,
                                           "prompt_eval_count": 1200})
    result, _, executed = await ollama_run(server, {"local_max_output_tokens": 4096})
    assert result["state"] == "interrupted" and not executed
    assert result["outcome"]["error_code"] == CAP_CODE and result["outcome"]["max_output_tokens"] == 4096
    assert "limit of 4096 tokens for one answer (reasoning included)" in result["error"]
    assert server.bodies[0]["options"]["num_predict"] == 4096


async def test_a_full_context_keeps_its_own_message():
    server = SilentOllama(silence=0, done={"done": True, "done_reason": "length", "eval_count": 300,
                                           "prompt_eval_count": 8000})
    result, _, _ = await ollama_run(server, {"local_max_output_tokens": 4096, "num_ctx": 8192})
    assert result["state"] == "interrupted" and "error_code" not in result["outcome"]
    assert "token/context limit" in result["error"]


# llama-server: tool-call arguments in pieces --------------------------------------------------


class PiecesLlama:
    """llama-server streaming its reasoning and a write_file call in pieces."""

    def __init__(self, *, finish_reason="tool_calls", completion_tokens=700, pause=0.0):
        self.finish_reason = finish_reason
        self.completion_tokens = completion_tokens
        self.pause = pause
        self.requests = []
        self.timeouts = []
        content = "<html>" + "x" * 3000 + "</html>"
        self.arguments = json.dumps({"path": "giochi/index.html", "content": content, "expected_sha256": None})

    def __call__(self, request):
        path = request.url.path
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": MODEL}]})
        if path == "/props":
            return httpx.Response(200, json={"default_generation_settings": {"n_ctx": 65_536}})
        body = json.loads(request.content)
        if any(tool["function"]["name"] == "kira_probe" for tool in body.get("tools", [])):
            value = re.search(r"value ([0-9a-f]{32})", body["messages"][-1]["content"]).group(1)
            arguments = json.dumps({"value": value})
            return httpx.Response(200, stream=Paced([(0, sse({"choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": 0, "id": "p", "function": {"name": "kira_probe", "arguments": arguments}}]}}]})),
                (0, sse({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})),
                (0, b"data: [DONE]\n\n")]))
        self.requests.append(body)
        self.timeouts.append(request.extensions["timeout"]["read"])
        if len(self.requests) > 1:
            return httpx.Response(200, stream=Paced([
                (0, sse({"choices": [{"index": 0, "delta": {"content": "Fatto."}, "finish_reason": "stop"}]})),
                (0, b"data: [DONE]\n\n")]))
        steps = [(0, sse({"choices": [{"index": 0, "delta": {"reasoning_content": f"passo {i} "}}]}))
                 for i in range(3)]
        pieces = [self.arguments[i:i + 300] for i in range(0, len(self.arguments), 300)]
        for index, piece in enumerate(pieces):
            function = {"arguments": piece, **({"name": "write_file"} if index == 0 else {})}
            steps.append((self.pause if index == 1 else 0, sse({"choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": 0, **({"id": "call_1"} if index == 0 else {}), "function": function}]}}]})))
        steps += [(0, sse({"choices": [{"index": 0, "delta": {}, "finish_reason": self.finish_reason}],
                           "usage": {"prompt_tokens": 500, "completion_tokens": self.completion_tokens}})),
                  (0, b"data: [DONE]\n\n")]
        return httpx.Response(200, stream=Paced(steps))


async def endpoint_run(server, settings, url="http://127.0.0.1:8080/v1", backend_id="openai_compatible"):
    backend = OpenAIEndpointBackend(url, client=httpx.AsyncClient(base_url=url,
                                                                  transport=httpx.MockTransport(server)),
                                    **({"backend": backend_id, "label": "Kira Local (preview)"}
                                       if backend_id != "openai_compatible" else {}))
    ctx, events, executed = run_context(backend_id, settings)
    try:
        result = await asyncio.wait_for(backend.run(ctx), 10)
    finally:
        await backend.close()
    return result, events, executed


async def test_llama_server_tool_arguments_show_the_tool_the_file_and_the_characters():
    server = PiecesLlama()
    result, events, executed = await endpoint_run(server, {"local_max_output_tokens": 8192})
    assert result["state"] == "completed"
    assert executed[0][0] == "write_file" and executed[0][1]["path"] == "giochi/index.html"
    writing = progress(events, "tool_input")
    assert len(writing) == len(range(0, len(server.arguments), 300))
    assert {item["tool"] for item in writing} == {"write_file"}
    assert {item["path"] for item in writing} == {"giochi/index.html"}
    assert writing[-1]["chars"] == len(server.arguments)
    assert [item["chars"] for item in writing] == sorted(item["chars"] for item in writing)
    assert [item["tokens"] for item in progress(events, "reasoning")] == [1, 2, 3]
    assert all(item["provider"] == "openai_compatible" for item in writing)
    # The cap is max_tokens; a quarter of the 65536-token window would allow more.
    assert server.requests[0]["max_tokens"] == 8192
    assert server.timeouts[0] == DEFAULT_SILENCE_MINUTES * MINUTE + HTTP_MARGIN
    assert LARGE_FILE_GUIDANCE in server.requests[0]["messages"][0]["content"]


async def test_llama_server_silence_does_not_blame_tool_calls():
    server = PiecesLlama(pause=5.0)
    result, _, executed = await endpoint_run(server, {"local_silence_minutes": 1})
    assert result["state"] == "interrupted" and not executed
    assert result["outcome"]["error_code"] == SILENT_CODE
    assert result["outcome"]["tool_calls_buffered"] is False and result["outcome"]["tool"] == "write_file"
    assert "which" not in result["error"] and "Stop and send the request again" in result["error"]


async def test_llama_server_cap_during_a_tool_call_executes_nothing():
    server = PiecesLlama(finish_reason="length", completion_tokens=4096)
    result, _, executed = await endpoint_run(server, {"local_max_output_tokens": 4096})
    assert result["state"] == "interrupted" and not executed
    outcome = result["outcome"]
    assert outcome["error_code"] == CAP_CODE and outcome["tool_execution"] == "not_started"
    assert outcome["max_output_tokens"] == 4096 and "was not executed" in result["error"]


async def test_a_remote_endpoint_keeps_the_cloud_behaviour():
    server = PiecesLlama()
    result, events, _ = await endpoint_run(server, {"local_silence_minutes": 1},
                                           url="https://models.example.org/v1")
    assert result["state"] == "completed" and not progress(events)
    assert server.timeouts[0] == 600.0 and server.requests[0]["max_tokens"] == 16_384
    assert LARGE_FILE_GUIDANCE in server.requests[0]["messages"][0]["content"]


def test_silence_messages_name_the_case():
    buffered = LocalSilence("Ollama", "ollama", 1800, first_token=True, phase="content", limit_minutes=30,
                            buffers_tool_calls=True)
    assert "30 min" in str(buffered) and "Ollama sends only when it is complete" in str(buffered)
    prompt = LocalSilence("Ollama", "ollama", 1800, first_token=False, phase="prompt", limit_minutes=30,
                          buffers_tool_calls=True)
    assert "reading a long request" in str(prompt) and prompt.outcome()["first_token_received"] is False


async def test_kira_local_gets_the_whole_cap_and_the_endpoint_a_quarter_of_the_window():
    # llama-server stops by itself when its context is full; other servers may refuse a larger max_tokens.
    local, endpoint = PiecesLlama(), PiecesLlama()
    result, events, _ = await endpoint_run(local, {}, backend_id="kira_local")
    assert result["state"] == "completed" and local.requests[0]["max_tokens"] == 32_768
    assert {item["label"] for item in progress(events)} == {"Kira Local (preview)"}
    result, _, _ = await endpoint_run(endpoint, {})
    assert result["state"] == "completed" and endpoint.requests[0]["max_tokens"] == 65_536 // 4
