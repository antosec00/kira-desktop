"""The same long turn, provider family by provider family: one block, no empty replies, real commands.

Kira's own tool loop runs in a throwaway service with the real backends; the providers are fakes
(httpx.MockTransport, and httpx2.MockTransport behind the real anthropic library for Claude API).
Codex, Claude Code, OpenAI direct and DeepSeek Web run outside that loop: their event sequences
come from their own code. Nothing reaches the network and no real key is used.
"""

import asyncio
import copy
import json
import os
import re
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx
import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from kira.domain.paths import Paths
from kira.ui.controller import Workspace

# The fake Kira Cloud answers by host name: the built-in addresses, not the test ones.
pytestmark = pytest.mark.usefixtures("builtin_kira_cloud_addresses")

Json = dict[str, Any]

TOKEN_COMMAND = "echo curl -s -H 'Authorization: Bearer s3cr3tT0ken0123456789' https://example.org/api/dati"
# Rounds with tools only (as Claude Opus often does), one with a sentence before its tool, one with
# two tools, a command carrying a token, and the answer.
ROUNDS: list[tuple[str, list[tuple[str, Json]]]] = [
    ("", [("run_command", {"argv": ["bash", "-lc", "ls -la"], "description": "Guarda i file del progetto"})]),
    ("Ora cerco i TODO nel progetto.", [("run_command", {"argv": ["grep", "-rn", "TODO", "."]})]),
    ("", [("read_file", {"path": "README.md"})]),
    ("", [("run_command", {"argv": ["bash", "-lc", "printf 'uno\\n' && echo fatto"]})]),
    ("", [("run_command", {"argv": ["bash", "-lc", TOKEN_COMMAND]}), ("read_file", {"path": "note.md"})]),
    ("Fatto: il progetto ha 2 file e nessun TODO aperto.", []),
]
PROMPT = "Controlla il progetto e dimmi cosa trovi"


class Script:
    def __init__(self, rounds: list[tuple[str, list[tuple[str, Json]]]] | None = None) -> None:
        self.index = 0
        self.rounds = rounds or ROUNDS

    def next(self) -> tuple[str, list[tuple[str, Json]]]:
        text, calls = self.rounds[min(self.index, len(self.rounds) - 1)]
        self.index += 1
        return text, calls


def sse(records: list[Json]) -> httpx.Response:
    text = "".join(f"data: {json.dumps(record)}\n\n" for record in records) + "data: [DONE]\n\n"
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


def chat_completions(script: Script, body: Json) -> httpx.Response:
    """OpenAI Chat Completions, streamed (Kira Cloud, OpenRouter, OpenAI-compatible endpoint)."""
    tools = body.get("tools") or []
    usage = {"prompt_tokens": 1000, "completion_tokens": 40, "total_tokens": 1040}
    if tools and tools[0]["function"]["name"] == "kira_probe":
        token = re.search(r"value (\w+)", body["messages"][0]["content"]).group(1)
        delta = {"tool_calls": [{"index": 0, "id": "probe", "type": "function",
                                 "function": {"name": "kira_probe", "arguments": json.dumps({"value": token})}}]}
        return sse([{"choices": [{"index": 0, "delta": delta, "finish_reason": "tool_calls"}]},
                    {"choices": [], "usage": usage}])
    text, calls = script.next()
    records: list[Json] = []
    if text:
        records.append({"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]})
    if calls:
        delta = {"tool_calls": [{"index": i, "id": f"call-{script.index}-{i}", "type": "function",
                                 "function": {"name": name, "arguments": json.dumps(args)}}
                                for i, (name, args) in enumerate(calls)]}
        records.append({"choices": [{"index": 0, "delta": delta, "finish_reason": "tool_calls"}]})
    else:
        records.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
    records.append({"choices": [], "usage": usage})
    return sse(records)


def kira_cloud_handler(script: Script):
    config = {"ok": True, "gateway": {"base_url": "https://cloud.kiradesktop.com/v1", "auth": "desktop_token"},
              "user": {"id": 1, "email": "prova@example.com", "name": "Prova"},
              "plan": {"tier": "kira_start", "label": "Kira Start", "active": True},
              "limits": {"max_concurrent": 3, "max_rpm": 40, "max_output_tokens": 16000},
              "balance": {"currency": "EUR", "monthly_limit": 20.0, "monthly_used": 0.0,
                          "monthly_remaining": 20.0, "total_remaining": 20.0}}
    models = {"object": "list", "data": [{
        "id": "kira-auto", "name": "Kira Auto", "family": "Prova", "context_length": 200_000,
        "max_output_tokens": 16000,
        "capabilities": {"vision": True, "tools": True, "reasoning": False, "temperature": True, "prompt_cache": True},
        "pricing": {"usd": {"input_per_mtok": 3.0, "output_per_mtok": 15.0, "cached_input_per_mtok": 0.3}}}]}

    def handler(request):
        if request.url.host == "kiradesktop.com":
            return httpx.Response(200, json=config)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=models)
        return chat_completions(script, json.loads(request.content))
    return handler


def openrouter_handler(script: Script):
    row = {"id": "prova/modello", "name": "Modello di prova", "context_length": 200_000,
           "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
           "top_provider": {"context_length": 200_000, "max_completion_tokens": 16_000},
           "supported_parameters": ["tools", "tool_choice", "temperature", "max_tokens"],
           "pricing": {"prompt": "0.000003", "completion": "0.000015"}}

    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [row]})
        if request.url.path.endswith("/key"):
            return httpx.Response(200, json={"data": {"usage": 0.0, "limit": None}})
        return chat_completions(script, json.loads(request.content))
    return handler


def endpoint_handler(script: Script):
    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": [{"id": "prova-model", "object": "model"}]})
        if request.method == "GET":
            return httpx.Response(404, json={})
        return chat_completions(script, json.loads(request.content))
    return handler


def google_handler(script: Script):
    def handler(request):
        text, calls = script.next()
        parts: list[Json] = []
        if text:
            parts.append({"text": text})
        for name, args in calls:
            parts.append({"functionCall": {"name": name, "args": args}})
        record = {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}],
                  "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 40}}
        return httpx.Response(200, text=f"data: {json.dumps(record)}\n\n",
                              headers={"content-type": "text/event-stream"})
    return handler


def ollama_handler(script: Script):
    def handler(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools"], "model_info": {},
                                             "details": {}, "modified_at": "2026-01-01T00:00:00Z"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "prova-model", "context_length": 32_768}]})
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={"model": "prova-model", "done": True, "done_reason": "load"})
        body = json.loads(request.content)
        tools = body.get("tools") or []
        if tools and tools[0]["function"]["name"] == "kira_probe":
            token = re.search(r"value (\w+)", body["messages"][0]["content"]).group(1)
            message: Json = {"role": "assistant", "content": "",
                             "tool_calls": [{"function": {"name": "kira_probe", "arguments": {"value": token}}}]}
        else:
            text, calls = script.next()
            message = {"role": "assistant", "content": text}
            if calls:
                message["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in calls]
        record = {"message": message, "done": True, "done_reason": "stop", "prompt_eval_count": 1000, "eval_count": 40}
        return httpx.Response(200, text=json.dumps(record) + "\n", headers={"content-type": "application/x-ndjson"})
    return handler


CLAUDE_MODEL = {"type": "model", "id": "claude-opus-5-5", "display_name": "Claude Opus 5.5",
                "created_at": "2026-09-01T00:00:00Z", "max_input_tokens": 1_000_000, "max_tokens": 128_000,
                "capabilities": {"thinking": {"supported": True, "types": {
                    "adaptive": {"supported": True}, "between_tools": {"supported": False},
                    "disabled": {"supported": False}, "enabled": {"supported": False}}},
                    "effort": {"supported": True, **{level: {"supported": True}
                                                     for level in ("low", "medium", "high", "xhigh", "max")}},
                    "image_input": {"supported": True}}}


def claude_handler(script: Script):
    """Claude's streamed messages, as tests/test_claude_api.py fakes them: thinking, text, tool_use."""
    import httpx2

    def stream(events):
        return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()

    counter = {"n": 0}

    def handler(request):
        if request.url.path == "/v1/models":
            return httpx2.Response(200, json={"data": [CLAUDE_MODEL], "has_more": False,
                                              "first_id": CLAUDE_MODEL["id"], "last_id": CLAUDE_MODEL["id"]})
        body = json.loads(request.content)
        index = counter["n"]
        counter["n"] += 1
        text, calls = script.next()
        usage = {"input_tokens": 1000, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 10,
                 "output_tokens": 1}
        events: list[Json] = [{"type": "message_start", "message": {
            "id": f"msg_{index}", "type": "message", "role": "assistant", "model": body["model"], "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": usage}}]
        position = 0
        if body.get("thinking", {}).get("type") == "adaptive":
            events += [{"type": "content_block_start", "index": 0,
                        "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
                       {"type": "content_block_delta", "index": 0,
                        "delta": {"type": "thinking_delta", "thinking": "Penso al prossimo passo."}},
                       {"type": "content_block_delta", "index": 0,
                        "delta": {"type": "signature_delta", "signature": f"sig-{index}"}},
                       {"type": "content_block_stop", "index": 0}]
            position = 1
        # Claude often writes a blank text block before a tool call.
        shown = text or ("\n\n" if index % 2 else "")
        if shown:
            events += [{"type": "content_block_start", "index": position, "content_block": {"type": "text", "text": ""}},
                       {"type": "content_block_delta", "index": position, "delta": {"type": "text_delta", "text": shown}},
                       {"type": "content_block_stop", "index": position}]
            position += 1
        for number, (name, args) in enumerate(calls):
            events += [{"type": "content_block_start", "index": position, "content_block": {
                           "type": "tool_use", "id": f"toolu_{index}_{number}", "name": name, "input": {}}},
                       {"type": "content_block_delta", "index": position,
                        "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)}},
                       {"type": "content_block_stop", "index": position}]
            position += 1
        events += [{"type": "message_delta", "delta": {"stop_reason": "tool_use" if calls else "end_turn",
                                                       "stop_sequence": None},
                    "usage": {**usage, "output_tokens": 20}}, {"type": "message_stop"}]
        return httpx2.Response(200, headers={"content-type": "text/event-stream", "request-id": f"req_{index}"},
                               content=stream(events))
    return handler


async def factory_for(backend: str, script: Script, home: Path):
    from kira.backends.claude_api import ClaudeApiBackend
    from kira.backends.google_cloud import GoogleCloudAccount, GoogleCloudBackend
    from kira.backends.kira_cloud import KiraCloudAccount, KiraCloudBackend
    from kira.backends.ollama import OllamaBackend
    from kira.backends.openai_endpoint import OpenAIEndpointBackend
    from kira.backends.openrouter import OpenRouterAccount, OpenRouterBackend
    closers: list[Any] = []
    if backend == "kira_cloud":
        handler = kira_cloud_handler(script)
        account = KiraCloudAccount(home / "kira_cloud",
                                   client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        await account.connect_with_token("kira_usr_" + "de30" * 9)
        closers.append(account)
        return (lambda *_: KiraCloudBackend(account, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
                                            backoff_delays=(0.0, 0.0), first_token_timeout=5.0)), "kira-auto", closers
    if backend == "openrouter":
        handler = openrouter_handler(script)
        router = OpenRouterAccount(home / "openrouter",
                                   client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        router.configure(api_key="sk-or-v1-prova", custom_models=["prova/modello"])
        return (lambda *_: OpenRouterBackend(router, client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler)))), "prova/modello", closers
    if backend == "google_cloud":
        handler = google_handler(script)
        google = GoogleCloudAccount(home / "google")
        google.configure(auth_mode="api_key", project_id="prova-progetto", location="global", api_key="prova-chiave")
        return (lambda *_: GoogleCloudBackend(google, client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler)))), "gemini-3.5-flash", closers
    if backend == "openai_compatible":
        handler = endpoint_handler(script)
        return (lambda *_: OpenAIEndpointBackend("http://127.0.0.1:8080/v1", client=httpx.AsyncClient(
            base_url="http://127.0.0.1:8080/v1", transport=httpx.MockTransport(handler)))), "prova-model", closers
    if backend == "claude_api":
        anthropic = pytest.importorskip("anthropic")
        httpx2 = pytest.importorskip("httpx2")
        handler = claude_handler(script)
        client = anthropic.AsyncAnthropic(api_key="sk-ant-test-0000", max_retries=0,
                                          http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
        return (lambda *_: ClaudeApiBackend("sk-ant-test-0000", client=client)), "claude-opus-5-5", closers
    handler = ollama_handler(script)

    def ollama(*_: Any) -> OllamaBackend:
        local = OllamaBackend("http://127.0.0.1:11434")
        local.client = httpx.AsyncClient(base_url=local.endpoint, transport=httpx.MockTransport(handler))
        return local
    return ollama, "prova-model", closers


async def service_events(backend: str, base: Path) -> list[Json]:
    from kira.service.server import Service
    script = Script()
    root = base / "progetto"
    root.mkdir(parents=True)
    (root / "README.md").write_text("# Ricerca di prova\n\nDati di prova.\n", encoding="utf-8")
    (root / "note.md").write_text("Note di prova.\n", encoding="utf-8")
    factory, model, closers = await factory_for(backend, script, base / "accounts")
    service = Service(Paths(*(base / name for name in ("config", "data", "state", "runtime"))),
                      backend_factory=factory)
    await service.start()
    try:
        await service.dispatch("settings.update", {f"{backend}_enabled": True})
        project = (await service.dispatch("project.create", {"name": "Ricerca di prova", "root": str(root),
                                                             "permission": "trusted_host"}))["project"]
        chat = (await service.dispatch("session.create", {"project_id": project["id"], "backend": backend,
                                                          "model": model, "settings": {"tools": True}}))["session"]
        started = await service.dispatch("run.start", {"session_id": chat["id"], "request_id": "r-1",
                                                       "prompt": PROMPT})
        run_id = started["run"]["id"]
        task = service.tasks.get(run_id)
        if task is not None:
            await asyncio.wait_for(asyncio.shield(task), 60)
        run = service.store.one("runs", run_id)
        events = service.store.events(run_id)["events"]
        assert run["state"] == "completed", run.get("error")
    finally:
        await service.close()
        for item in closers:
            await item.close()
    return [{"type": event["type"], "payload": event["payload"]} for event in events]


def outside_loop_events(backend: str) -> list[Json]:
    """Codex, Claude Code, OpenAI direct and DeepSeek Web: the events their own code records."""
    from kira.backends import claude_code
    from kira.backends.codex import CodexBackend
    from kira.service.redaction import Redactor
    sequence: list[Json] = []
    if backend == "codex":
        class Context:
            def __init__(self) -> None:
                self.events: list[Json] = []
                self.client_tools: list[Json] = []
                self.mode = "execute"
                self.permission = "trusted_host"

            async def emit(self, kind: str, payload: Json) -> None:
                self.events.append({"type": kind, "payload": payload})

        async def codex() -> list[Json]:
            context = Context()
            backend_object = CodexBackend.__new__(CodexBackend)
            items = [
                ("commandExecution", {"command": "/bin/bash -lc 'ls -la'", "cwd": "/progetto", "exitCode": 0,
                                      "status": "completed"}),
                ("agentMessage", {"text": ROUNDS[1][0]}),
                ("commandExecution", {"command": "/bin/bash -lc 'grep -rn TODO .'", "cwd": "/progetto",
                                      "exitCode": 0, "status": "completed"}),
                ("commandExecution", {"command": "/bin/bash -lc \"sed -n '1,80p' README.md\"", "cwd": "/progetto",
                                      "exitCode": 0, "status": "completed"}),
                ("commandExecution", {"command": f"/bin/bash -lc \"{TOKEN_COMMAND}\"", "cwd": "/progetto",
                                      "exitCode": 0, "status": "completed"}),
                ("agentMessage", {"text": ROUNDS[-1][0]}),
            ]
            for number, (kind, fields) in enumerate(items):
                item = {"type": kind, "id": f"item-{number}", **fields}
                if kind != "agentMessage":
                    await backend_object._item(context, "item/started", item, set())
                await backend_object._item(context, "item/completed", item, set())
            return context.events
        sequence = asyncio.run(codex())
    elif backend == "claude_code":
        blocks = [("tool", "Bash", {"command": "ls -la", "description": "Guarda i file del progetto"}),
                  ("text", ROUNDS[1][0]),
                  ("tool", "Grep", {"pattern": "TODO", "path": "."}),
                  ("tool", "Read", {"file_path": "/progetto/README.md"}),
                  ("tool", "Bash", {"command": TOKEN_COMMAND}),
                  ("text", ROUNDS[-1][0])]
        for number, block in enumerate(blocks):
            if block[0] == "text":
                sequence += [{"type": "message.delta", "payload": {"content": block[1], "item_id": f"cc-{number}"}},
                             {"type": "message.completed", "payload": {"content": block[1], "item_id": f"cc-{number}"}}]
                continue
            name, tool_input = block[1], block[2]
            sequence.append({"type": "tool.started", "payload": {
                "tool_id": f"tu-{number}", "name": claude_code.display_name(name),
                "arguments": claude_code.observed_arguments(name, tool_input), "source": "claude_code"}})
            sequence.append({"type": "tool.completed", "payload": {
                "tool_id": f"tu-{number}", "name": claude_code.display_name(name), "result": {"ok": True}}})
    else:
        # OpenAI direct records a reply only for message items, which have text; DeepSeek Web only
        # the final answer. Their tools go through the service's own execute_tool.
        for number, (text, calls) in enumerate(ROUNDS):
            if text and (backend == "openai_chatgpt" or number == len(ROUNDS) - 1):
                sequence += [{"type": "message.delta", "payload": {"content": text, "item_id": f"m-{number}"}},
                             {"type": "message.completed", "payload": {"content": text, "item_id": f"m-{number}"}}]
            for call, (name, args) in enumerate(calls):
                sequence += [{"type": "tool.started", "payload": {"tool_id": f"t-{number}-{call}", "name": name,
                                                                  "arguments": args}},
                             {"type": "tool.completed", "payload": {"tool_id": f"t-{number}-{call}", "name": name,
                                                                    "result": {"ok": True, "exit_code": 0}}}]
    # As Service.emit does for every event before it is recorded.
    redactor = Redactor(values=())
    return [{"type": event["type"], "payload": redactor.clean(event["payload"], private=True)} for event in sequence]


@pytest.fixture
def chat(qapp, tmp_path):
    views = []

    def show(events: list[Json]) -> Workspace:
        view = Workspace(Paths(*(tmp_path / "ui" / part for part in ("config", "data", "state", "runtime"))))
        views.append(view)
        view.client.request = lambda *args, **kwargs: True
        view._project = {"id": "p", "name": "Ricerca di prova", "root": str(tmp_path), "permission": "trusted_host"}
        view._session = {"id": "s", "project_id": "p", "settings": {}}
        view._runs["r1"] = {"id": "r1", "project_id": "p", "session_id": "s",
                            "created_at": "2026-12-13T10:00:00Z", "state": "running"}
        if not any(event["type"] == "message.user" for event in events):
            events = [{"type": "message.user", "payload": {"content": PROMPT}}, *events]
        for seq, event in enumerate(events, start=1):
            view._event({"run_id": "r1", "seq": seq, "type": event["type"], "payload": copy.deepcopy(event["payload"]),
                         "timestamp": "2026-12-13T10:01:00Z"})
        view._flush()
        return view

    yield show
    for view in views:
        view.close()
        view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def check_one_block(view: Workspace) -> list[Json]:
    rows = view.transcript.rows
    assert not any(row["kind"] == "assistant" and not row["body"].strip() for row in rows)
    starts = [index for index, row in enumerate(rows) if row["toolGroupStart"]]
    assert len(starts) == 1, [(row["kind"], row["body"][:30]) for row in rows]
    header = rows[starts[0]]
    # Warnings (such as a small context window on the endpoint) stay visible, outside the block.
    shown = [row for row in rows if not row["toolGroupHidden"] and row["kind"] != "notice"]
    assert [row["kind"] for row in shown] == ["user", header["kind"], "assistant"]
    assert shown[-1]["body"] == ROUNDS[-1][0] and not shown[-1]["stepHeading"]
    tools = [row for row in rows if row["kind"] == "tool"]
    commands = [row for row in tools if row["receiptKind"] == "command"]
    assert commands and not any(row["receiptLabel"] == "Esecuzione del comando" for row in commands)
    assert not any("bash -lc" in row["receiptLabel"] + row["receiptTarget"] for row in commands)
    masked = [row for row in commands if "Authorization" in row["receiptLabel"] + row["receiptTarget"]]
    assert masked and all("••••" in row["receiptLabel"] + row["receiptTarget"] for row in masked)
    assert not any("s3cr3t" in row["receiptLabel"] + row["receiptTarget"] for row in tools)
    if any(row["kind"] == "assistant" and row["stepHeading"] for row in rows):
        assert header["toolGroupNote"] == ROUNDS[1][0]
    return tools


SERVICE_FAMILIES = ["claude_api", "kira_cloud", "openrouter", "google_cloud", "ollama", "openai_compatible"]


@pytest.mark.parametrize("backend", SERVICE_FAMILIES)
def test_kiras_tool_loop_shows_one_block_per_turn(chat, tmp_path, backend):
    events = asyncio.run(service_events(backend, tmp_path / backend))
    # The loop still records a reply for each request, empty when the model only asked for tools.
    assert any(event["type"] == "message.completed" and not str(event["payload"].get("content") or "").strip()
               for event in events)
    tools = check_one_block(chat(events))
    commands = [row for row in tools if row["receiptKind"] == "command"]
    # The description the model wrote is the label, with the command beneath it; without one,
    # the command itself is the label.
    assert (commands[0]["receiptLabel"], commands[0]["receiptTarget"]) == ("Guarda i file del progetto", "ls -la")
    assert [row["receiptLabel"] for row in commands][1:3] == ["grep -rn TODO .", "printf 'uno\\n' && echo fatto"]
    started = next(event for event in events if event["type"] == "tool.started")
    assert started["payload"]["arguments"] == {"argv": ["bash", "-lc", "ls -la"],
                                               "description": "Guarda i file del progetto"}


@pytest.mark.parametrize("backend", ["codex", "claude_code", "openai_chatgpt", "deepseek_web"])
def test_providers_outside_kiras_loop_show_the_same_block(chat, backend):
    tools = check_one_block(chat(outside_loop_events(backend)))
    labels = [row["receiptLabel"] for row in tools if row["receiptKind"] == "command"]
    assert labels[0] in {"ls -la", "Guarda i file del progetto"}


# The optional description of a command ------------------------------------------------------


def test_run_command_offers_an_optional_short_description(qapp):
    from kira.backends.ollama import RUN_COMMAND_DESCRIPTION, local_tool_schemas, validate_call
    schemas = local_tool_schemas("trusted_host")
    tool = next(item for item in schemas if item["function"]["name"] == "run_command")["function"]
    parameters = tool["parameters"]
    assert parameters["properties"]["description"] == {"type": "string", "description": RUN_COMMAND_DESCRIPTION}
    assert parameters["required"] == ["argv"] and parameters["additionalProperties"] is False
    # One short static sentence: the user's language, one line, the command always shown too.
    assert "user's language" in RUN_COMMAND_DESCRIPTION and "80 characters" in RUN_COMMAND_DESCRIPTION
    assert validate_call("run_command", {"argv": ["ls"]}, schemas) is None
    assert validate_call("run_command", {"argv": ["ls"], "description": "Elenca i file"}, schemas) is None
    refused = validate_call("run_command", {"argv": ["ls"], "description": 5}, schemas)
    assert refused["error"]["message"] == "Invalid argument: description"
    assert "description" not in next(item for item in local_tool_schemas("read_only")
                                     if item["function"]["name"] == "list_files")["function"]["parameters"]["properties"]


@pytest.mark.parametrize("value,cleaned", [
    ("Elenca i file", "Elenca i file"),
    ("  Elenca\n i file\t del progetto  ", "Elenca i file del progetto"),
    ("Legge il file‮ elif li eggeL", "Legge il file elif li eggeL"),
    ("x" * 200, "x" * 79 + "…"),
    (" \n ", ""),
    (5, None), (None, None), (["Elenca"], None),
])
def test_the_description_is_one_printable_line_of_about_80_characters(value, cleaned):
    from kira.domain.command_description import clean_command_description
    assert clean_command_description(value) == cleaned


def test_the_service_cleans_masks_and_keeps_the_description_from_the_runner(chat, tmp_path, monkeypatch):
    from kira.service.server import Service
    from kira.tools import runner as runner_module
    received: list[Json] = []
    original = runner_module.CommandRunner.run

    async def run(self, root, args, cancel, **kwargs):
        received.append(dict(args))
        return await original(self, root, args, cancel, **kwargs)

    monkeypatch.setattr(runner_module.CommandRunner, "run", run)

    async def scenario() -> tuple[list[Json], Json, Json]:
        script = Script(ROUNDS_WITH_SECRET)
        root = tmp_path / "progetto"
        root.mkdir()
        factory, model, _ = await factory_for("ollama", script, tmp_path / "accounts")
        service = Service(Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime"))),
                          backend_factory=factory)
        await service.start()
        try:
            await service.dispatch("settings.update", {"ollama_enabled": True})
            project = (await service.dispatch("project.create", {"name": "Prova", "root": str(root),
                                                                 "permission": "trusted_host"}))["project"]
            session = (await service.dispatch("session.create", {"project_id": project["id"], "backend": "ollama",
                                                                 "model": model, "settings": {"tools": True}}))["session"]
            started = await service.dispatch("run.start", {"session_id": session["id"], "request_id": "r-1",
                                                           "prompt": PROMPT})
            run_id = started["run"]["id"]
            await asyncio.wait_for(asyncio.shield(service.tasks[run_id]), 60)
            refused = await service._execute_tool(run_id, project, asyncio.Event(), "run_command",
                                                  {"argv": ["true"], "description": 5})
            blank = await service._execute_tool(run_id, project, asyncio.Event(), "run_command",
                                                {"argv": ["true"], "description": " \n "})
            events = service.store.events(run_id)["events"]
        finally:
            await service.close()
        return [{"type": e["type"], "payload": e["payload"]} for e in events], refused, blank

    events, refused, blank = asyncio.run(scenario())
    assert refused["ok"] is False and refused["error"]["code"] == "INVALID_ARGUMENT"
    assert blank["ok"] is True
    started = [event["payload"]["arguments"] for event in events if event["type"] == "tool.started"]
    # Cleaned to one line, then masked by the service like any other recorded text.
    assert started[0] == {"argv": ["bash", "-lc", "echo pronto"],
                          "description": "Scarica i dati con Authorization: [REDACTED]"}
    assert started[2] == {"argv": ["true"]}
    # The runner only ever receives the command.
    assert received == [{"argv": ["bash", "-lc", "echo pronto"]}, {"argv": ["true"]}]
    view = chat(events)
    command = next(row for row in view.transcript.rows if row["kind"] == "tool")
    assert command["receiptLabel"] == "Scarica i dati con Authorization: ••••"
    assert command["receiptTarget"] == "echo pronto" and command["receiptCode"] is False
    assert "s3cr3t" not in json.dumps(events)


ROUNDS_WITH_SECRET: list[tuple[str, list[tuple[str, Json]]]] = [
    ("", [("run_command", {"argv": ["bash", "-lc", "echo pronto"],
                           "description": "Scarica i dati\ncon Authorization: Bearer s3cr3tT0ken0123456789"})]),
    ("Fatto.", []),
]


def test_claude_code_keeps_its_description_and_shows_it_like_kiras_own(qapp):
    from kira.backends import claude_code
    from kira.ui.models import TranscriptModel
    observed = claude_code.observed_arguments("Bash", {"command": "pytest -q", "description": "Esegue i test"})
    assert observed["description"] == "Esegue i test" and observed["command"] == "pytest -q"
    model = TranscriptModel()
    model.append(kind="tool", title="claude_code.Bash", runId="run", toolId="with", status="confermato",
                 toolArguments=observed)
    model.append(kind="tool", title="claude_code.Bash", runId="run", toolId="without", status="confermato",
                 toolArguments=claude_code.observed_arguments("Bash", {"command": "pytest -q"}))
    # A chat recorded before: the description only inside the provider's input.
    model.append(kind="tool", title="claude_code.Bash", runId="run", toolId="older", status="confermato",
                 toolArguments={"tool": "Bash", "source": "claude_code", "command": "ls",
                                "input": json.dumps({"command": "ls", "description": "Elenca\nla cartella"})})
    rows = model.rows
    assert [(row["receiptLabel"], row["receiptTarget"], row["receiptCode"]) for row in rows] == [
        ("Esegue i test", "pytest -q", False), ("pytest -q", "", True), ("Elenca la cartella", "ls", False)]
    model.acquireWorkLog()
    model._publish_work_log()
    assert [(action["label"], action["target"], action["code"]) for action in model.workActions] == [
        ("Elenca la cartella", "ls", False), ("pytest -q", "", True), ("Esegue i test", "pytest -q", False)]
