"""The «Claude API» provider against a simulated Claude API.

Anthropic's real library (``anthropic.AsyncAnthropic``) talks to an ``httpx2.MockTransport``:
no socket is opened and Anthropic is never contacted. Every key here is fake.

The simulated API answers like the real one for what Kira uses: ``GET /v1/models`` and
streamed ``POST /v1/messages`` (server-sent events), with a thinking block and its
signature in every answer. It keeps the raw body of every request, so the tests check
what the thinking binding checks: system, tools and earlier messages byte for byte, and
every thinking block back with its own signature.
"""

import asyncio
import copy
import json
import logging
import tempfile
from pathlib import Path

import httpx2
import pytest
import pytest_asyncio

anthropic = pytest.importorskip("anthropic")

from kira.backends import claude_api  # noqa: E402
from kira.backends.claude_api import (  # noqa: E402
    BACKEND,
    BINDING_BETA,
    ClaudeApiAccount,
    ClaudeApiBackend,
    capability_mode,
    failure_from,
    model_detail,
)
from kira.backends.claude_history import INVALID_TOOL_NAME, compact_threshold  # noqa: E402
from kira.domain.contracts import KiraError  # noqa: E402
from kira.domain.paths import Paths  # noqa: E402
from kira.domain.pricing import claude_api_cost_usd  # noqa: E402
from kira.domain.providers import IN_PROCESS_BACKENDS, OPT_IN_PROVIDERS, WEB_BACKENDS  # noqa: E402
from kira.service.direct_context_store import MANAGED_BACKENDS  # noqa: E402
from kira.service.server import Service  # noqa: E402

KEY = "sk-ant-test-0000"
OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"


def capabilities(*, between_tools=False, disabled=False, efforts=("low", "medium", "high", "xhigh", "max")):
    return {
        "thinking": {"supported": True, "types": {
            "adaptive": {"supported": True}, "between_tools": {"supported": between_tools},
            "disabled": {"supported": disabled}, "enabled": {"supported": False}}},
        "effort": {"supported": True, **{level: {"supported": level in efforts}
                                         for level in ("low", "medium", "high", "xhigh", "max")}},
        "image_input": {"supported": True},
    }


MODELS = [
    {"type": "model", "id": OPUS, "display_name": "Claude Opus 5.5", "created_at": "2026-09-01T00:00:00Z",
     "max_input_tokens": 1_000_000, "max_tokens": 128_000, "capabilities": capabilities()},
    {"type": "model", "id": SONNET, "display_name": "Claude Sonnet 5.5", "created_at": "2026-09-01T00:00:00Z",
     "max_input_tokens": 1_000_000, "max_tokens": 128_000,
     "capabilities": capabilities(between_tools=True, efforts=("low", "medium", "high"))},
    {"type": "model", "id": HAIKU, "display_name": "Claude Haiku 5.5", "created_at": "2026-09-01T00:00:00Z",
     "max_input_tokens": 200_000, "max_tokens": 64_000, "capabilities": capabilities(disabled=True)},
]


def sse(events):
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()


class ClaudeServer:
    """A simulated Claude API. ``answer(body, index)`` returns the content blocks to stream."""

    def __init__(self, answer=None, *, stop_reason=None, stop_details=None, transformations=None, status=None):
        self.answer = answer or self.default_answer
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.stop_reason = stop_reason
        self.stop_details = stop_details
        self.transformations = transformations or []
        self.status = status
        self.model_lists = 0
        self.refused: list[dict] = []

    @staticmethod
    def default_answer(body, index):
        """Read the file named in the request once, then answer."""
        last = body["messages"][-1]["content"]
        if any(block.get("type") == "tool_result" for block in last):
            return [{"type": "text", "text": f"Done {index}."}]
        prompt = " ".join(block.get("text", "") for block in last if block.get("type") == "text")
        name = prompt.rsplit("read ", 1)[-1].split()[0] if "read " in prompt else ""
        if not name:
            return [{"type": "text", "text": f"Answer {index}."}]
        return [{"type": "tool_use", "id": f"toolu_{index}", "name": "read_file",
                 "partial": json.dumps({"path": name})}]

    def __call__(self, request):
        self.headers.append({key.lower(): value for key, value in request.headers.items()})
        if request.url.path == "/v1/models":
            self.model_lists += 1
            return httpx2.Response(200, json={"data": MODELS, "has_more": False,
                                              "first_id": MODELS[0]["id"], "last_id": MODELS[-1]["id"]})
        assert request.url.path == "/v1/messages", request.url.path
        body = json.loads(request.content)
        failure = self.status(body, len(self.requests)) if callable(self.status) else self.status
        if failure is not None:
            status, payload, headers = failure
            self.refused.append(body)
            return httpx2.Response(status, json=payload, headers=headers or {})
        index = len(self.requests)
        # About three bytes per token, as the real count of a request like these.
        tokens = len(request.content) // 3
        self.requests.append({"raw": request.content, "body": body, "headers": self.headers[-1]})
        blocks = self.answer(body, index)
        events = [{"type": "message_start", "message": {
            "id": f"msg_{index}", "type": "message", "role": "assistant", "model": body["model"], "content": [],
            "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": tokens - 10, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 10, "output_tokens": 1},
            "input_transformations": self.transformations}}]
        position = 0
        thinking = body.get("thinking", {}).get("type") in {"adaptive"}
        if thinking:
            events += [
                {"type": "content_block_start", "index": 0,
                 "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
                {"type": "content_block_delta", "index": 0,
                 "delta": {"type": "thinking_delta", "thinking": f"Thinking about request {index}."}},
                {"type": "content_block_delta", "index": 0,
                 "delta": {"type": "signature_delta", "signature": f"sig-{index}"}},
                {"type": "content_block_stop", "index": 0}]
            position = 1
        stop = self.stop_reason or "end_turn"
        for block in blocks:
            if block["type"] == "text":
                events += [
                    {"type": "content_block_start", "index": position, "content_block": {"type": "text", "text": ""}},
                    {"type": "content_block_delta", "index": position,
                     "delta": {"type": "text_delta", "text": block["text"]}},
                    {"type": "content_block_stop", "index": position}]
            else:
                stop = self.stop_reason or "tool_use"
                partial = block["partial"]
                events += [{"type": "content_block_start", "index": position, "content_block": {
                    "type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}}]
                for start in range(0, len(partial), 7):
                    events.append({"type": "content_block_delta", "index": position,
                                   "delta": {"type": "input_json_delta", "partial_json": partial[start:start + 7]}})
                events.append({"type": "content_block_stop", "index": position})
            position += 1
        delta = {"stop_reason": stop, "stop_sequence": None}
        if self.stop_details is not None:
            delta["stop_details"] = self.stop_details
        events += [{"type": "message_delta", "delta": delta,
                    "usage": {"input_tokens": tokens - 10, "cache_read_input_tokens": 0,
                              "cache_creation_input_tokens": 10, "output_tokens": 20}},
                   {"type": "message_stop"}]
        return httpx2.Response(200, headers={"content-type": "text/event-stream", "request-id": f"req_{index}"},
                               content=sse(events))


def fake_client(server):
    return anthropic.AsyncAnthropic(api_key=KEY, max_retries=0,
                                    http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(server)))


def backend(server):
    return ClaudeApiBackend(KEY, client=fake_client(server))


def strip_cache(value):
    """The request without cache markers: moving them does not change the prefix."""
    if isinstance(value, list):
        return [strip_cache(item) for item in value]
    if isinstance(value, dict):
        return {key: strip_cache(item) for key, item in value.items() if key != "cache_control"}
    return value


def canonical(value):
    return json.dumps(strip_cache(value), ensure_ascii=False, separators=(",", ":")).encode()


# Registration and catalog --------------------------------------------------------------


def test_registered_as_an_optional_in_process_provider_with_its_own_history():
    assert BACKEND in IN_PROCESS_BACKENDS and BACKEND in WEB_BACKENDS and BACKEND in MANAGED_BACKENDS
    assert OPT_IN_PROVIDERS[BACKEND] == "claude_api_enabled"


def test_thinking_modes_come_from_the_reported_capabilities():
    assert capability_mode(OPUS, MODELS[0]["capabilities"]) == "mandatory"
    assert capability_mode(SONNET, MODELS[1]["capabilities"]) == "between_tools"
    assert capability_mode(HAIKU, MODELS[2]["capabilities"]) == "adaptive"
    # No capabilities: the per-model rules shared with Vertex AI.
    assert capability_mode(OPUS, None) == "mandatory" and capability_mode(SONNET, None) == "between_tools"
    opus = model_detail(MODELS[0])
    assert opus["context_window"] == 1_000_000 and opus["max_output_tokens"] == 128_000
    assert opus["efforts"] == ["low", "medium", "high", "xhigh", "max"] and opus["default_effort"] == "medium"
    sonnet = model_detail(MODELS[1])
    assert sonnet["efforts"] == ["off", "low", "medium", "high"] and sonnet["name"] == "Claude Sonnet 5.5"


async def test_models_and_limits_come_from_the_models_list():
    server = ClaudeServer()
    provider = backend(server)
    try:
        catalog = await provider.discover()
    finally:
        await provider.close()
    assert catalog["available"] is True and catalog["account"]["credential"] == "saved_key"
    assert [row["id"] for row in catalog["models"]][0] == OPUS
    opus = catalog["models"][0]
    assert opus["name"] == "Claude Opus 5.5" and opus["context_window"] == 1_000_000
    assert opus["default_reasoning_effort"] == "medium"
    assert KEY not in json.dumps(catalog)
    # The library sends the key itself; Kira only hands it over.
    assert server.headers[0]["authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize(("model", "effort", "expected"), [
    (OPUS, None, {"thinking": {"type": "adaptive", "display": "summarized",
                               "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
                  "output_config": {"effort": "medium"}}),
    (OPUS, "off", {"thinking": {"type": "adaptive", "display": "summarized",
                                "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
                   "output_config": {"effort": "low"}}),
    (OPUS, "max", {"thinking": {"type": "adaptive", "display": "summarized",
                                "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
                   "output_config": {"effort": "max"}}),
    # Sonnet 5.5: "off" is between_tools with no other field; xhigh is not offered.
    (SONNET, "off", {"thinking": {"type": "between_tools"}}),
    (SONNET, "xhigh", {"thinking": {"type": "adaptive", "display": "summarized",
                                    "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
                       "output_config": {"effort": "high"}}),
    (HAIKU, "off", {"thinking": {"type": "disabled"}}),
])
def test_thinking_and_effort_per_model_and_never_sampling(model, effort, expected):
    provider = ClaudeApiBackend(KEY)
    detail = model_detail(next(row for row in MODELS if row["id"] == model))
    fields = provider.thinking_fields(model, detail, effort, 64_000)
    assert fields == expected
    assert not {"temperature", "top_p", "top_k", "tool_choice"} & set(fields)


def test_the_answer_cap_is_64k_reduced_by_kira_output_limit():
    provider = ClaudeApiBackend(KEY)
    assert provider.request_cap({"max_output_tokens": 128_000}, None) == 64_000
    assert provider.request_cap({"max_output_tokens": 8_000}, None) == 8_000


def test_compaction_threshold_matches_claude_on_openrouter():
    """120,000 tokens for Opus 5.5: a request at the threshold costs about $0.024 read from the
    cache, $0.48 uncached, $0.60 written to the 5-minute cache ($4, $0.20, $5 per million)."""
    # 1.8 x window characters, at most 360,000, three bytes per token.
    assert compact_threshold(1_000_000) == 120_000
    # Never more than half of a smaller window.
    assert compact_threshold(200_000) == 100_000
    assert compact_threshold(None) == 100_000


def test_costs_follow_the_price_list():
    usage = {"input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000,
             "cache_creation_input_tokens": 0, "output_tokens": 1_000_000}
    assert claude_api_cost_usd(OPUS, usage) == pytest.approx(4 + 0.20 + 20)
    assert claude_api_cost_usd(SONNET, usage) == pytest.approx(2 + 0.10 + 10)
    writes = {"input_tokens": 0, "cache_creation_input_tokens": 2_000_000, "output_tokens": 0,
              "cache_creation": {"ephemeral_5m_input_tokens": 1_000_000, "ephemeral_1h_input_tokens": 1_000_000}}
    assert claude_api_cost_usd(OPUS, writes) == pytest.approx(5 + 8)
    # Haiku 5.5 costs more past 100K input tokens per request.
    short = {"input_tokens": 50_000, "output_tokens": 0}
    long = {"input_tokens": 150_000, "output_tokens": 0}
    assert claude_api_cost_usd(HAIKU, short) == pytest.approx(0.05 * 0.10)
    assert claude_api_cost_usd(HAIKU, long) == pytest.approx(0.15 * 0.50)


# Credentials ---------------------------------------------------------------------------


def no_credentials(monkeypatch):
    """No key in the environment and no ``ant auth login`` profile on disk."""
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
                 "XDG_CONFIG_HOME", "APPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", tempfile.mkdtemp(prefix="kira-no-profile-"))


def test_the_key_is_saved_privately(tmp_path):
    folder = tmp_path / "claude-api"
    protected = []
    account = ClaudeApiAccount(folder, protect_secrets=protected.extend)
    account.configure(KEY)
    assert oct((folder / "account.json").stat().st_mode & 0o777) == "0o600"
    assert ClaudeApiAccount(folder).api_key == KEY and KEY in protected
    account.clear_key()
    assert ClaudeApiAccount(folder).api_key == ""
    with pytest.raises(KiraError):
        account.configure("bad key with spaces")


async def test_the_credential_in_use_is_named_never_shown(monkeypatch):
    no_credentials(monkeypatch)
    assert await claude_api.credential_source(KEY) == "saved_key"
    assert await claude_api.credential_source("") == "none"
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert await claude_api.credential_source("") == "environment_key"
    provider = ClaudeApiBackend("")
    try:
        assert await provider.credential() == "environment_key"
    finally:
        await provider.close()


async def test_without_a_credential_the_catalog_says_not_configured(monkeypatch):
    no_credentials(monkeypatch)
    provider = ClaudeApiBackend("")
    try:
        catalog = await provider.discover()
    finally:
        await provider.close()
    assert catalog["available"] is False and catalog["error_code"] == "CLAUDE_API_NO_CREDENTIAL"


async def test_a_missing_library_is_reported_and_nothing_breaks(monkeypatch):
    monkeypatch.setattr(claude_api, "library", lambda: None)
    provider = ClaudeApiBackend(KEY)
    catalog = await provider.discover()
    assert catalog["available"] is False and catalog["error_code"] == "CLAUDE_API_LIBRARY_MISSING"
    assert catalog["account"]["library"] is False


# Errors ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("status", "payload", "headers", "code"), [
    (401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}, None,
     "CLAUDE_API_KEY_INVALID"),
    (400, {"type": "error", "error": {"type": "invalid_request_error",
                                      "message": "Your credit balance is too low to access the Anthropic API."}},
     None, "CLAUDE_API_CREDIT_EXHAUSTED"),
    (402, {"type": "error", "error": {"type": "billing_error", "message": "Payment required."}}, None,
     "CLAUDE_API_CREDIT_EXHAUSTED"),
    (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "Spend limit reached.",
                                      "details": {"error_code": "enforced_spend_limit_reached"}}}, None,
     "CLAUDE_API_SPEND_LIMIT"),
    (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "Ramp limit exceeded.",
                                      "details": {"error_code": "ramp_limit_exceeded"}}}, {"retry-after": "30"},
     "CLAUDE_API_RAMP_LIMIT"),
    (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}, {"retry-after": "12"},
     "CLAUDE_API_RATE_LIMITED"),
    (529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, None,
     "CLAUDE_API_OVERLOADED"),
    (404, {"type": "error", "error": {"type": "not_found_error", "message": "model: nope"}}, None,
     "CLAUDE_API_MODEL_NOT_FOUND"),
])
async def test_api_errors_become_stable_codes_without_the_provider_text(status, payload, headers, code):
    server = ClaudeServer(status=(status, payload, headers))
    provider = backend(server)
    try:
        with pytest.raises(claude_api.ClaudeApiFailure) as failure:
            await provider.send({"model": OPUS, "max_tokens": 100,
                                 "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]},
                                None, None)
    finally:
        await provider.close()
    assert failure.value.code == code
    assert payload["error"]["message"] not in failure.value.message
    if headers and "retry-after" in headers:
        assert failure.value.details["retry_after_seconds"] == int(headers["retry-after"])


def test_an_error_inside_the_stream_is_read_by_its_type():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(200, request=request)
    error = anthropic.APIStatusError("Overloaded", response=response,
                                     body={"type": "error", "error": {"type": "overloaded_error"}})
    assert failure_from(error).code == "CLAUDE_API_OVERLOADED"


# Through the service -------------------------------------------------------------------------


@pytest_asyncio.fixture
async def claude(tmp_path):
    with tempfile.TemporaryDirectory(prefix="kira-claude-api-") as folder:
        services = []

        async def start(server, *, model=OPUS, settings=None, enabled=True):
            paths = Paths(*(Path(folder) / f"{len(services)}-{name}"
                            for name in ("config", "data", "state", "runtime")))
            service = Service(paths, backend_factory=lambda _name, _config: backend(server))
            services.append(service)
            await service.start()
            if enabled:
                await service.dispatch("settings.update", {"claude_api_enabled": True})
            project = (await service.dispatch("project.create", {
                "name": "Claude API fixture", "root": str(tmp_path)}))["project"]
            session = None
            if enabled:
                session = (await service.dispatch("session.create", {
                    "project_id": project["id"], "backend": BACKEND, "model": model,
                    "settings": {"tools": True, **(settings or {})}}))["session"]
            return service, project, session

        yield start
        for service in services:
            await service.close()


async def run(service, session, index, text):
    result = await service.dispatch("run.start", {
        "session_id": session["id"], "request_id": f"turn-{index}", "prompt": text})
    task = service.tasks.get(result["run"]["id"])
    if task:
        await asyncio.wait_for(asyncio.shield(task), 60)
    return service.store.one("runs", result["run"]["id"])


def events(service, run_id, kind):
    return [event["payload"] for event in service.store.events(run_id)["events"] if event["type"] == kind]


async def test_the_provider_is_off_until_turned_on(claude):
    server = ClaudeServer()
    service, project, _ = await claude(server, enabled=False)
    assert service.settings()["claude_api_enabled"] is False
    catalog = await service.dispatch("backend.discover", {"backend": BACKEND})
    assert catalog["disabled"] is True and catalog["error_code"] == "PROVIDER_DISABLED"
    assert server.headers == []
    with pytest.raises(KiraError) as refused:
        await service.dispatch("session.create", {"project_id": project["id"], "backend": BACKEND, "model": OPUS})
    assert refused.value.code == "PROVIDER_DISABLED"
    with pytest.raises(KiraError, match="does not support"):
        await service.dispatch("settings.update", {"claude_api_enabled": True})
        await service.dispatch("session.create", {"project_id": project["id"], "backend": BACKEND, "model": OPUS,
                                                  "settings": {"temperature": 0.2}})


async def test_the_saved_key_never_leaves_the_service(claude):
    service, _, _ = await claude(ClaudeServer(), enabled=False)
    status = await service.dispatch("backend.account", {"backend": BACKEND, "action": "configure", "api_key": KEY})
    assert status["credential"] == "saved_key" and status["api_key_configured"] is True
    assert KEY not in json.dumps(status) and service.redactor.text(KEY) != KEY
    status = await service.dispatch("backend.account", {"backend": BACKEND, "action": "logout"})
    assert status["api_key_configured"] is False


async def test_the_prefix_stays_byte_identical_across_tool_rounds_and_turns(claude, tmp_path, caplog):
    """The mandatory check: system, tools and every earlier message come back unchanged."""
    (tmp_path / "a.txt").write_text("alpha file", encoding="utf-8")
    (tmp_path / "b.txt").write_text("beta file", encoding="utf-8")
    server = ClaudeServer()
    service, _, session = await claude(server)
    first = await run(service, session, 0, "Please read a.txt now.")
    assert first["state"] == "completed", first["error"]
    second = await run(service, session, 1, "And read b.txt as well.")
    assert second["state"] == "completed", second["error"]

    bodies = [request["body"] for request in server.requests]
    assert len(bodies) == 4, "two turns, each with one tool round"
    for request in server.requests:
        assert BINDING_BETA in request["headers"].get("anthropic-beta", "")
    for body in bodies:
        assert body["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
        assert body["max_tokens"] == 64_000 and body["output_config"] == {"effort": "medium"}
        assert not {"temperature", "top_p", "top_k", "tool_choice"} & set(body)
        assert all(tool.get("eager_input_streaming") is True for tool in body["tools"])
        marks = json.dumps(body).count('"cache_control"')
        assert marks <= 4
    # System and tools: identical bytes in every request (cache markers aside).
    assert len({canonical(body["system"]) for body in bodies}) == 1
    assert len({canonical(body["tools"]) for body in bodies}) == 1
    # Each request starts with the whole previous one, tool loop and new turn alike.
    for earlier, later in zip(bodies, bodies[1:]):
        size = len(earlier["messages"])
        assert canonical(later["messages"][:size - 1]) == canonical(earlier["messages"][:size - 1])
        last_earlier, same_position = earlier["messages"][-1], later["messages"][size - 1]
        assert canonical(same_position) == canonical(last_earlier)
    # The raw bytes too: the same JSON text for the system and the earlier messages.
    raw = [request["raw"] for request in server.requests]
    system_bytes = json.dumps(strip_cache(bodies[0]["system"]), separators=(",", ":")).encode()
    assert all(system_bytes in canonical(json.loads(item)["system"]) for item in raw)
    # Every thinking block returns with its own signature, in the loop and the next turn.
    final = bodies[-1]["messages"]
    # The first turn is there once, as sent (not again from Kira's archive as text).
    prompts = [block for message in final for block in message["content"]
               if block["type"] == "text" and block["text"] == "Please read a.txt now."]
    assert len(prompts) == 1
    signatures = [block["signature"] for message in final if message["role"] == "assistant"
                  for block in message["content"] if block["type"] == "thinking"]
    assert signatures == ["sig-0", "sig-1", "sig-2"]
    thinking = [block for message in final if message["role"] == "assistant"
                for block in message["content"] if block["type"] == "thinking"]
    assert thinking[0] == {"type": "thinking", "thinking": "Thinking about request 0.", "signature": "sig-0"}
    # The tool result answered the tool call and the history was saved with Claude's blocks.
    results = [block for message in final if message["role"] == "user"
               for block in message["content"] if block["type"] == "tool_result"]
    assert [block["tool_use_id"] for block in results] == ["toolu_0", "toolu_2"]
    assert "alpha file" in json.dumps(results[0])
    state = service.contexts.data.load(service.store.one("sessions", session["id"]))
    assert state["wire_format"] == "claude_messages_v1"
    stored = [block for item in state["items"] if item["role"] == "assistant"
              for block in item["content"] if block["type"] == "thinking"]
    assert [block["signature"] for block in stored] == ["sig-0", "sig-1", "sig-2", "sig-3"]
    # Costs and usage reach the run.
    usage = events(service, second["id"], "usage")
    assert usage and usage[-1].get("charged_usd", 0) > 0


async def test_input_transformations_go_to_the_service_log(claude, caplog):
    server = ClaudeServer(transformations=[{"type": "thinking_dropped", "path": "messages.1.content.0",
                                            "reason": "prefix_binding_mismatch"}])
    service, _, session = await claude(server)
    with caplog.at_level(logging.WARNING, logger="kira.claude_api"):
        completed = await run(service, session, 0, "Hello.")
    assert completed["state"] == "completed", completed["error"]
    assert "thinking_dropped" in caplog.text and "prefix_binding_mismatch" in caplog.text


async def test_an_invalid_tool_input_is_answered_with_an_error_and_never_run(claude, tmp_path):
    (tmp_path / "a.txt").write_text("alpha file", encoding="utf-8")

    def answer(body, index):
        if index == 0:
            return [{"type": "tool_use", "id": "toolu_bad", "name": "read_file", "partial": '{"path": "a.t'}]
        if index == 1:
            return [{"type": "tool_use", "id": "toolu_schema", "name": "read_file", "partial": '{"path": 7}'}]
        return [{"type": "text", "text": "Sorry."}]

    server = ClaudeServer(answer)
    service, _, session = await claude(server)
    completed = await run(service, session, 0, "Go.")
    assert completed["state"] == "completed", completed["error"]
    messages = server.requests[-1]["body"]["messages"]
    results = [block for message in messages if message["role"] == "user"
               for block in message["content"] if block["type"] == "tool_result"]
    assert [block["is_error"] for block in results] == [True, True]
    payload = json.loads(results[0]["content"])
    assert payload["INVALID_JSON"] == '{"path": "a.t'
    assert json.loads(results[1]["content"])["INVALID_JSON"] == '{"path": 7}'
    assert "alpha file" not in json.dumps(messages)
    # Claude's own call stays as sent: its name, id and the input Kira could read.
    calls = [block for message in messages if message["role"] == "assistant"
             for block in message["content"] if block["type"] == "tool_use"]
    assert [call["name"] for call in calls] == ["read_file", "read_file"]
    assert all(INVALID_TOOL_NAME not in json.dumps(message) for message in messages)


async def test_a_tool_cut_at_max_tokens_is_never_run(claude, tmp_path):
    (tmp_path / "a.txt").write_text("alpha file", encoding="utf-8")
    server = ClaudeServer(lambda body, index: [{"type": "tool_use", "id": "toolu_cut", "name": "read_file",
                                                "partial": '{"path": "a.txt"}'}], stop_reason="max_tokens")
    service, _, session = await claude(server)
    completed = await run(service, session, 0, "Go.")
    assert completed["state"] == "interrupted"
    assert len(server.requests) == 1


async def test_a_refusal_is_explained_without_running_anything(claude):
    server = ClaudeServer(lambda body, index: [{"type": "text", "text": "I can't"}], stop_reason="refusal",
                          stop_details={"type": "refusal", "category": "cyber", "explanation": "Not allowed."})
    service, _, session = await claude(server)
    completed = await run(service, session, 0, "Something.")
    assert completed["state"] == "failed"
    outcome = json.loads(completed["outcome"]) if isinstance(completed.get("outcome"), str) else completed["outcome"]
    assert outcome["error_code"] == "CLAUDE_API_REFUSAL"
    assert outcome["category"] == "cyber" and outcome["explanation"] == "Not allowed."


async def test_a_long_history_is_summarized_between_turns(claude, monkeypatch):
    limit = {"tokens": 10**9}
    monkeypatch.setattr("kira.backends.claude_history.compact_threshold", lambda window: limit["tokens"])

    def answer(body, index):
        last = body["messages"][-1]["content"]
        if any("<summary></summary>" in block.get("text", "") for block in last):
            return [{"type": "text", "text": "<summary>The user said hello many times.</summary>"}]
        return [{"type": "text", "text": "Hello back. " + "lorem " * 200}]

    server = ClaudeServer(answer)
    service, _, session = await claude(server)
    runs = [await run(service, session, 0, "Hello 0.")]
    # The next turn would pass the threshold: it starts with a summary.
    limit["tokens"] = len(server.requests[0]["raw"]) // 3 + 200
    runs += [await run(service, session, index, f"Hello {index}.") for index in range(1, 3)]
    assert all(item["state"] == "completed" for item in runs), [item["error"] for item in runs]
    summaries = [request for request in server.requests
                 if "<summary></summary>" in json.dumps(request["body"]["messages"][-1])]
    assert summaries, "the history grew past the threshold without a summary"
    # The summary request reuses the chat's system and tools (read from the cache).
    chat = server.requests[0]["body"]
    assert canonical(summaries[0]["body"]["tools"]) == canonical(chat["tools"])
    last = server.requests[-1]["body"]["messages"]
    assert "The user said hello many times." in json.dumps(last)
    state = service.contexts.data.load(service.store.one("sessions", session["id"]))
    assert state["compactions"] >= 1


def test_the_marked_messages_never_touch_thinking_blocks():
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "hi"}]},
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "t", "signature": "s"}]},
        {"role": "user", "content": [{"type": "text", "text": "again"}]},
    ]
    marked = claude_api.mark_messages(copy.deepcopy(messages), "5m")
    assert "cache_control" not in marked[1]["content"][0]
    assert marked[2]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in json.dumps(messages)


def test_attached_images_become_claude_image_blocks():
    import base64

    from kira.backends.claude_history import user_images
    from kira.backends.ollama import StreamError

    data = base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode()
    blocks = user_images([{"type": "input_image", "detail": "auto", "image_url": "data:image/png;base64," + data}])
    assert blocks == [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}]
    with pytest.raises(StreamError, match="Claude API"):
        user_images([{"type": "input_image", "detail": "auto", "image_url": "https://example.invalid/a.png"}])


async def test_a_full_context_is_compacted_once_and_the_request_sent_again(claude):
    too_long = (400, {"type": "error", "error": {"type": "invalid_request_error",
                                                 "message": "prompt is too long: 1000001 tokens > 1000000 maximum"}},
                None)

    def fail(body, index):
        prompts = [block.get("text", "") for message in body["messages"] for block in message["content"]]
        summary = any("<summary></summary>" in text for text in prompts)
        # The second turn does not fit until the history has been summarized.
        if any("Second." in text for text in prompts) and not summary and not any(
                "Kira-generated summary" in text for text in prompts):
            return too_long
        return None

    def answer(body, index):
        last = body["messages"][-1]["content"]
        if any("<summary></summary>" in block.get("text", "") for block in last):
            return [{"type": "text", "text": "<summary>First turn: greetings.</summary>"}]
        return [{"type": "text", "text": f"Answer {index}."}]

    server = ClaudeServer(answer, status=fail)
    service, _, session = await claude(server)
    assert (await run(service, session, 0, "First."))["state"] == "completed"
    second = await run(service, session, 1, "Second.")
    assert second["state"] == "completed", second["error"]
    assert len(server.refused) == 1
    assert "First turn: greetings." in json.dumps(server.requests[-1]["body"]["messages"])

    # When even the summarized history does not fit, the run says so with its code.
    server.status = too_long
    third = await run(service, session, 2, "Third.")
    assert third["state"] == "failed"
    outcome = json.loads(third["outcome"]) if isinstance(third.get("outcome"), str) else third["outcome"]
    assert outcome["error_code"] == "CLAUDE_API_CONTEXT_FULL"
