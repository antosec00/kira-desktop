"""The service accepts the answer delivery every provider records.

After the model reads a question's answer, the provider adapter records that the
provider accepted the turn carrying it (``input.delivered``, with the name of the
way it was handed over). The shared chat engine (backends/ollama) names it after
the provider; the service accepts only names it knows. Until 0.43 the service
knew only Ollama's, so every other provider of the shared engine failed the run
right after the model answered.

Everything here runs the real service. The end-to-end tests also run the real
provider adapters against simulated HTTP services: no network, no keys.
"""

import asyncio
import contextlib
import json
import logging
import tempfile
from pathlib import Path

import httpx
import pytest

from kira.backends import kira_cloud
from kira.backends.kira_cloud import KiraCloudAccount, KiraCloudBackend
from kira.backends.ollama import OllamaBackend
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.providers import PROVIDERS
from kira.domain.questions import ANSWER_TRANSPORTS, chat_answer_transport
from kira.service.server import Service
from test_service_questions import ANSWER, REQUEST, events, runtime  # noqa: F401  (fixture)

QUESTION = {"blocking": True, "questions": [
    {"id": "language", "header": "Language", "question": "Which language do you prefer?",
     "options": [{"label": "Python"}, {"label": "Rust"}]}]}
CHOICE = {"language": {"answers": ["Rust"]}}
REPLY = "Here is an example in Rust."


# (a) Every provider the service can create ---------------------------------------------------


async def test_the_service_builds_every_listed_provider_and_accepts_its_engine_delivery(monkeypatch):
    """PROVIDERS is what the service can create: the factory builds each and nothing else.

    Each provider whose adapter is the shared chat engine (read from the built object,
    not from a list) has its delivery name accepted by the service.
    """
    from kira.service.questions import DELIVERY_TRANSPORTS

    with tempfile.TemporaryDirectory(prefix="kira-delivery-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        service = Service(Paths.from_env())
        await service.start()
        engine = set()
        try:
            await service.dispatch("settings.update", {f"{name}_enabled": True for name in PROVIDERS})
            for name in PROVIDERS:
                backend = service._backend(name)
                try:
                    if isinstance(backend, OllamaBackend):
                        engine.add(name)
                        assert chat_answer_transport(name) in DELIVERY_TRANSPORTS, name
                finally:
                    await backend.close()
            with pytest.raises(KiraError, match="Unknown backend"):
                service._backend("not_a_provider")
        finally:
            await service.close()
    # The providers of the report that started this: all of them run on the shared engine.
    assert {"ollama", "claude_api", "kira_cloud", "openrouter", "google_cloud", "openai_compatible",
            "kira_local", "deepseek_account"} <= engine


@pytest.mark.parametrize("provider", PROVIDERS)
async def test_the_service_accepts_the_shared_engine_delivery_of_every_provider(runtime, provider):  # noqa: F811
    service, backend, _project, run = runtime
    result = await backend.context.request_input(REQUEST)
    await service.dispatch("input.answer", {"run_id": run["id"], "request_id": result["request_id"],
                                            "answers": ANSWER})
    await backend.context.read_input(result["request_id"], False)
    await backend.context.emit("input.delivered", {"request_id": result["request_id"],
                                                   "transport": chat_answer_transport(provider)})
    state = service.questions._state(run["id"], result["request_id"])
    assert state["delivered"] and state["delivery_transport"] == chat_answer_transport(provider)
    backend.release.set()
    await service.tasks[run["id"]]
    assert service.store.one("runs", run["id"])["state"] == "completed"
    assert "input.delivery_failed" not in [event["type"] for event in events(service, run)]


def test_saved_delivery_names_never_change():
    """These names are in users' databases since 0.18; the shared engine's follow the provider ids."""
    assert chat_answer_transport("ollama") == "ollama-chat"
    assert chat_answer_transport("claude_api") == "claude_api-messages"
    assert chat_answer_transport("kira_cloud") == "kira_cloud-messages"
    assert chat_answer_transport("openai_compatible") == "openai_compatible-messages"
    assert {"json-rpc-response", "turn/steer", "responses-http", "ollama-chat", "claude-code-mcp",
            "deepseek-web-messages"} <= ANSWER_TRANSPORTS


@pytest.mark.parametrize("transport", ["", "kira_cloud-message", "unknown-messages", "smtp", 7])
async def test_the_service_still_refuses_unknown_delivery_names(runtime, transport):  # noqa: F811
    service, backend, _project, run = runtime
    result = await backend.context.request_input(REQUEST)
    await service.dispatch("input.answer", {"run_id": run["id"], "request_id": result["request_id"],
                                            "answers": ANSWER})
    await backend.context.read_input(result["request_id"], False)
    with pytest.raises(KiraError, match="Unsupported answer delivery transport"):
        await backend.context.emit("input.delivered", {"request_id": result["request_id"],
                                                       "transport": transport})
    assert not service.questions._state(run["id"], result["request_id"])["delivered"]
    backend.release.set()
    await service.tasks[run["id"]]


# (b) From the question to the finished run, through a real provider -------------------------


async def answer_when_asked(service, run_id):
    """The user answers the form as soon as it appears, through the service like the app does."""
    for _ in range(500):
        rows = service.store.all("SELECT payload FROM events WHERE run_id=? AND type='input.requested'", (run_id,))
        if rows:
            request_id = rows[0]["payload"]["request_id"]
            assert service.store.one("runs", run_id)["state"] == "awaiting_input"
            await service.dispatch("input.answer", {"run_id": run_id, "request_id": request_id,
                                                    "answers": CHOICE})
            return request_id
        await asyncio.sleep(0.02)
    raise AssertionError("the question never appeared")


async def ask_and_finish(service, session, provider):
    started = (await service.dispatch("run.start", {
        "session_id": session["id"], "request_id": "question-turn",
        "prompt": "Ask me which language I prefer, then write an example"}))["run"]
    request_id = await answer_when_asked(service, started["id"])
    await asyncio.wait_for(asyncio.shield(service.tasks[started["id"]]), 30)
    run = service.store.one("runs", started["id"])
    assert run["state"] == "completed", run
    kinds = {row["type"]: row["payload"] for row in service.store.all(
        "SELECT type,payload FROM events WHERE run_id=? ORDER BY seq", (started["id"],))}
    assert kinds["input.delivered"] == {"request_id": request_id, "transport": chat_answer_transport(provider)}
    assert "input.delivery_failed" not in kinds
    assert REPLY in kinds["message.completed"]["content"]
    state = service.questions._state(started["id"], request_id)
    assert state["status"] == "answered" and state["received"] and state["delivered"]
    assert state["answers"] == CHOICE
    return started["id"]


async def test_claude_api_question_answer_and_reply_complete_the_run(tmp_path):
    pytest.importorskip("anthropic")
    from test_claude_api import BACKEND, OPUS, ClaudeServer, backend

    def answer(body, index):
        last = body["messages"][-1]["content"]
        results = [block for block in last if block.get("type") == "tool_result"]
        if not results:
            return [{"type": "tool_use", "id": "toolu_question", "name": "questions__request_input",
                     "partial": json.dumps(QUESTION)}]
        text = results[0]["content"]
        text = text if isinstance(text, str) else "".join(part.get("text", "") for part in text)
        assert json.loads(text)["answers"] == CHOICE
        return [{"type": "text", "text": REPLY}]

    server = ClaudeServer(answer)
    with tempfile.TemporaryDirectory(prefix="kira-delivery-claude-") as folder:
        paths = Paths(*(Path(folder) / name for name in ("config", "data", "state", "runtime")))
        service = Service(paths, backend_factory=lambda _name, _config: backend(server))
        await service.start()
        try:
            await service.dispatch("settings.update", {"claude_api_enabled": True})
            project = (await service.dispatch("project.create", {
                "name": "Question fixture", "root": str(tmp_path)}))["project"]
            session = (await service.dispatch("session.create", {
                "project_id": project["id"], "backend": BACKEND, "model": OPUS,
                "settings": {"tools": True}}))["session"]
            await ask_and_finish(service, session, BACKEND)
            assert len(server.requests) == 2
        finally:
            await service.close()


@contextlib.asynccontextmanager
async def kira_cloud_chat(tmp_path, monkeypatch):
    """The real service with the real Kira Cloud adapter, on a simulated gateway."""
    from test_kira_cloud import CONFIG, MODELS, TOKEN, chunk, sse

    requests = []

    def gateway(request):
        if request.url.host == "kiradesktop.com":
            return httpx.Response(200, json=CONFIG)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=MODELS)
        assert request.url.path == "/v1/chat/completions", request.url.path
        body = json.loads(request.content)
        requests.append(body)
        tools = [message for message in body["messages"] if message["role"] == "tool"]
        if not tools:
            return sse(chunk({"role": "assistant", "tool_calls": [{
                "index": 0, "id": "call_question", "type": "function",
                "function": {"name": "questions__request_input", "arguments": json.dumps(QUESTION)}}]},
                "tool_calls"))
        assert json.loads(tools[0]["content"])["answers"] == CHOICE
        return sse(chunk({"role": "assistant", "content": REPLY}, "stop"),
                   {"id": "kira-2", "choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 8,
                                                             "total_tokens": 48}})

    monkeypatch.delenv(kira_cloud.PORTAL_ENV, raising=False)
    monkeypatch.delenv(kira_cloud.GATEWAY_ENV, raising=False)
    with tempfile.TemporaryDirectory(prefix="kira-delivery-cloud-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        account = KiraCloudAccount(tmp_path / "account",
                                   client=httpx.AsyncClient(transport=httpx.MockTransport(gateway)))
        await account.connect_with_token(TOKEN)
        service = Service(Paths.from_env(), backend_factory=lambda *_: KiraCloudBackend(
            account, client=httpx.AsyncClient(transport=httpx.MockTransport(gateway)),
            backoff_delays=(0.0, 0.0), first_token_timeout=5.0))
        await service.start()
        try:
            await service.dispatch("settings.update", {"kira_cloud_enabled": True})
            root = tmp_path / "project"
            root.mkdir()
            project = (await service.dispatch("project.create", {"name": "Question fixture",
                                                                 "root": str(root)}))["project"]
            session = (await service.dispatch("session.create", {
                "project_id": project["id"], "backend": "kira_cloud", "model": "kira-auto",
                "settings": {"tools": True}}))["session"]
            yield service, session, requests
        finally:
            await service.close()
            await account.close()


async def test_kira_cloud_question_answer_and_reply_complete_the_run(tmp_path, monkeypatch):
    async with kira_cloud_chat(tmp_path, monkeypatch) as (service, session, requests):
        await ask_and_finish(service, session, "kira_cloud")
        assert len(requests) == 2


async def test_a_refused_delivery_record_does_not_end_a_delivered_turn(tmp_path, monkeypatch, caplog):
    """The provider already accepted the answer: a refused record is logged, not a failed run."""
    async with kira_cloud_chat(tmp_path, monkeypatch) as (service, session, requests):
        async def refuse(run_id, payload):
            raise KiraError("INVALID_ARGUMENT", "Unsupported answer delivery transport")

        monkeypatch.setattr(service.questions, "delivered", refuse)
        started = (await service.dispatch("run.start", {
            "session_id": session["id"], "request_id": "question-turn", "prompt": "Ask me first"}))["run"]
        request_id = await answer_when_asked(service, started["id"])
        with caplog.at_level(logging.WARNING, logger="kira.backends.ollama"):
            await asyncio.wait_for(asyncio.shield(service.tasks[started["id"]]), 30)
        run = service.store.one("runs", started["id"])
        assert run["state"] == "completed", run
        kinds = {row["type"]: row["payload"] for row in service.store.all(
            "SELECT type,payload FROM events WHERE run_id=? ORDER BY seq", (started["id"],))}
        assert REPLY in kinds["message.completed"]["content"] and len(requests) == 2
        # Not recorded as delivered, and not falsely recorded as a failed delivery either.
        assert "input.delivered" not in kinds and "input.delivery_failed" not in kinds
        assert service.questions._state(started["id"], request_id)["answers"] == CHOICE
        assert "was not recorded (INVALID_ARGUMENT" in caplog.text and request_id not in caplog.text


# (c) Databases written by 0.42 and 0.43 ----------------------------------------------------


async def test_questions_saved_by_earlier_versions_read_as_before(monkeypatch, tmp_path):
    """A delivery 0.43 recorded, and one it lost to this fault, survive a restart unchanged."""
    from test_service_questions import QuestionBackend

    with tempfile.TemporaryDirectory(prefix="kira-delivery-old-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        backend = QuestionBackend()
        service = Service(Paths.from_env(), backend_factory=lambda *_: backend)
        await service.start()
        project = (await service.dispatch("project.create", {"name": "Earlier runs", "root": str(tmp_path)}))["project"]
        session = (await service.dispatch("session.create", {
            "project_id": project["id"], "backend": "ollama", "model": "fixture-only"}))["session"]
        run = (await service.dispatch("run.start", {
            "session_id": session["id"], "request_id": "earlier", "prompt": "Earlier"}))["run"]
        await asyncio.wait_for(backend.started.wait(), 30)
        delivered = await backend.context.request_input(REQUEST)
        lost = await backend.context.request_input({**REQUEST, "request_id": "provider-second"})
        for item in (delivered, lost):
            await service.dispatch("input.answer", {"run_id": run["id"], "request_id": item["request_id"],
                                                    "answers": ANSWER})
            await backend.context.read_input(item["request_id"], False)
        # What 0.43 wrote: Ollama's confirmation, and for Claude API the failure its finally recorded.
        await backend.context.emit("input.delivered", {"request_id": delivered["request_id"],
                                                       "transport": "ollama-chat"})
        reason = "claude_api did not confirm receipt of the saved answer; no automatic retry."
        await backend.context.emit("input.delivery_failed", {"request_id": lost["request_id"], "reason": reason})
        backend.release.set()
        await service.tasks[run["id"]]
        before = [(e["type"], e["payload"]) for e in events(service, run)]
        listed_before = await service.dispatch("input.list", {"project_id": project["id"]})
        await service.close()

        service = Service(Paths.from_env(), backend_factory=lambda *_: QuestionBackend())
        await service.start()
        try:
            assert [(e["type"], e["payload"]) for e in events(service, run)] == before
            assert await service.dispatch("input.list", {"project_id": project["id"]}) == listed_before
            kept = service.questions._state(run["id"], delivered["request_id"])
            assert kept["delivered"] and kept["delivery_transport"] == "ollama-chat"
            assert kept["status"] == "answered" and kept["answers"] == ANSWER
            failed = service.questions._state(run["id"], lost["request_id"])
            assert failed["status"] == "closed" and not failed["delivered"] and failed["reason"] == reason
            history = await service.dispatch("run.events", {"run_id": run["id"]})
            assert [e["type"] for e in history["events"] if e["type"].startswith("input.")] == [
                kind for kind, _ in before]
        finally:
            await service.close()
