"""The OpenAI-compatible endpoint provider, against simulated local model servers.

Every server here is an ``httpx.MockTransport``: no socket is opened and no real
model or paid service is called. The simulated llama-server counts each request at
three bytes per token, reports it as ``usage.prompt_tokens`` and fails the test if a
request would not fit its window.
"""

import asyncio
import json
import math
import re
import stat
import tempfile
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from kira.backends.openai_endpoint import (
    ASSUMED_WINDOW_SOURCE,
    BACKEND,
    DEFAULT_BASE_URL,
    SERVER_WINDOW,
    SETTING_WINDOW,
    EndpointAccount,
    OpenAIEndpointBackend,
    validate_base_url,
)
from kira.backends.local_context import AGED_MARKER
from kira.domain.contracts import KiraError, RunContext
from kira.domain.paths import Paths
from kira.domain.providers import IN_PROCESS_BACKENDS, LOCAL_MODEL_BACKENDS, WEB_BACKENDS
from kira.service.redaction import Redactor
from kira.service.server import Service

MODEL = "qwen-fixture.gguf"
WINDOW = 16_384
THRESHOLD = WINDOW * 75 // 100
KEY = "sk-local-fixture-0123456789"
SOURCES_MARKER = "Available source IDs: "
CORRECTION = "Correction from the user: the release date is 2027-03-01, not 2027-02-01."


def sse(*chunks):
    text = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


def delta(**fields):
    return {"choices": [{"index": 0, "delta": fields, "finish_reason": None}]}


def finish(reason, prompt_tokens, completion_tokens=20):
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                      "total_tokens": prompt_tokens + completion_tokens}}


def true_tokens(body):
    """The fixture's tokenizer: three bytes per token of the messages and tools sent."""
    sent = {"messages": body["messages"], "tools": body.get("tools", [])}
    return math.ceil(len(json.dumps(sent, ensure_ascii=False, separators=(",", ":")).encode()) / 3)


class LlamaServer:
    """A simulated llama-server: /v1/models, /props and streamed /v1/chat/completions."""

    def __init__(self, *, n_ctx=WINDOW, props=True, key="", summary="valid", jinja=True):
        self.n_ctx = n_ctx
        self.props = props
        self.key = key
        self.summary_mode = summary
        self.jinja = jinja
        self.requests: list[dict] = []
        self.summaries: list[dict] = []
        self.probes = 0
        self.headers: list[dict] = []

    def __call__(self, request):
        self.headers.append(dict(request.headers))
        if self.key and request.headers.get("authorization") != f"Bearer {self.key}":
            return httpx.Response(401, json={"error": {"code": 401, "message": "Invalid API Key",
                                                       "type": "authentication_error"}})
        path = request.url.path
        if path == "/v1/models":
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": MODEL, "object": "model", "owned_by": "llamacpp", "meta": {"n_ctx_train": 262_144}}]})
        if path == "/props":
            if not self.props:
                return httpx.Response(404, json={"error": {"code": 404, "message": "File Not Found"}})
            return httpx.Response(200, json={"default_generation_settings": {"n_ctx": self.n_ctx},
                                             "modalities": {"vision": False}})
        assert path == "/v1/chat/completions", path
        body = json.loads(request.content)
        if body.get("tools") and not self.jinja:
            return httpx.Response(500, json={"error": {"code": 500, "message": "tools param requires --jinja flag",
                                                       "type": "server_error"}})
        tokens = true_tokens(body)
        assert tokens < self.n_ctx, f"request of {tokens} tokens does not fit the {self.n_ctx}-token window"
        if "response_format" in body:
            self.summaries.append(body)
            prompt = body["messages"][-1]["content"]
            sources = json.loads(prompt.split(SOURCES_MARKER, 1)[1].split("\n", 1)[0])
            if self.summary_mode == "invalid":
                return sse(delta(content="Sure! The user read files."), finish("stop", tokens))
            summary = json.dumps({"summary": "Synthetic summary of older turns", "memory": [
                {"kind": "result", "text": "Older files were read", "source_ids": [sources[0]],
                 "status": "claim"}]})
            return sse(delta(content=summary), finish("stop", tokens, 40))
        if any(tool["function"]["name"] == "kira_probe" for tool in body.get("tools", [])):
            self.probes += 1
            value = re.search(r"value ([0-9a-f]{32})", body["messages"][-1]["content"]).group(1)
            return sse(delta(tool_calls=[{"index": 0, "id": "call_probe", "type": "function",
                                          "function": {"name": "kira_probe", "arguments": ""}}]),
                       delta(tool_calls=[{"index": 0, "function": {"arguments": json.dumps({"value": value})}}]),
                       finish("tool_calls", tokens))
        self.requests.append({"body": body, "tokens": tokens})
        prompt = next(m["content"] for m in reversed(body["messages"]) if m["role"] == "user"
                      and isinstance(m["content"], str) and m["content"].startswith("Request"))
        index = int(re.search(r"Request (\d+)", prompt).group(1))
        tool_results = sum(m["role"] == "tool" for m in body["messages"])
        if body.get("tools") and tool_results == 0 or (body.get("tools") and not any(
                m["role"] == "tool" and f"big {index} " in m["content"] for m in body["messages"])):
            arguments = json.dumps({"path": f"big-{index}.txt"})
            # The call arrives in pieces, as llama-server streams it.
            return sse(delta(reasoning_content="I should read the file."),
                       delta(tool_calls=[{"index": 0, "id": f"call_{index}", "type": "function",
                                          "function": {"name": "read_file", "arguments": arguments[:7]}}]),
                       delta(tool_calls=[{"index": 0, "function": {"arguments": arguments[7:]}}]),
                       finish("tool_calls", tokens))
        return sse(delta(reasoning_content="The file is read."), delta(content="Done with "),
                   delta(content=prompt.split(":", 1)[0]), finish("stop", tokens))


def endpoint(server, **options):
    return OpenAIEndpointBackend(DEFAULT_BASE_URL, client=httpx.AsyncClient(
        base_url=DEFAULT_BASE_URL, transport=httpx.MockTransport(server)), **options)


# Settings ---------------------------------------------------------------------------


def test_registered_as_an_in_process_local_model_provider():
    assert BACKEND in IN_PROCESS_BACKENDS and BACKEND in WEB_BACKENDS and BACKEND in LOCAL_MODEL_BACKENDS


@pytest.mark.parametrize("url", ["http://127.0.0.1:8080/v1", "http://localhost:1234/v1",
                                 "http://192.168.1.20:8000/v1", "http://10.0.0.5/v1", "http://[::1]:8080/v1",
                                 "https://models.example.org/v1"])
def test_http_is_accepted_only_for_loopback_and_private_networks(url):
    assert validate_base_url(url + "/") == url


@pytest.mark.parametrize("url", ["http://models.example.org/v1", "http://8.8.8.8:8080/v1",
                                 "ftp://127.0.0.1/v1", "http://user:pass@127.0.0.1/v1",
                                 "http://127.0.0.1:8080/v1?key=x", "127.0.0.1:8080", ""])
def test_unsafe_or_invalid_addresses_are_refused(url):
    with pytest.raises(KiraError):
        validate_base_url(url)


def test_the_key_is_saved_privately_and_never_reported(tmp_path):
    redactor = Redactor()
    account = EndpointAccount(tmp_path / "openai-compatible",
                              protect_secrets=lambda values: redactor.set_provider_values(values, owner=BACKEND))
    assert account.status()["base_url"] == DEFAULT_BASE_URL
    status = account.configure(base_url="http://127.0.0.1:1234/v1", api_key=KEY, context_window=32_768)
    assert status == {"connected": True, "base_url": "http://127.0.0.1:1234/v1", "default_base_url": DEFAULT_BASE_URL,
                      "api_key_configured": True, "context_window": 32_768}
    assert stat.S_IMODE(account.path.stat().st_mode) == 0o600
    assert KEY not in redactor.text(f"Authorization: Bearer {KEY}")
    # An empty key keeps the saved one; a reload reads everything back.
    account.configure(api_key="", context_window=0)
    reloaded = EndpointAccount(tmp_path / "openai-compatible")
    assert reloaded.api_key == KEY and reloaded.context_window == 0
    assert reloaded.clear_key()["api_key_configured"] is False
    with pytest.raises(KiraError):
        account.configure(context_window=100)


@pytest.mark.parametrize(("old_host", "new_url"), [
    ("model-a.example", "https://model-b.example/v1"),
    ("model-a.example", "https://model-a.example:8443/v1"),
    ("localhost", "http://localhost:443/v1"),
])
async def test_endpoint_keys_remain_scoped_to_the_configured_origin(tmp_path, old_host, new_url):
    service = Service(Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime"))))
    accounts = service.endpoint_accounts
    accounts.auth.configure(base_url=f"https://{old_host}:443/v1", api_key=KEY)
    original = accounts.backend()
    try:
        accounts.auth.configure(base_url=f"https://{old_host.upper()}/alternate")
        assert original._headers()["Authorization"] == f"Bearer {KEY}"
        assert accounts.auth.configure(base_url=new_url)["api_key_configured"] is False
        assert EndpointAccount(accounts.auth.directory).api_key == ""
        replacement_key = "synthetic-second-key"
        accounts.auth.configure(api_key=replacement_key)
        assert "Authorization" not in original._headers()
        current = accounts.backend()
        try:
            assert current._headers()["Authorization"] == f"Bearer {replacement_key}"
        finally:
            await current.close()
    finally:
        await original.close()


# Catalog -------------------------------------------------------------------------------


async def test_models_and_window_come_from_the_server():
    server = LlamaServer(key=KEY)
    backend = endpoint(server, api_key=KEY)
    try:
        result = await backend.discover()
    finally:
        await backend.close()
    assert result["available"] is True
    (model,) = result["models"]
    assert model["id"] == MODEL and model["context_window"] == WINDOW
    assert model["context_window_source"] == SERVER_WINDOW and model["trained_context_window"] == 262_144
    assert model["tools_metadata"] is True and model["tool_probe"] == "not_run"
    assert all(headers.get("authorization") == f"Bearer {KEY}" for headers in server.headers)
    assert KEY not in json.dumps(result)


async def test_without_props_the_setting_or_an_assumed_window_is_used():
    for setting, expected in ((32_768, (32_768, SETTING_WINDOW)), (0, (4096, ASSUMED_WINDOW_SOURCE))):
        backend = endpoint(LlamaServer(props=False), context_window=setting)
        try:
            detail = await backend._show(MODEL)
        finally:
            await backend.close()
        assert (detail["context_window"], detail["window_source"]) == expected


async def test_a_server_that_does_not_answer_is_reported_without_the_exception_text():
    def refuse(request):
        raise httpx.ConnectError("All connection attempts failed", request=request)

    backend = endpoint(refuse)
    try:
        catalog = await backend.discover()
    finally:
        await backend.close()
    assert catalog["available"] is False and catalog["error_code"] == "ENDPOINT_UNREACHABLE"
    assert "All connection attempts failed" not in catalog["error"]
    assert DEFAULT_BASE_URL in catalog["error"] and catalog["endpoint"] == DEFAULT_BASE_URL


async def test_a_rejected_key_is_reported_without_the_key():
    backend = endpoint(LlamaServer(key=KEY), api_key="sk-wrong-key-000000000")
    try:
        result = await backend.discover()
    finally:
        await backend.close()
    assert result["available"] is False and result["error_code"] == "AUTH_REJECTED"
    assert "Settings → Connections" in result["error"] and "sk-wrong-key" not in json.dumps(result)


# Streaming ------------------------------------------------------------------------------


async def test_one_answer_carries_reasoning_tool_calls_in_pieces_and_usage():
    server = LlamaServer()
    backend = endpoint(server)
    events = []
    ctx = RunContext(run_id="run-1", project={"permission": "read_only"},
                     session={"backend": BACKEND, "model": MODEL, "settings": {}},
                     prompt="Request 1: read it", supplied_context="",
                     emit=lambda kind, data: _record(events, kind, data),
                     execute_tool=None, approve=None, cancel=asyncio.Event())
    tools = [{"type": "function", "function": {"name": "read_file", "description": "Read a file.",
                                               "parameters": {"type": "object"}}}]
    try:
        message, terminal = await backend._stream(
            {"model": MODEL, "messages": [{"role": "system", "content": "Be brief."},
                                          {"role": "user", "content": "Request 1: read it"}],
             "tools": tools, "options": {"temperature": 0.2}}, ctx, "run-1:0")
    finally:
        await backend.close()
    sent = server.requests[0]["body"]
    assert sent["messages"][0] == {"role": "system", "content": "Be brief."}
    assert sent["tools"][0]["function"]["name"] == "read_file" and sent["stream"] is True
    assert sent["stream_options"] == {"include_usage": True} and sent["temperature"] == 0.2
    assert sent["max_tokens"] == WINDOW // 4
    assert message["tool_calls"] == [{"id": "call_1", "type": "function",
                                      "function": {"name": "read_file", "arguments": {"path": "big-1.txt"}}}]
    assert terminal["done_reason"] == "tool_use" and terminal["prompt_eval_count"] == server.requests[0]["tokens"]
    kinds = [kind for kind, _ in events]
    assert "reasoning.summary.status" in kinds and "reasoning.summary.completed" in kinds
    assert all(data.get("provider") == BACKEND for kind, data in events if kind.startswith("reasoning."))


async def _record(events, kind, data):
    events.append((kind, data))


async def test_a_full_context_without_kira_compaction_retries_once_with_shorter_tool_outputs():
    attempts = []

    def server(request):
        if request.url.path != "/v1/chat/completions":
            return LlamaServer(props=False)(request)
        body = json.loads(request.content)
        attempts.append(true_tokens(body))
        if len(attempts) == 1:
            return httpx.Response(400, json={"error": {"code": 400, "type": "exceed_context_size_error",
                "message": "the request exceeds the available context size, try increasing it"}})
        return sse(delta(content="ok"), finish("stop", attempts[-1]))

    backend = endpoint(server, context_window=65_536)
    history = [{"role": "user", "content": "Request 0: read"},
               {"role": "assistant", "content": "", "tool_calls": [
                   {"function": {"name": "read_file", "arguments": {"path": "a"}}}]},
               {"role": "tool", "tool_name": "read_file", "content": "x" * 100_000},
               *({"role": "user", "content": f"Request {i}: next"} for i in range(1, 8))]
    try:
        message, _ = await backend._stream({"model": MODEL, "messages": history})
    finally:
        await backend.close()
    assert message["content"] == "ok" and len(attempts) == 2 and attempts[1] < attempts[0]


# Through the service -------------------------------------------------------------------------


@pytest_asyncio.fixture
async def local(tmp_path):
    with tempfile.TemporaryDirectory(prefix="kira-endpoint-") as folder:
        services = []

        async def start(server, *, probed=True, settings=None):
            paths = Paths(*(Path(folder) / f"{len(services)}-{name}"
                            for name in ("config", "data", "state", "runtime")))

            def factory(_name, _config):
                backend = endpoint(server)
                if probed:
                    backend._probed[MODEL] = True
                return backend

            service = Service(paths, backend_factory=factory)
            services.append(service)
            await service.start()
            # The provider is off until the user turns it on.
            await service.dispatch("settings.update", {"openai_compatible_enabled": True, **(settings or {})})
            project = (await service.dispatch("project.create", {
                "name": "Endpoint fixture", "root": str(tmp_path)}))["project"]
            session = (await service.dispatch("session.create", {
                "project_id": project["id"], "backend": BACKEND, "model": MODEL,
                "settings": {"tools": True}}))["session"]
            return service, project, session

        yield start
        for service in services:
            await service.close()


async def run(service, session, index, text):
    result = await service.dispatch("run.start", {
        "session_id": session["id"], "request_id": f"turn-{index}",
        "prompt": f"Request {index}: {text}"})
    task = service.tasks.get(result["run"]["id"])
    if task:
        await asyncio.wait_for(asyncio.shield(task), 60)
    return service.store.one("runs", result["run"]["id"])


def events(service, run_id, kind):
    return [event["payload"] for event in service.store.events(run_id)["events"] if event["type"] == kind]


def write_files(root, count, size=6_000):
    for index in range(count):
        (root / f"big-{index}.txt").write_text(f"big {index} " + "lorem ipsum " * (size // 12), encoding="utf-8")


async def test_a_long_chat_is_compacted_below_the_threshold_like_ollama(local, tmp_path):
    write_files(tmp_path, 24)
    server = LlamaServer()
    service, project, session = await local(server)
    runs = []
    for index in range(24):
        completed = await run(service, session, index, CORRECTION if index == 3 else "read the next file.")
        assert completed["state"] == "completed", completed["error"]
        runs.append(completed)

    assert max(item["tokens"] for item in server.requests) < THRESHOLD
    assert server.summaries, "the chat grew past the threshold without a structured summary"
    assert server.summaries[0]["response_format"]["json_schema"]["schema"]["required"] == ["summary", "memory"]
    last = server.requests[-1]["body"]["messages"]
    assert any(m["content"] == "Done with Request 22" for m in last if m["role"] == "assistant")
    assert any(AGED_MARKER in str(m["content"]) for request in server.requests for m in request["body"]["messages"])
    compactions = [payload for item in runs for payload in events(service, item["id"], "context.compaction")]
    assert "kira_structured" in {payload.get("kind") for payload in compactions}
    status = events(service, runs[-1]["id"], "context.status")[-1]
    assert status["context_window"] == WINDOW and status["compact_threshold"] == THRESHOLD
    assert status["capacity_source"] == SERVER_WINDOW and status["maximum_verified"] is True
    assert status["measurement"] == "estimate_calibrated_by_provider_usage"
    state = service.contexts.data.load(service.store.one("sessions", session["id"]))
    assert state["wire_format"] == "openai_chat_v1" and state["compactions"] >= 1
    snapshot = await service.dispatch("session.context", {"project_id": project["id"], "session_id": session["id"]})
    assert snapshot["mode"] == "automatic_kira"
    usage = events(service, runs[-1]["id"], "usage")
    assert usage and usage[-1]["source"] == BACKEND and usage[-1]["input_tokens"] == server.requests[-1]["tokens"]


async def test_tools_rejected_by_the_server_are_reported_and_the_chat_continues(local, tmp_path):
    server = LlamaServer(jinja=False)
    service, _project, session = await local(server, probed=False)
    completed = await run(service, session, 0, "say hello.")
    assert completed["state"] == "completed", completed["error"]
    notices = events(service, completed["id"], "backend.notice")
    rejection = next(notice for notice in notices if "--jinja" in notice["message"])
    assert rejection["level"] == "warning" and rejection["tools_verified"] is False
    assert any("Chat-only mode" in notice["message"] for notice in notices)
    assert "tools" not in server.requests[-1]["body"]


async def test_the_provider_is_off_until_turned_on(tmp_path):
    with tempfile.TemporaryDirectory(prefix="kira-endpoint-off-") as folder:
        paths = Paths(*(Path(folder) / name for name in ("config", "data", "state", "runtime")))
        contacted = []

        def factory(_name, _config):
            return endpoint(lambda request: contacted.append(request) or httpx.Response(500))

        service = Service(paths, backend_factory=factory)
        await service.start()
        try:
            assert service.settings()["openai_compatible_enabled"] is False
            catalog = await service.dispatch("backend.discover", {"backend": BACKEND})
            assert catalog["available"] is False and catalog["disabled"] is True
            assert catalog["error_code"] == "PROVIDER_DISABLED" and contacted == []
            project = (await service.dispatch("project.create", {
                "name": "Endpoint off", "root": str(tmp_path)}))["project"]
            with pytest.raises(KiraError) as refused:
                await service.dispatch("session.create", {"project_id": project["id"], "backend": BACKEND,
                                                          "model": MODEL})
            assert refused.value.code == "PROVIDER_DISABLED"
            with pytest.raises(KiraError):
                await service.dispatch("settings.update", {"openai_compatible_enabled": "yes"})
            await service.dispatch("settings.update", {"openai_compatible_enabled": True})
            catalog = await service.dispatch("backend.discover", {"backend": BACKEND})
            assert catalog["error_code"] == "PROVIDER_UNAVAILABLE" and contacted
        finally:
            await service.close()


async def test_endpoint_settings_through_the_service_hide_the_key(tmp_path):
    with tempfile.TemporaryDirectory(prefix="kira-endpoint-settings-") as folder:
        paths = Paths(*(Path(folder) / name for name in ("config", "data", "state", "runtime")))
        service = Service(paths)
        await service.start()
        try:
            status = await service.dispatch("backend.account", {
                "backend": BACKEND, "action": "configure", "url": "http://127.0.0.1:1234/v1",
                "api_key": KEY, "context_window": 8192})
            assert status["api_key_configured"] is True and KEY not in json.dumps(status)
            assert service.redactor.text(KEY) != KEY
            with pytest.raises(KiraError):
                await service.dispatch("backend.account", {
                    "backend": BACKEND, "action": "configure", "url": "http://models.example.org/v1"})
            with pytest.raises(KiraError, match="does not support"):
                project = (await service.dispatch("project.create", {
                    "name": "Endpoint fixture", "root": str(tmp_path)}))["project"]
                await service.dispatch("session.create", {"project_id": project["id"], "backend": BACKEND,
                                                          "model": MODEL, "settings": {"num_ctx": 8192}})
        finally:
            await service.close()
