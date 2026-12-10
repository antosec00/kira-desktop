"""Kira-managed context for local Ollama models, through the real service and archive.

Ollama is simulated with a mock transport that counts every request's tokens at
three bytes per token, reports that count back as ``prompt_eval_count`` and
fails the test if a request would not fit the model's window (where a real
Ollama would cut the beginning of the request without saying so).
"""

import asyncio
import json
import math
import re
import tempfile
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from kira.backends.local_context import (
    AGED_MARKER,
    ASSUMED_WINDOW,
    CONDENSED_MARKER,
    LocalContext,
    compact_percent,
    local_policy,
)
from kira.backends.ollama import OllamaBackend
from kira.domain.contracts import KiraError, RunContext
from kira.domain.paths import Paths
from kira.service.server import Service

MODEL = "local-fixture:latest"
WINDOW = 16_384
THRESHOLD = WINDOW * 75 // 100
SOURCES_MARKER = "Available source IDs: "
CORRECTION = "Correction from the user: the release date is 2027-03-01, not 2027-02-01."


def true_tokens(body):
    """The fixture's tokenizer: three bytes per token of Kira's own request envelope."""
    messages = [{key: item[key] for key in ("role", "content", "tool_calls", "tool_name") if key in item}
                for item in body["messages"]]
    envelope = {"model": body["model"], "messages": messages, "tools": body.get("tools", [])}
    return math.ceil(len(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode()) / 3)


def ndjson(message, **terminal):
    record = {"message": message, "done": True, "done_reason": "stop", **terminal}
    return httpx.Response(200, text=json.dumps(record) + "\n",
                          headers={"content-type": "application/x-ndjson"})


class LocalOllama:
    def __init__(self, *, summary="valid", rounds=1, loaded=WINDOW, parameters=None):
        self.summary_mode = summary
        self.rounds = rounds
        self.loaded = loaded
        self.parameters = parameters
        self.requests: list[dict] = []
        self.summaries: list[dict] = []
        self.preloads = 0
        self.issued = 0

    def __call__(self, request):
        path = request.url.path
        if path == "/api/show":
            detail = {"capabilities": ["completion", "tools"],
                      "model_info": {"fixture.context_length": 131_072}}
            if self.parameters:
                detail["parameters"] = self.parameters
            return httpx.Response(200, json=detail)
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": MODEL, "context_length": self.loaded}]
                                             if self.loaded else []})
        if path == "/api/generate":
            self.preloads += 1
            self.loaded = WINDOW
            return httpx.Response(200, json={"model": MODEL, "done": True, "done_reason": "load"})
        body = json.loads(request.content)
        window = body.get("options", {}).get("num_ctx") or self.loaded or ASSUMED_WINDOW
        tokens = true_tokens(body)
        # Past its window a real Ollama drops the beginning of the request silently.
        assert tokens < window, f"request of {tokens} tokens does not fit the {window}-token window"
        if "format" in body:
            self.summaries.append(body)
            prompt = body["messages"][-1]["content"]
            sources = json.loads(prompt.split(SOURCES_MARKER, 1)[1].split("\n", 1)[0])
            if self.summary_mode == "invalid":
                return ndjson({"role": "assistant", "content": "Sure! Here is a summary: the user read files."},
                              prompt_eval_count=tokens, eval_count=12)
            return ndjson({"role": "assistant", "content": json.dumps({
                "summary": "Synthetic summary of older turns", "memory": [
                    {"kind": "result", "text": "Older files were read", "source_ids": [sources[0]],
                     "status": "claim"}]})}, prompt_eval_count=tokens, eval_count=40)
        self.requests.append({"body": body, "tokens": tokens})
        done = (sum(message["role"] == "tool" for message in body["messages"]) if self.rounds == 1
                else self.issued)
        if done < self.rounds:
            self.issued += 1
            prompt = next(m["content"] for m in reversed(body["messages"]) if m["role"] == "user"
                          and m["content"].startswith("Request"))
            index = int(re.search(r"Request (\d+)", prompt).group(1))
            name = f"big-{index}.txt" if self.rounds == 1 else f"part-{done}.txt"
            return ndjson({"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "read_file", "arguments": {"path": name}}}]},
                prompt_eval_count=tokens, eval_count=20)
        prompt = next(m["content"] for m in reversed(body["messages"]) if m["role"] == "user"
                      and m["content"].startswith("Request"))
        return ndjson({"role": "assistant", "content": "Done with " + prompt.split(":", 1)[0]},
                      prompt_eval_count=tokens, eval_count=20)


@pytest_asyncio.fixture
async def local(tmp_path):
    with tempfile.TemporaryDirectory(prefix="kira-local-context-") as folder:
        services = []

        async def start(fake, *, num_ctx=WINDOW, settings=None):
            paths = Paths(*(Path(folder) / f"{len(services)}-{name}"
                            for name in ("config", "data", "state", "runtime")))

            def factory(_name, _config):
                backend = OllamaBackend()
                backend.client = httpx.AsyncClient(base_url=backend.endpoint,
                                                   transport=httpx.MockTransport(fake))
                backend._probed[MODEL] = True
                return backend

            service = Service(paths, backend_factory=factory)
            services.append(service)
            await service.start()
            if settings:
                await service.dispatch("settings.update", settings)
            project = (await service.dispatch("project.create", {
                "name": "Local fixture", "root": str(tmp_path)}))["project"]
            chat_settings = {"tools": True, **({"num_ctx": num_ctx} if num_ctx else {})}
            session = (await service.dispatch("session.create", {
                "project_id": project["id"], "backend": "ollama", "model": MODEL,
                "settings": chat_settings}))["session"]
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
    completed = service.store.one("runs", result["run"]["id"])
    assert completed["state"] == "completed", completed["error"]
    return completed


def events(service, run_id, kind):
    return [event["payload"] for event in service.store.events(run_id)["events"] if event["type"] == kind]


def write_files(root, count, prefix, size=6_000):
    for index in range(count):
        (root / f"{prefix}-{index}.txt").write_text(f"{prefix} {index} " + "lorem ipsum " * (size // 12),
                                                    encoding="utf-8")


async def test_a_long_local_chat_stays_below_the_threshold_with_structured_summaries(local, tmp_path):
    write_files(tmp_path, 30, "big")
    fake = LocalOllama()
    service, _project, session = await local(fake)
    runs = []
    for index in range(30):
        text = CORRECTION if index == 3 else "read the next file and confirm."
        runs.append(await run(service, session, index, text))

    assert max(item["tokens"] for item in fake.requests) < THRESHOLD
    assert fake.summaries, "the chat grew past the threshold without a structured summary"
    for summary in fake.summaries:
        assert summary["format"]["required"] == ["summary", "memory"]
        assert summary["options"]["num_ctx"] == WINDOW and "think" not in summary
    last = fake.requests[-1]["body"]["messages"]
    assert last[0]["role"] == "system"
    # The previous complete turn stays whole, older tool results are shortened.
    assert any(m["content"] == "Done with Request 28" for m in last)
    assert any("big 28 " in m["content"] and AGED_MARKER not in m["content"] for m in last)
    assert any(AGED_MARKER in m["content"] for request in fake.requests for m in request["body"]["messages"])
    compactions = [payload for item in runs for payload in events(service, item["id"], "context.compaction")]
    assert {payload["phase"] for payload in compactions} == {"started", "completed"}
    assert {"kira_structured", "kira_tool_outputs"} <= {payload.get("kind") for payload in compactions}
    status = events(service, runs[-1]["id"], "context.status")[-1]
    assert status["context_window"] == WINDOW and status["compact_threshold"] == THRESHOLD
    assert status["measurement"] == "estimate_calibrated_by_provider_usage"
    state = service.contexts.data.load(service.store.one("sessions", session["id"]))
    assert state["compactions"] >= 2 and state["memory"]
    assert state["wire_format"] == "ollama_chat_v1"
    snapshot = await service.dispatch("session.context", {"project_id": _project["id"], "session_id": session["id"]})
    assert snapshot["mode"] == "automatic_kira" and snapshot["policy"]["compact_threshold"] == THRESHOLD


async def test_an_invalid_summary_falls_back_to_a_digest_that_keeps_user_corrections(local, tmp_path):
    write_files(tmp_path, 16, "big")
    fake = LocalOllama(summary="invalid")
    service, _project, session = await local(fake)
    runs = [await run(service, session, index, CORRECTION if index == 1 else "read the next file.")
            for index in range(16)]

    assert fake.summaries and max(item["tokens"] for item in fake.requests) < THRESHOLD
    notices = [payload["message"] for item in runs for payload in events(service, item["id"], "backend.notice")]
    assert any("did not return a valid context summary" in notice for notice in notices)
    last = fake.requests[-1]["body"]["messages"]
    digest = next(m["content"] for m in last if m["content"].startswith("Kira-generated historical digest"))
    assert "2027-03-01" in digest
    kinds = {payload.get("kind") for item in runs for payload in events(service, item["id"], "context.compaction")}
    assert "kira_digest" in kinds and "kira_structured" not in kinds
    # The originals stay in the chat archive.
    found = service.contexts.data.history.search(session["id"], "2027-03-01")
    assert found["sources"]


async def test_one_request_with_a_hundred_tool_rounds_never_passes_the_threshold(local, tmp_path):
    write_files(tmp_path, 100, "part")
    fake = LocalOllama(rounds=100)
    service, _project, session = await local(fake)
    completed = await run(service, session, 0, "read all the parts.")

    assert len(fake.requests) == 101
    assert max(item["tokens"] for item in fake.requests) < THRESHOLD
    final = fake.requests[-1]["body"]["messages"]
    tools = [m["content"] for m in final if m["role"] == "tool"]
    assert "part 99 " in tools[-1] and AGED_MARKER not in tools[-1]
    # Older rounds are condensed to one line each; the request itself stays first.
    condensed = next(m["content"] for m in final if m["content"].startswith(CONDENSED_MARKER))
    assert "earlier rounds not listed" in condensed and "part-95.txt" in condensed
    prompt = next(i for i, m in enumerate(final) if m["content"].startswith("Request 0"))
    assert final[prompt + 1]["content"] == condensed
    # Each round's whole request and result remain in the chat archive.
    assert service.contexts.data.history.search(session["id"], "part-3.txt")["sources"]
    kinds = {payload.get("kind") for payload in events(service, completed["id"], "context.compaction")}
    assert "kira_tool_outputs" in kinds


async def test_turning_compaction_off_keeps_the_recent_chat_window(local, tmp_path):
    write_files(tmp_path, 2, "big")
    fake = LocalOllama()
    service, _project, session = await local(fake, settings={"ollama_compact_percent": 0})
    first = await run(service, session, 0, "read.")
    assert events(service, first["id"], "context.supplied")[-1]["continuity"]["mode"] == "recent_chat_window"
    assert not events(service, first["id"], "context.status")
    with pytest.raises(KiraError) as refused:
        await service.dispatch("session.context.compact", {"project_id": _project["id"],
                               "session_id": session["id"], "request_id": "manual"})
    assert refused.value.code == "UNSUPPORTED"


@pytest.mark.parametrize("value", [-1, 1, 49, 96, True, "75"])
async def test_the_threshold_setting_is_validated(local, value):
    service, _project, _session = await local(LocalOllama())
    assert service.settings()["ollama_compact_percent"] == 75
    with pytest.raises(KiraError) as failure:
        await service.dispatch("settings.update", {"ollama_compact_percent": value})
    assert failure.value.code == "INVALID_ARGUMENT"
    for accepted in (0, 50, 95):
        await service.dispatch("settings.update", {"ollama_compact_percent": accepted})
        assert service.settings()["ollama_compact_percent"] == accepted


async def test_manual_compaction_of_a_local_chat(local, tmp_path):
    write_files(tmp_path, 4, "big")
    fake = LocalOllama()
    service, project, session = await local(fake)
    for index in range(4):
        await run(service, session, index, "read.")
    params = {"project_id": project["id"], "session_id": session["id"], "request_id": "compact-manual"}
    await service.dispatch("session.context.compact", params)
    if task := service.contexts.tasks.get(params["request_id"]):
        await asyncio.wait_for(asyncio.shield(task), 10)
    operation = (await service.dispatch("session.context.compact", params))["operation"]
    assert operation["status"] == "completed", operation["error"]
    assert operation["compacted"] is True and operation["method"] == "kira_structured"
    assert len(fake.summaries) == 1


# The effective window -----------------------------------------------------------

def context_for(settings, fake):
    async def emit(_kind, _payload):
        pass

    async def unused(*_args):
        raise AssertionError("not used")

    backend = OllamaBackend()
    backend.client = httpx.AsyncClient(base_url=backend.endpoint, transport=httpx.MockTransport(fake))
    ctx = RunContext(run_id="run", project={"id": "project", "root": "/nonexistent"},
                     session={"backend": "ollama", "model": MODEL, "settings": settings},
                     prompt="Hello", supplied_context="", emit=emit, execute_tool=unused,
                     approve=unused, cancel=asyncio.Event())
    return LocalContext(backend, ctx), backend


@pytest.mark.parametrize(("settings", "fake", "window", "source", "preloads"), [
    ({"num_ctx": 8192}, LocalOllama(loaded=0), 8192, "ollama_requested_num_ctx", 0),
    ({"num_ctx": 262_144}, LocalOllama(loaded=0), 131_072, "ollama_requested_num_ctx", 0),
    ({}, LocalOllama(loaded=40_960), 40_960, "ollama_loaded_model", 0),
    ({}, LocalOllama(loaded=0, parameters="temperature 0.7\nnum_ctx 12288"), 12_288, "ollama_modelfile", 0),
    ({}, LocalOllama(loaded=0), WINDOW, "ollama_loaded_model", 1),
])
async def test_the_window_is_the_one_ollama_uses(settings, fake, window, source, preloads):
    context, backend = context_for(settings, fake)
    try:
        await context._refresh_policy()
    finally:
        await backend.close()
    assert (context.window, context.policy["capacity_source"]) == (window, source)
    assert context.threshold == window * 75 // 100 and fake.preloads == preloads


async def test_an_unknown_window_is_declared_as_assumed():
    def offline(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        return httpx.Response(500, json={"error": "unavailable"})

    context, backend = context_for({}, offline)
    try:
        await context._refresh_policy()
    finally:
        await backend.close()
    assert context.window == ASSUMED_WINDOW
    assert context.policy["capacity_source"] == "ollama_default_assumed"
    assert context.policy["maximum_verified"] is False


def test_threshold_setting_and_policy():
    assert compact_percent({}) == 75 and compact_percent({"ollama_compact_percent": 0}) == 0
    assert compact_percent({"ollama_compact_percent": 49}) == 75
    policy = local_policy(32_768, 80, "ollama_loaded_model")
    assert policy["compact_threshold"] == 26_214
    assert policy["reserved_tokens"] + policy["compact_threshold"] == 32_768


def test_a_cached_prompt_count_never_lowers_the_estimate():
    context, _backend = context_for({"num_ctx": 8192}, LocalOllama())
    messages = [{"role": "user", "content": "x" * 3000}]
    context.observe(messages, {"prompt_eval_count": 1000})
    calibrated = context.ratio
    assert calibrated and calibrated <= 4.0
    # Ollama counted only the tokens it did not reuse from its cache.
    context.observe(messages, {"prompt_eval_count": 50})
    assert context.ratio == calibrated
    notice = context.observe(messages, {"prompt_eval_count": 8100, "eval_count": 60})
    assert notice and "8192-token window" in notice["message"]


async def test_deepseek_keeps_its_own_policy_summary_request_and_layout():
    from kira.backends.deepseek_context import DeepSeekContext, context_policy
    from kira.backends.direct_context import SUMMARY_INSTRUCTIONS, SUMMARY_SCHEMA

    async def emit(_kind, _payload):
        pass

    async def unused(*_args):
        raise AssertionError("not used")

    ctx = RunContext(run_id="run", project={"id": "project", "root": "/nonexistent"},
                     session={"backend": "deepseek_account", "model": "deepseek-fixture", "settings": {}},
                     prompt="Hello", supplied_context="", emit=emit, execute_tool=unused,
                     approve=unused, cancel=asyncio.Event(),
                     context_catalog={"context_window": 131_072, "max_output_tokens": 65_536})
    context = DeepSeekContext(None, ctx)
    assert context.policy == context_policy({"context_window": 131_072, "max_output_tokens": 65_536})
    assert context.WIRE_FORMAT == "deepseek_messages_v1" and context.account_id == "deepseek_account"
    assert context._summary_body("records") == {
        "model": "deepseek-fixture", "stream": True, "think": False, "max_tokens": 8192,
        "messages": [{"role": "system", "content": SUMMARY_INSTRUCTIONS},
                     {"role": "user", "content": "records"}],
        "format": {"type": "json_schema", "name": "kira_context_summary", "schema": SUMMARY_SCHEMA}}
    context.fixed_messages = [{"role": "system", "content": "s"}]
    assert context._wire([{"role": "user", "content": "h"}], [{"role": "user", "content": "t"}]) == [
        {"role": "system", "content": "s"}, {"role": "user", "content": "h"}, {"role": "user", "content": "t"}]
    with pytest.raises(KiraError, match="The current DeepSeek request alone exceeds"):
        await context._compact_if_needed([{"role": "user", "content": "x" * 400_000}], reason="capacity")
