"""Deterministic App Server fixtures. Live account evidence is reported separately."""

import asyncio
import json
import shlex
import stat
import sys
from pathlib import Path

import pytest

from kira.backends import codex
from kira.domain.contracts import RunContext


def context(tmp_path, permission="project_write"):
    events = []
    approvals = []
    executions = []
    async def emit(kind, payload):
        events.append((kind, payload))
    async def execute(name, args):
        executions.append((name, args))
        raise AssertionError("Codex tools must never execute through Kira")
    async def approve(request):
        approvals.append(request)
        return {"decision": "accept"}
    ctx = RunContext("fixture-run", {"root": str(tmp_path), "permission": permission},
        {"model": "fixture-model", "settings": {"reasoning_effort": "ultra"}},
        "Read and change fixture", "fixture supplied context", emit, execute, approve,
        asyncio.Event())
    return ctx, events, approvals, executions


class FakeServer:
    instances = []
    queued = []
    resolved_model = "fixture-model"
    resolved_effort = "ultra"
    def __init__(self, binary):
        self.notifications = asyncio.Queue()
        self.requests = []
        self.responses = []
        self.closed = False
        self.instances.append(self)
    async def start(self, *, experimental_api=True):  # Same signature as codex.AppServer.
        pass
    async def close(self):
        self.closed = True
    async def request(self, method, params, timeout=30):
        self.requests.append((method, params))
        if method == "thread/goal/get":
            return {"goal": None}
        if method in {"thread/start", "thread/resume"} and "permissions" in params:
            # A Kira permission profile: Codex reports the legacy kind beside its id.
            kind = "readOnly" if "-read-only-" in params["permissions"] else "workspaceWrite"
            return {"thread": {"id": "thread-fixture"}, "model": self.resolved_model,
                    "reasoningEffort": self.resolved_effort,
                    "sandbox": {"type": kind, "networkAccess": False},
                    "activePermissionProfile": {"id": params["permissions"], "extends": None}}
        if method in {"thread/start", "thread/resume"}:
            return {"thread": {"id": "thread-fixture"}, "model": self.resolved_model,
                    "reasoningEffort": self.resolved_effort, "sandbox": {"type": {"read-only": "readOnly", "workspace-write": "workspaceWrite",
                    "danger-full-access": "dangerFullAccess"}[params["sandbox"]]}}
        if method == "turn/start":
            for event in self.queued:
                await self.notifications.put(event)
            return {"turn": {"id": "turn-fixture", "status": "inProgress"}}
        if method == "turn/interrupt":
            await self.notifications.put(terminal("interrupted"))
            await asyncio.sleep(0)  # Notification can precede interrupt RPC acknowledgement.
            return {}
        raise AssertionError(method)
    async def respond(self, request_id, result):
        self.responses.append((request_id, result))
    async def send(self, value):
        self.responses.append(value)


def event(method, **params):
    return {"method": method, "params": {"threadId": "thread-fixture",
            "turnId": "turn-fixture", **params}}


def terminal(status):
    return event("turn/completed", turn={"id": "turn-fixture", "status": status,
                                        "error": {"message": "fixture failure"}})


@pytest.fixture
def fake(monkeypatch):
    # FakeServer subclasses in other modules inherit this class state, so every
    # change goes through monkeypatch and is restored when the test ends.
    for name, value in {"instances": [], "queued": [], "resolved_model": "fixture-model",
                        "resolved_effort": "ultra"}.items():
        monkeypatch.setattr(FakeServer, name, value)
    monkeypatch.setattr(codex, "AppServer", FakeServer)
    return FakeServer


async def test_run_observes_native_tools_once_preserves_policy_and_writes_evidence(tmp_path, fake):
    output = tmp_path / "result.txt"
    output.write_text("fixture artifact")
    command = {"id": "tool-1", "type": "commandExecution", "command": "fixture read",
               "cwd": str(tmp_path), "status": "inProgress"}
    done = {**command, "status": "completed", "exitCode": 0, "aggregatedOutput": "fixture output"}
    patch = {"id": "tool-2", "type": "fileChange", "status": "completed",
             "changes": [{"path": str(output), "kind": {"type": "add"}}]}
    fake.queued = [event("item/started", item=command), event("item/started", item=command),
        event("item/completed", item=done), event("item/completed", item=done),
        event("item/completed", item=patch),
        event("item/agentMessage/delta", itemId="answer", delta="Verified"),
        event("item/completed", item={"id": "answer", "type": "agentMessage", "text": "Verified"}),
        event("thread/tokenUsage/updated", tokenUsage={"last": {"inputTokens": 12,
              "outputTokens": 3}, "total": {"totalTokens": 15}, "modelContextWindow": 32000}),
        terminal("completed")]
    ctx, events, _, executions = context(tmp_path)
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "completed"
    assert executions == []
    assert sum(k == "tool.started" for k, _ in events) == 1
    assert sum(k == "tool.completed" for k, _ in events) == 2
    assert sum(k == "message.delta" for k, _ in events) == 1
    artifact = next(p for k, p in events if k == "artifact.created")
    assert artifact["sha256"] and Path(artifact["path"]).read_text() == "fixture artifact"
    calls = dict(fake.instances[0].requests)
    assert calls["thread/start"]["model"] == "fixture-model"
    assert calls["thread/start"]["config"]["model_reasoning_effort"] == "ultra"
    assert calls["turn/start"]["effort"] == "ultra"
    assert calls["turn/start"]["sandboxPolicy"]["writableRoots"] == [str(tmp_path)]
    assert calls["turn/start"]["sandboxPolicy"]["excludeSlashTmp"]
    assert calls["turn/start"]["approvalPolicy"] == "never"
    assert ctx.supplied_context in calls["turn/start"]["input"][0]["text"]
    assert fake.instances[0].closed


@pytest.mark.parametrize("status,expected", [("failed", "failed"), ("interrupted", "interrupted")])
async def test_terminal_states_are_not_false_success(tmp_path, fake, status, expected):
    fake.queued = [terminal(status)]
    ctx, _, _, _ = context(tmp_path)
    assert (await codex.CodexBackend().run(ctx))["state"] == expected


async def test_disconnect_after_turn_start_is_uncertain(tmp_path, fake):
    fake.queued = [{"method": "kira/disconnected", "params": {"error": "fixture EOF"}}]
    ctx, _, _, _ = context(tmp_path)
    assert (await codex.CodexBackend().run(ctx))["state"] == "interrupted"


@pytest.mark.parametrize("field,value", [("resolved_model", "other"), ("resolved_effort", "low")])
async def test_no_silent_model_or_effort_change(tmp_path, fake, monkeypatch, field, value):
    monkeypatch.setattr(fake, field, value)
    ctx, _, _, _ = context(tmp_path)
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "failed"
    assert not any(m == "turn/start" for m, _ in fake.instances[0].requests)


async def test_resume_uses_backend_ref_and_same_configuration(tmp_path, fake):
    fake.queued = [terminal("completed")]
    ctx, _, _, _ = context(tmp_path)
    ctx.session["backend_ref"] = "thread-fixture"
    assert (await codex.CodexBackend().run(ctx))["state"] == "completed"
    assert fake.instances[0].requests[0] == ("thread/goal/get", {"threadId": "thread-fixture"})
    assert fake.instances[0].requests[1][0] == "thread/resume"
    assert fake.instances[0].requests[1][1]["threadId"] == "thread-fixture"


async def test_cancellation_requires_codex_terminal_confirmation(tmp_path, fake):
    ctx, _, _, _ = context(tmp_path)
    task = asyncio.create_task(codex.CodexBackend().run(ctx))
    async with asyncio.timeout(10):
        while not fake.instances or not any(m == "turn/start"
                                            for m, _ in fake.instances[0].requests):
            assert not task.done(), f"The run ended before turn/start: {task.result()}"
            await asyncio.sleep(0)
    ctx.cancel.set()
    result = await asyncio.wait_for(task, 2)
    assert result["state"] == "cancelled"
    assert result["outcome"]["interruption_confirmed"]
    assert any(m == "turn/interrupt" for m, _ in fake.instances[0].requests)


@pytest.mark.parametrize("permission,decision", [("read_only", "decline"),
                  ("project_write", "decline"), ("trusted_host", "accept")])
async def test_approval_cannot_enlarge_project_permissions(tmp_path, fake, permission, decision):
    request = event("item/commandExecution/requestApproval", command="fixture command")
    request["id"] = 98
    fake.queued = [request, terminal("completed")]
    ctx, _, approvals, _ = context(tmp_path, permission)
    await codex.CodexBackend().run(ctx)
    assert fake.instances[0].responses == [(98, {"decision": decision})]
    assert bool(approvals) == (permission == "trusted_host")


async def test_protocol_drains_large_stderr_and_correlates_out_of_order_responses(tmp_path):
    script = tmp_path / "fake-app-server"
    script.write_text('''#!/usr/bin/env python3
import json, sys
pending = []
for line in sys.stdin:
    req = json.loads(line)
    if req.get("method") == "initialize":
        sys.stderr.write("x" * 1048576)
        sys.stderr.flush()
        print(json.dumps({"id": req["id"], "result": {"fixture": True}}), flush=True)
    elif req.get("method") == "echo":
        pending.append(req)
        if len(pending) == 2:
            for entry in reversed(pending):
                print(json.dumps({"id": entry["id"], "result": entry["params"]}), flush=True)
''')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    rpc = codex.AppServer(str(script))
    try:
        await asyncio.wait_for(rpc.start(), 30)
        a, b = await asyncio.gather(rpc.request("echo", {"n": 1}), rpc.request("echo", {"n": 2}))
        assert (a, b) == ({"n": 1}, {"n": 2})
        assert rpc.stderr_bytes == 1048576
    finally:
        await rpc.close()
    assert rpc.process.returncode is not None


async def test_malformed_stdout_unblocks_pending_request(tmp_path):
    script = tmp_path / "fake-malformed-app-server"
    script.write_text('''#!/usr/bin/env python3
import sys
sys.stdin.readline()
print("{malformed}", flush=True)
''')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    rpc = codex.AppServer(str(script))
    try:
        with pytest.raises(codex.ProtocolError):
            await asyncio.wait_for(rpc.start(), 30)
    finally:
        await rpc.close()


def test_child_environment_drops_unrelated_credentials(monkeypatch):
    monkeypatch.setenv("KIRA_FAKE_CREDENTIAL", "canary_not_real")
    assert "KIRA_FAKE_CREDENTIAL" not in codex.child_environment()


def test_policy_values_match_generated_official_schema(tmp_path):
    schema_root = Path(__file__).resolve().parents[1] / "protocol-schema/codex-app-server-0.162.1"
    definitions = json.loads((schema_root / "v2/TurnStartParams.json").read_text())["definitions"]
    supported = {entry["properties"]["type"]["enum"][0]
                 for entry in definitions["SandboxPolicy"]["oneOf"]}
    for permission in ("read_only", "project_write", "trusted_host"):
        ctx, _, _, _ = context(tmp_path, permission)
        _, policy = codex.permission_overlay(ctx)
        assert policy["type"] in supported


async def test_cancel_during_approval_replies_cancel_and_confirms_interrupt(tmp_path, fake):
    request = event("item/commandExecution/requestApproval", command="fixture approval")
    request["id"] = 88
    fake.queued = [request]
    ctx, _, _, _ = context(tmp_path, "trusted_host")
    waiting = asyncio.Event()
    async def approve(_):
        waiting.set()
        await asyncio.Event().wait()
    ctx.approve = approve
    task = asyncio.create_task(codex.CodexBackend().run(ctx))
    await asyncio.wait_for(waiting.wait(), 2)
    ctx.cancel.set()
    assert (await asyncio.wait_for(task, 2))["state"] == "cancelled"
    assert fake.instances[0].responses == [(88, {"decision": "cancel"})]


class SignInServer:
    """Codex's control process for sign-ins: each start gets its own id; nothing waits here."""

    def __init__(self):
        self.notifications = asyncio.Queue()
        self.requests = []
        self.closed = False

    async def request(self, method, params, timeout=30):
        self.requests.append((method, params))
        if method == "account/login/start":
            login_id = f"login-{sum(m == method for m, _ in self.requests)}"
            if params["type"] == "chatgptDeviceCode":
                return {"type": "chatgptDeviceCode", "loginId": login_id, "userCode": "ABCD-1234",
                        "verificationUrl": "https://auth.example.invalid/device", "fakeToken": "fixture-canary"}
            return {"type": "chatgpt", "loginId": login_id, "authUrl": "https://auth.example.invalid/oauth"}
        if method == "account/login/cancel":
            return {"status": "canceled"}
        raise AssertionError(method)

    def completed(self, login_id, success=True, **extra):
        self.notifications.put_nowait({"method": "account/login/completed", "params": {
            "loginId": login_id, "success": success, **extra}})


async def test_each_sign_in_gets_only_its_own_result_and_never_an_auth_payload():
    rpc = SignInServer()
    backend = codex.CodexBackend()
    backend._control = rpc
    first = await backend.login(device=True)
    assert first == {"type": "chatgptDeviceCode", "loginId": "login-1", "userCode": "ABCD-1234",
                     "verificationUrl": "https://auth.example.invalid/device"}
    assert await backend.poll_login("login-1") == {"poll_status": "pending"}
    rpc.completed("unrelated-login")
    assert await backend.poll_login("login-1") == {"poll_status": "pending"}
    rpc.completed("login-1", fakeToken="fixture-canary")
    assert await backend.poll_login("login-1") == {"poll_status": "approved"}
    assert "fixture-canary" not in repr(backend._login_results)
    # Asked again (a second terminal, a repeated question), the answer stays the same.
    assert await backend.poll_login("login-1") == {"poll_status": "approved"}
    assert not rpc.closed


async def test_a_sign_in_given_up_never_takes_the_next_ones_confirmation():
    """Esc on the page, then a new sign-in: Codex's confirmation reaches the new one only."""
    rpc = SignInServer()
    backend = codex.CodexBackend()
    backend._control = rpc
    await backend.login(device=True)
    assert await backend.cancel_login("login-1") == {"cancelled": True}
    assert ("account/login/cancel", {"loginId": "login-1"}) in rpc.requests
    assert await backend.poll_login("login-1") == {"poll_status": "failed"}
    await backend.login()
    rpc.completed("login-2")
    assert await backend.poll_login("login-1") == {"poll_status": "failed"}
    assert await backend.poll_login("login-2") == {"poll_status": "approved"}
    assert await backend.cancel_login("login-2") == {"cancelled": False}  # already ended: nothing to cancel


async def test_a_new_sign_in_ends_the_one_before():
    rpc = SignInServer()
    backend = codex.CodexBackend()
    backend._control = rpc
    await backend.login()
    await backend.login(device=True)  # nobody gave up the first: the second replaces it
    assert ("account/login/cancel", {"loginId": "login-1"}) in rpc.requests
    rpc.completed("login-1")  # Codex's late word about the first one changes nothing
    assert await backend.poll_login("login-1") == {"poll_status": "failed"}
    assert await backend.poll_login("login-2") == {"poll_status": "pending"}
    rpc.completed(None)  # no id: Codex speaks of the sign-in in progress
    assert await backend.poll_login("login-2") == {"poll_status": "approved"}


async def test_a_sign_in_whose_codex_closed_ends_as_failed():
    rpc = SignInServer()
    backend = codex.CodexBackend()
    backend._control = rpc
    await backend.login()
    rpc.notifications.put_nowait({"method": "kira/disconnected", "params": {"error": "gone"}})
    rpc.closed = True
    assert await backend.poll_login("login-1") == {"poll_status": "failed"}
    assert await backend.poll_login("unknown") == {"poll_status": "failed"}


async def test_absolute_wrapper_finds_sibling_interpreter_with_desktop_path(tmp_path, monkeypatch):
    binary_dir = tmp_path / "configured-bin"
    binary_dir.mkdir()
    interpreter = binary_dir / "fixture-node"
    # The sibling stands in for node; it runs the current interpreter, not a host one.
    interpreter.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    interpreter.chmod(0o700)
    wrapper = binary_dir / "codex"
    wrapper.write_text('''#!/usr/bin/env fixture-node
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if request.get("method") == "initialize":
        print(json.dumps({"id": request["id"], "result": {"fixture": True}}), flush=True)
''')
    wrapper.chmod(0o700)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    environment = codex.child_environment(str(wrapper))
    assert environment["PATH"] == f"{binary_dir}:/usr/bin:/bin"
    assert codex.child_environment("codex")["PATH"] == "/usr/bin:/bin"
    rpc = codex.AppServer(str(wrapper))
    try:
        await asyncio.wait_for(rpc.start(), 30)
        assert rpc.initialize_result == {"fixture": True}
    finally:
        await rpc.close()


async def test_explicit_model_change_resumes_same_thread_with_unchanged_permissions(tmp_path, fake, monkeypatch):
    fake.queued = [terminal('completed')]
    ctx, events, _, _ = context(tmp_path)
    assert (await codex.CodexBackend().run(ctx))['state'] == 'completed'
    reference = next(payload['backend_ref'] for kind, payload in events if kind == 'session.updated')
    ctx.session['backend_ref'] = reference
    ctx.session['model'] = 'fixture-other-model'
    ctx.session['settings']['reasoning_effort'] = 'high'
    monkeypatch.setattr(fake, 'resolved_model', 'fixture-other-model')
    monkeypatch.setattr(fake, 'resolved_effort', 'high')
    assert (await codex.CodexBackend().run(ctx))['state'] == 'completed'
    first, second = (dict(server.requests) for server in fake.instances)
    assert 'thread/start' not in second
    assert second['thread/resume']['threadId'] == reference
    assert second['turn/start']['threadId'] == reference
    for method in ('thread/resume', 'turn/start'):
        assert second[method]['model'] == 'fixture-other-model'
    assert second['thread/resume']['config']['model_reasoning_effort'] == 'high'
    assert second['turn/start']['effort'] == 'high'
    assert first['turn/start']['sandboxPolicy'] == second['turn/start']['sandboxPolicy']
    assert first['turn/start']['approvalPolicy'] == second['turn/start']['approvalPolicy']
    assert 'access_programs' not in second['thread/resume']['config']


async def test_resumed_thread_rejects_provider_model_substitution(tmp_path, fake, monkeypatch):
    ctx, _, _, _ = context(tmp_path)
    ctx.session['backend_ref'] = 'thread-fixture'
    monkeypatch.setattr(fake, 'resolved_model', 'unrequested-model')
    assert (await codex.CodexBackend().run(ctx))['state'] == 'failed'
    assert not any(method == 'turn/start' for method, _ in fake.instances[0].requests)
    assert ctx.session['backend_ref'] == 'thread-fixture'


async def test_run_forwards_current_turn_png_images_and_observes_new_0169_items(tmp_path, fake):
    png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="
    png_url = f"data:image/png;base64,{png_b64}"
    img_gen = {"id": "img-1", "type": "imageGeneration", "status": "inProgress",
               "revisedPrompt": "fixture diagram"}
    img_quota = {"id": "img-2", "type": "imageGeneration", "status": "failed",
                 "revisedPrompt": "quota blocked", "result": "",
                 "failure": {"type": "usageLimitExceeded", "limitId": "image_gen"}}
    sub_agent = {"id": "sub-1", "type": "subAgentActivity", "status": "inProgress",
                 "agentId": "worker-1", "prompt": "inspect"}
    sleep_item = {"id": "sleep-1", "type": "sleep", "status": "inProgress", "durationMs": 250}
    fake.queued = [
        event("item/started", item=img_gen),
        event("item/completed", item={**img_gen, "status": "completed", "result": png_b64}),
        event("item/completed", item=img_quota),
        event("item/started", item=sub_agent),
        event("item/completed", item={**sub_agent, "status": "completed"}),
        event("item/started", item=sleep_item),
        event("item/completed", item={**sleep_item, "status": "completed"}),
        terminal("completed"),
    ]
    ctx, events, _, _ = context(tmp_path)
    ctx.image_inputs = {ctx.run_id: [{"type": "input_image", "image_url": png_url}]}
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "completed"
    calls = dict(fake.instances[0].requests)
    assert calls["turn/start"]["input"] == [
        {"type": "text", "text": calls["turn/start"]["input"][0]["text"]},
        {"type": "image", "url": png_url},
    ]
    started = [(p["name"], p["arguments"]) for k, p in events if k == "tool.started"]
    assert started == [
        ("codex.imageGeneration", {"revisedPrompt": "fixture diagram"}),
        ("codex.subAgentActivity", {"agentId": "worker-1", "prompt": "inspect"}),
        ("codex.sleep", {"durationMs": 250}),
    ]
    completed_tools = [(p["name"], p["result"]["ok"], p["result"]["observed_only"])
                       for k, p in events if k == "tool.completed"]
    assert completed_tools == [
        ("codex.imageGeneration", True, True),
        ("codex.imageGeneration", False, True),
        ("codex.subAgentActivity", True, True),
        ("codex.sleep", True, True),
    ]
    img_results = [p["result"] for k, p in events if k == "tool.completed" and p["name"] == "codex.imageGeneration"]
    assert "result" not in img_results[0]
    assert Path(img_results[0]["path"]).is_file()
    assert "quota exceeded (image_gen)" in img_results[1]["error"]
    artifact = next(p for k, p in events if k == "artifact.created")
    assert artifact["path"] == img_results[0]["path"] and artifact["sha256"]


@pytest.mark.parametrize("bad_parts", [
    [{"type": "input_image", "image_url": "data:image/jpeg;base64,/9j/4AAQ"}],
    [{"type": "input_image", "image_url": "data:image/png;base64,not-valid-base64!!!"}],
    [{"type": "input_image", "image_url": "data:image/png;base64,AAAA"}] * 5,
])
async def test_invalid_codex_image_inputs_fail_before_rpc_start(tmp_path, fake, bad_parts):
    ctx, _, _, _ = context(tmp_path)
    ctx.image_inputs = {ctx.run_id: bad_parts}
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "failed"
    assert not fake.instances[0].requests and fake.instances[0].closed


async def test_single_pass_feature_verification_handles_deep_pages_and_deprecated_multi_agent(
        tmp_path, monkeypatch):
    pages = [
        {"data": [{"name": f"feature_{i}", "enabled": False}], "nextCursor": f"cursor-{i}"}
        for i in range(6)
    ]
    pages.append({
        "data": [
            {"name": "multi_agent_v2", "enabled": False, "stage": "underDevelopment"},
            {"name": "multi_agent_v2_dynamic_tools", "enabled": False, "stage": "underDevelopment"},
            {"name": "default_mode_request_user_input", "enabled": True, "stage": "beta"},
            {"name": "send_message_to_user_async", "enabled": True, "stage": "underDevelopment"},
        ],
        "nextCursor": None,
    })

    class PagedServer(FakeServer):
        page_index = 0

        async def request(self, method, params, timeout=30):
            if method == "experimentalFeature/list":
                self.requests.append((method, params))
                reply = pages[self.page_index]
                self.page_index += 1
                return reply
            return await super().request(method, params, timeout)

    for name, value in {"instances": [], "queued": [terminal("completed")],
                        "resolved_model": "fixture-model", "resolved_effort": "ultra",
                        "page_index": 0}.items():
        monkeypatch.setattr(PagedServer, name, value)
    monkeypatch.setattr(codex, "AppServer", PagedServer)
    ctx, _, _, _ = context(tmp_path)
    ctx.disable_native_agents = True
    async def request_input(_):
        return {"ok": True, "request_id": "q-1", "status": "answered", "answers": {}}
    async def read_input(identity, wait):
        return {"ok": True, "request_id": identity, "status": "answered", "answers": {}}
    ctx.request_input, ctx.read_input = request_input, read_input
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "completed"
    feature_calls = [p for m, p in PagedServer.instances[0].requests if m == "experimentalFeature/list"]
    assert len(feature_calls) == 7
    assert feature_calls[0] == {"threadId": "thread-fixture", "limit": 100}
    assert feature_calls[-1]["cursor"] == "cursor-5"


async def test_discover_exposes_sanitized_workspace_name_without_email(monkeypatch):
    class DiscoverServer:
        closed = False
        initialize_result = {"userAgent": "kira_desktop/0.169.0 (linux; x86_64)"}

        async def request(self, method, params):
            if method == "account/read":
                return {
                    "account": {
                        "type": "chatgpt",
                        "email": "private@example.test",
                        "planType": "business",
                        "workspaceName": "Acme Engineering",
                    },
                    "requiresOpenaiAuth": True,
                }
            if method == "model/list":
                return {
                    "data": [{
                        "model": "gpt-5.4",
                        "displayName": "GPT-5.4",
                        "supportedReasoningEfforts": [{"reasoningEffort": "high"}],
                        "defaultReasoningEffort": "high",
                        "isDefault": True,
                    }],
                    "nextCursor": None,
                }
            raise AssertionError(method)

    backend = codex.CodexBackend()
    rpc = DiscoverServer()
    async def control():
        return rpc
    monkeypatch.setattr(backend, "_get_control", control)
    catalog = await backend.discover()
    assert catalog["available"] is True
    assert catalog["capabilities"]["images"] is True
    assert catalog["capabilities"]["steering"] is True
    assert catalog["account"] == {
        "connected": True,
        "type": "chatgpt",
        "plan_type": "business",
        "requires_openai_auth": True,
        "workspace_name": "Acme Engineering",
    }
    assert "private@example.test" not in json.dumps(catalog)


class UnixServer(FakeServer):
    """Codex 0.162.1 on Linux: it reports its platform and supports permission profiles."""
    initialize_result = {"userAgent": "kira_desktop/0.162.1 (Ubuntu 24.4.0; x86_64)",
                         "platformFamily": "unix", "platformOs": "linux"}
    confirmed_profile = True

    async def request(self, method, params, timeout=30):
        result = await super().request(method, params, timeout)
        if method in {"thread/start", "thread/resume"} and not self.confirmed_profile:
            result.pop("activePermissionProfile", None)
        return result


@pytest.fixture
def unix(fake, monkeypatch):
    monkeypatch.setattr(UnixServer, "confirmed_profile", True)
    monkeypatch.setattr(codex, "AppServer", UnixServer)
    monkeypatch.setattr(codex, "READ_CONFINEMENT", True)
    monkeypatch.setattr(codex, "codex_program_roots", lambda binary: ["/opt/fixture-codex"])
    return UnixServer


@pytest.mark.parametrize(("permission", "workspace", "kind"), [
    ("read_only", {".": "read"}, "readOnly"),
    ("project_write", {".": "write", ".git": "read", ".codex": "read"}, "workspaceWrite")])
async def test_codex_commands_read_only_the_project_through_a_permission_profile(
        tmp_path, unix, permission, workspace, kind):
    unix.queued = [terminal("completed")]
    ctx, events, _, _ = context(tmp_path, permission)
    assert (await codex.CodexBackend().run(ctx))["state"] == "completed"
    calls = dict(unix.instances[0].requests)
    start, turn = calls["thread/start"], calls["turn/start"]
    identifier = start["permissions"]
    assert identifier.startswith(f"kira-desktop-{permission.replace('_', '-')}-")
    assert "sandbox" not in start and "sandboxPolicy" not in turn
    assert turn["permissions"] == identifier
    profile = start["config"]["permissions"][identifier]
    assert start["config"]["default_permissions"] == identifier
    assert profile == {"filesystem": {":root": "deny", ":minimal": "read",
                                      "/opt/fixture-codex": "read", ":workspace_roots": workspace},
                       "network": {"enabled": False}}
    notice = next(p for k, p in events if k == "backend.notice" and p.get("permission_profile"))
    assert notice["permission_profile"] == identifier and notice["read_confinement"] == "project"
    # A new identifier for every run: no profile of the user's configuration extends it.
    unix.queued = [terminal("completed")]
    await codex.CodexBackend().run(context(tmp_path, permission)[0])
    assert dict(unix.instances[1].requests)["thread/start"]["permissions"] != identifier


async def test_codex_turn_never_starts_without_the_confirmed_profile(tmp_path, unix):
    unix.confirmed_profile = False
    ctx, _, _, _ = context(tmp_path, "read_only")
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "failed"
    assert not any(method == "turn/start" for method, _ in unix.instances[0].requests)


@pytest.mark.parametrize("permission", ["trusted_host", "full_access"])
async def test_host_permissions_keep_codex_without_sandbox(tmp_path, unix, permission):
    unix.queued = [terminal("completed")]
    ctx, _, _, _ = context(tmp_path, permission)
    assert (await codex.CodexBackend().run(ctx))["state"] == "completed"
    calls = dict(unix.instances[0].requests)
    assert calls["thread/start"]["sandbox"] == "danger-full-access"
    assert "permissions" not in calls["thread/start"]


async def test_windows_keeps_the_legacy_codex_sandbox(tmp_path, unix, monkeypatch):
    # Native Windows refuses split read restrictions; the interface warns instead.
    monkeypatch.setattr(codex, "READ_CONFINEMENT", False)
    unix.queued = [terminal("completed")]
    ctx, _, _, _ = context(tmp_path, "read_only")
    assert (await codex.CodexBackend().run(ctx))["state"] == "completed"
    calls = dict(unix.instances[0].requests)
    assert calls["thread/start"]["sandbox"] == "read-only"
    assert calls["turn/start"]["sandboxPolicy"] == {"type": "readOnly", "networkAccess": False}


def test_profile_fields_exist_in_the_generated_official_schema():
    root = Path(__file__).resolve().parents[1] / "protocol-schema/codex-app-server-0.162.1"
    turn = json.loads((root / "v2/TurnStartParams.json").read_text())["properties"]
    resume = json.loads((root / "v2/ThreadResumeParams.json").read_text())["properties"]
    assert "permissions" in turn and "permissions" in resume and "config" in resume


def test_codex_program_roots_open_only_the_codex_package(tmp_path, monkeypatch):
    package = tmp_path / "lib" / "node_modules" / "@openai" / "codex"
    (package / "bin").mkdir(parents=True)
    (package / "node_modules").mkdir()
    (package / "package.json").write_text("{}")
    (package / "bin" / "codex.js").write_text("#!/usr/bin/env node\n")
    shims = tmp_path / "bin"
    shims.mkdir()
    (shims / "codex").symlink_to(package / "bin" / "codex.js")
    assert codex.codex_program_roots(str(shims / "codex")) == [str(package.resolve())]
    native = tmp_path / "standalone" / "codex"
    native.parent.mkdir()
    native.write_bytes(b"\x7fELF")
    assert codex.codex_program_roots(str(native)) == [str(native.parent.resolve())]
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert codex.codex_program_roots("codex") == []


@pytest.mark.parametrize(("result", "expected"), [
    ({"userAgent": "kira_desktop/0.162.1 (Ubuntu)", "platformFamily": "unix"}, True),
    ({"userAgent": "kira_desktop/0.170.0", "platformFamily": "unix"}, True),
    ({"userAgent": "kira_desktop/0.161.9 (Ubuntu)", "platformFamily": "unix"}, False),
    ({"userAgent": "kira_desktop/0.167.0 (Windows)", "platformFamily": "windows"}, False),
    ({"platformFamily": "unix"}, False), ({}, False), (None, False)])
def test_profiles_need_codex_0_162_1_on_unix(monkeypatch, result, expected):
    monkeypatch.setattr(codex, "READ_CONFINEMENT", True)
    assert codex.profiles_supported(result) is expected


async def test_empty_folders_left_by_the_codex_sandbox_are_removed(tmp_path, unix, monkeypatch):
    # Codex's sandbox creates empty mount points for protected folders that do not exist.
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")

    class MountingServer(UnixServer):
        async def request(self, method, params, timeout=30):
            if method == "turn/start":
                for name in (".git", ".codex", ".agents", ".aws"):
                    (tmp_path / name).mkdir(exist_ok=True)
                (tmp_path / ".aws" / "kept.txt").write_text("written during the run")
            return await super().request(method, params, timeout)

    monkeypatch.setattr(codex, "AppServer", MountingServer)
    unix.queued = [terminal("completed")]
    ctx, _, _, _ = context(tmp_path, "project_write")
    assert (await codex.CodexBackend().run(ctx))["state"] == "completed"
    assert sorted(entry.name for entry in tmp_path.iterdir()) == [".aws", ".git"]
    assert (tmp_path / ".git" / "HEAD").exists() and (tmp_path / ".aws" / "kept.txt").exists()


@pytest.mark.parametrize("error", [
    {"message": "workspace routing discovery unauthorized (401)"},
    {"message": "Request failed", "codexErrorInfo": "unauthorized"},
    {"message": "stream failed", "codexErrorInfo": {"httpConnectionFailed": {"httpStatusCode": 401}}},
])
async def test_a_sign_in_that_no_longer_works_has_its_own_code(tmp_path, fake, error):
    fake.queued = [event("turn/completed", turn={"id": "turn-fixture", "status": "failed", "error": error})]
    ctx, _, _, _ = context(tmp_path)
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "failed" and result["error"] == error["message"]
    assert result["outcome"] == {"error_code": "CODEX_AUTH_REQUIRED"}


@pytest.mark.parametrize("error", [
    {"message": "You've hit your usage limit", "codexErrorInfo": "usageLimitExceeded"},
    # An MCP server's own sign-in, and a line of a configuration file: not Codex's account.
    {"message": "MCP client for `github` failed to start: 401 Unauthorized"},
    {"message": "failed at line 401 of config.toml"},
    # Codex's code says what failed: its words do not change it.
    {"message": "unauthorized (401) from a tool", "codexErrorInfo": "other"},
])
async def test_other_codex_failures_keep_no_sign_in_code(tmp_path, fake, error):
    fake.queued = [event("turn/completed", turn={"id": "turn-fixture", "status": "failed", "error": error})]
    ctx, _, _, _ = context(tmp_path)
    result = await codex.CodexBackend().run(ctx)
    assert result["state"] == "failed" and "outcome" not in result


async def test_codex_sign_in_with_a_one_time_code_returns_only_what_to_show(tmp_path, fake, monkeypatch):
    class LoginServer(FakeServer):
        async def request(self, method, params, timeout=30):
            self.requests.append((method, params))
            if method == "account/login/cancel":
                return {"status": "canceled"}
            assert method == "account/login/start"
            if params["type"] == "chatgptDeviceCode":
                return {"type": "chatgptDeviceCode", "loginId": "device-login", "userCode": "ABCD-1234",
                        "verificationUrl": "https://auth.example.invalid/codex/device", "fakeToken": "canary"}
            return {"type": "chatgpt", "loginId": "browser-login", "authUrl": "https://auth.example.invalid/oauth"}

    monkeypatch.setattr(codex, "AppServer", LoginServer)
    backend = codex.CodexBackend()
    device = await backend.login(device=True)
    assert device == {"type": "chatgptDeviceCode", "loginId": "device-login", "userCode": "ABCD-1234",
                      "verificationUrl": "https://auth.example.invalid/codex/device"}
    assert backend._login_id == "device-login"
    assert (await backend.login())["authUrl"] == "https://auth.example.invalid/oauth"
    # The second sign-in ends the first, which never finished.
    assert backend._control.requests == [("account/login/start", {"type": "chatgptDeviceCode"}),
                                         ("account/login/cancel", {"loginId": "device-login"}),
                                         ("account/login/start", {"type": "chatgpt"})]
