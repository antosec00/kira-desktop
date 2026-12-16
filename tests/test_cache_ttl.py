"""How long Claude is asked to keep Kira's cache entries: 5 minutes, or an hour after a pause.

Every test runs on stand-in providers and a fake clock: no real request, no real wait.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from typing import Any

import httpx
import pytest

from kira.backends.google_cloud import GoogleCloudAccount, GoogleCloudBackend
from kira.domain import request_layout
from kira.domain.contracts import RunContext
from kira.domain.paths import Paths
from kira.domain.request_layout import (
    CACHE_TTL_LONG,
    CACHE_TTL_SHORT,
    PROJECT_CONTEXT_HEADER,
    SHORT_CACHE_SECONDS,
    TURN_CONTEXT_HEADER,
    choose_cache_ttl,
    mark_block_breakpoints,
    mark_cache_breakpoints,
    message_cache_ttl,
)
from kira.service.server import Service
from kira.service.storage import Store
from scripts import request_bench as bench

# The fake Kira Cloud answers by host name: the built-in addresses, not the test ones.
pytestmark = pytest.mark.usefixtures("builtin_kira_cloud_addresses")

SHORT = {"type": "ephemeral"}
LONG = {"type": "ephemeral", "ttl": "1h"}
MARKER = {CACHE_TTL_SHORT: SHORT, CACHE_TTL_LONG: LONG}
START = 1_800_000_000.0


class FakeTime:
    """Stands in for the ``time`` module of request_layout: Kira's only clock for this."""

    def __init__(self, now: float = START) -> None:
        self.now = now

    def time(self) -> float:
        return self.now


@pytest.fixture
def fake_time(monkeypatch: pytest.MonkeyPatch) -> FakeTime:
    fake = FakeTime()
    monkeypatch.setattr(request_layout, "time", fake)
    return fake


# The rule -------------------------------------------------------------------------------

def test_the_duration_follows_the_pause_since_the_chats_last_request() -> None:
    assert SHORT_CACHE_SECONDS == 300
    assert choose_cache_ttl(None, START) == CACHE_TTL_SHORT                      # no earlier request
    assert choose_cache_ttl(START - 15, START) == CACHE_TTL_SHORT
    assert choose_cache_ttl(START - 299, START) == CACHE_TTL_SHORT
    assert choose_cache_ttl(START - 300, START) == CACHE_TTL_LONG                # the 5-minute entry is gone
    assert choose_cache_ttl(START - 360, START) == CACHE_TTL_LONG
    assert choose_cache_ttl(START - 7_200, START) == CACHE_TTL_LONG
    assert choose_cache_ttl(START + 60, START) == CACHE_TTL_SHORT                # clock moved back


def _ctx(previous: float | None) -> RunContext:
    async def emit(_kind: str, _payload: dict[str, Any]) -> None:
        return None

    async def call(*_args: Any) -> dict[str, Any]:
        return {}
    return RunContext(run_id="r", project={"id": "p", "root": "/tmp"}, session={"id": "s", "model": "m"},
                      prompt="ciao", supplied_context="", emit=emit, execute_tool=call, approve=call,
                      cancel=asyncio.Event(), previous_request_at=previous)


def test_the_choice_is_made_once_per_message(fake_time: FakeTime) -> None:
    ctx = _ctx(START - 290)
    assert message_cache_ttl(ctx) == CACHE_TTL_SHORT
    fake_time.now += 60                       # a later tool round of the same message
    assert message_cache_ttl(ctx) == CACHE_TTL_SHORT and ctx.cache_ttl == CACHE_TTL_SHORT
    ctx = _ctx(START + 60 - 400)
    assert message_cache_ttl(ctx) == CACHE_TTL_LONG
    fake_time.now += 3_600
    assert message_cache_ttl(ctx) == CACHE_TTL_LONG
    assert message_cache_ttl(None) == CACHE_TTL_SHORT


def test_markers_keep_todays_bytes_at_five_minutes_and_never_sit_on_the_last_block() -> None:
    messages = [{"role": "user", "content": PROJECT_CONTEXT_HEADER + "Project instructions:\nx"},
                {"role": "user", "content": "leggi il README"},
                {"role": "assistant", "content": "Il README descrive l'orto."},
                {"role": "user", "content": TURN_CONTEXT_HEADER + "Kira service metadata."},
                {"role": "user", "content": "ciao ci sei?"}]
    short = mark_cache_breakpoints(messages, stable_context=True)
    assert short == mark_cache_breakpoints(messages, stable_context=True, ttl=CACHE_TTL_SHORT)
    marks = [p["cache_control"] for m in short if isinstance(m["content"], list) for p in m["content"]]
    assert marks == [SHORT, SHORT]
    long = mark_cache_breakpoints(messages, stable_context=True, ttl=CACHE_TTL_LONG)
    marks = [p["cache_control"] for m in long if isinstance(m["content"], list) for p in m["content"]]
    assert marks == [LONG, LONG] and long[-1] == messages[-1]
    # A marker of another duration than the request-level one is refused on the last block.
    alone = messages[:1]
    assert mark_cache_breakpoints(alone, stable_context=True, ttl=CACHE_TTL_LONG) == alone
    assert mark_cache_breakpoints(alone, stable_context=True, ttl=CACHE_TTL_LONG,
                                  automatic_ttl=None)[0]["content"][0]["cache_control"] == LONG
    assert mark_cache_breakpoints(alone, stable_context=True)[0]["content"][0]["cache_control"] == SHORT
    blocks = [{"role": "user", "content": [{"type": "text", "text": PROJECT_CONTEXT_HEADER + "x"},
                                           {"type": "text", "text": "leggi il README"}]},
              {"role": "assistant", "content": [{"type": "text", "text": "Il README descrive l'orto."}]},
              {"role": "user", "content": [{"type": "text", "text": TURN_CONTEXT_HEADER + "meta"},
                                           {"type": "text", "text": "ciao"}]}]
    for ttl, marker in MARKER.items():
        marked = mark_block_breakpoints(blocks, ttl=ttl)
        assert [b["cache_control"] for m in marked for b in m["content"] if "cache_control" in b] == [marker] * 2


def test_the_chats_last_request_is_read_from_its_own_usage_events(tmp_path: Path) -> None:
    store = Store(tmp_path / "kira.sqlite3")
    try:
        store.db.execute("PRAGMA foreign_keys=OFF")    # runs alone are enough here
        assert store.last_model_request_at("chat", "r3") is None
        rows = [("r1", "chat", "2026-12-07T10:00:00+00:00"), ("r2", "chat", "2026-12-07T10:01:00+00:00"),
                ("r9", "other", "2026-12-07T10:02:00+00:00"), ("r3", "chat", "2026-12-07T10:03:00+00:00")]
        for run_id, session, created in rows:
            store.db.execute("INSERT INTO runs (id,session_id,request_id,prompt,state,last_seq,created_at,updated_at) "
                             "VALUES (?,?,?,?,?,?,?,?)", (run_id, session, run_id, "ciao", "completed", 0, created, created))
        store.event("r1", "usage", {"source": "kira_cloud", "measurement": "provider", "request_started_at": START})
        assert store.last_model_request_at("chat", "r3") == START
        # Without the start, the time the event was saved, at the end of the request.
        store.event("r2", "usage", {"source": "kira_cloud", "measurement": "provider"})
        saved = store.all("SELECT timestamp FROM events WHERE run_id='r2'")[0]["timestamp"]
        from datetime import datetime
        assert store.last_model_request_at("chat", "r3") == datetime.fromisoformat(saved).timestamp()
        store.event("r2", "usage", {"source": "kira_cloud", "request_started_at": START + 70})
        store.event("r9", "usage", {"source": "kira_cloud", "request_started_at": START + 500})
        store.event("r3", "usage", {"source": "kira_cloud", "request_started_at": START + 900})
        # Another chat and the run being prepared do not count.
        assert store.last_model_request_at("chat", "r3") == START + 70
    finally:
        store.close()


# Kira Cloud and OpenRouter, through the service ---------------------------------------

class TimedRecorder(bench.Recorder):
    """The bench recorder; every request takes ``step`` seconds of the fake clock."""

    def __init__(self, clock: FakeTime, step: float) -> None:
        super().__init__()
        self.clock, self.step = clock, step

    def capture(self, backend: str, body: dict[str, Any]) -> tuple[int, tuple[str, Any] | None]:
        result = super().capture(backend, body)
        self.requests[-1]["at"] = self.clock.now
        self.clock.now += self.step
        return result


async def _drive(backend: str, clock: FakeTime, steps: list[tuple[str, float, str, list[Any]]],
                 step: float = 20.0) -> list[dict[str, Any]]:
    """Run the messages of ``steps`` (chat, pause before it, prompt, tool plan) on the bench."""
    rec = TimedRecorder(clock, step)
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="kira-cache-ttl-") as directory:
        base = Path(directory)
        root = base / "project"
        for name, text in bench.PROJECT_FILES.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        factory, closers = await bench.make_factory(backend, rec, base / "accounts")
        service = Service(Paths(*(base / name for name in ("config", "data", "state", "runtime"))),
                          backend_factory=factory)
        await service.start()
        try:
            project = (await service.dispatch("project.create", {"name": "Orto Demo", "root": str(root)}))["project"]
            chats: dict[str, Any] = {}
            for index, (label, pause, prompt, plan) in enumerate(steps):
                if label not in chats:
                    chats[label] = (await service.dispatch("session.create", {
                        "project_id": project["id"], "backend": backend, "model": bench.MODELS[backend],
                        "settings": {"tools": True}}))["session"]
                clock.now += pause
                turn = await bench.run_turn(service, rec, chats[label], label, index, prompt, plan)
                sent = [item for item in rec.requests if item["turn"] == (label, index)]
                results.append({"label": label, "usage": turn["usage"], "requests": sent})
        finally:
            await service.close()
            for item in closers:
                await item.close()
    return results


TWO_TOOLS = [("search_files", {"path": ".", "query": "TODO"}), ("read_file", {"path": "src/orto.py"})]
STEPS: list[tuple[str, float, str, list[Any]]] = [
    ("chat", 0, "ciao ci sei?", []),                                        # no earlier message
    ("chat", 60, "Rileggi il README", [("read_file", {"path": "README.md"})]),  # 1 minute later
    ("other", 400, "ciao anche qui", []),                                   # another chat, later
    ("chat", 10, "Controlla i TODO", TWO_TOOLS),                            # 7 minutes after this chat's last
    ("chat", 270, "Controlla di nuovo i TODO", TWO_TOOLS),                  # 4 min 50 s: rounds cross 5 min
    ("chat", 7_200, "ciao di nuovo", []),                                   # 2 hours later
]
EXPECTED = [CACHE_TTL_SHORT, CACHE_TTL_SHORT, CACHE_TTL_SHORT, CACHE_TTL_LONG, CACHE_TTL_SHORT, CACHE_TTL_LONG]


def _chat_markers(body: dict[str, Any]) -> list[dict[str, Any]]:
    """Explicit markers in the provider's order: tools, system, then the messages."""
    found = [tool["cache_control"] for tool in body.get("tools") or () if "cache_control" in tool]
    ordered = sorted(body["messages"], key=lambda m: m["role"] != "system")
    for message in ordered:
        if isinstance(message.get("content"), list):
            found.extend(p["cache_control"] for p in message["content"] if isinstance(p, dict) and "cache_control" in p)
    return found


@pytest.mark.parametrize("backend", ["kira_cloud", "openrouter"])
def test_claude_asks_for_an_hour_only_after_a_pause(backend: str, fake_time: FakeTime) -> None:
    results = asyncio.run(_drive(backend, fake_time, STEPS))
    for index, (result, ttl) in enumerate(zip(results, EXPECTED, strict=True)):
        assert result["requests"] and len(result["requests"]) == len(STEPS[index][3]) + 1
        for item in result["requests"]:
            body = item["body"]
            marks = _chat_markers(body)
            # Every explicit marker of the request asks for the message's duration (tool
            # rounds keep the first round's), then the request-level one at 5 minutes.
            assert marks and all(mark == MARKER[ttl] for mark in marks), (backend, index, marks)
            assert body["cache_control"] == SHORT
            assert len(marks) + 1 <= 4
            # Never an explicit marker on the last block: the request-level one goes there.
            last = body["messages"][-1]["content"]
            assert not (isinstance(last, list) and "cache_control" in last[-1]), (backend, index)
        for usage, item in zip(result["usage"], result["requests"], strict=True):
            assert usage["cache_ttl"] == ttl
            assert usage["request_started_at"] == item["at"]
    # At 5 minutes the request is exactly what it was before the choice existed.
    assert '"ttl"' not in json.dumps([r["requests"] for r, ttl in zip(results, EXPECTED) if ttl == CACHE_TTL_SHORT])


def _non_claude_kira_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    original = bench.kira_cloud_handler

    def handler(rec: bench.Recorder) -> Any:
        inner = original(rec)

        def answer(request: httpx.Request) -> httpx.Response:
            response = inner(request)
            if request.url.path == "/v1/models":
                data = json.loads(response.content)
                for row in data["data"]:
                    row["family"] = "Demo Maker"
                return httpx.Response(200, json=data)
            return response
        return answer
    monkeypatch.setattr(bench, "kira_cloud_handler", handler)


@pytest.mark.parametrize("backend", ["kira_cloud", "openrouter", "google_cloud"])
def test_other_models_are_left_as_they_were(backend: str, fake_time: FakeTime,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    if backend == "kira_cloud":
        _non_claude_kira_cloud(monkeypatch)
    elif backend == "openrouter":
        monkeypatch.setitem(bench.MODELS, "openrouter", "google/gemini-demo")
    results = asyncio.run(_drive(backend, fake_time, STEPS[:4]))
    bodies = [item["body"] for result in results for item in result["requests"]]
    assert len(bodies) == 7
    assert '"ttl"' not in json.dumps(bodies)
    assert all(not _chat_markers(body) for body in bodies if "messages" in body)
    if backend != "google_cloud":
        # The request-level marker these providers already received, unchanged.
        assert all(body["cache_control"] == SHORT for body in bodies)
    assert all("cache_ttl" not in usage for result in results for usage in result["usage"])


# Vertex AI Claude --------------------------------------------------------------------

def _anthropic_sse(blocks: list[dict[str, Any]], stop: str) -> httpx.Response:
    records: list[dict[str, Any]] = [{"type": "message_start", "message": {"usage": {"input_tokens": 9}}}]
    for index, block in enumerate(blocks):
        if block["type"] == "tool_use":
            records += [{"type": "content_block_start", "index": index, "content_block": {**block, "input": {}}},
                        {"type": "content_block_delta", "index": index,
                         "delta": {"type": "input_json_delta", "partial_json": "{}"}}]
        else:
            records += [{"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}},
                        {"type": "content_block_delta", "index": index,
                         "delta": {"type": "text_delta", "text": block["text"]}}]
        records.append({"type": "content_block_stop", "index": index})
    records += [{"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 1}},
                {"type": "message_stop"}]
    text = "".join(f"data: {json.dumps(record)}\n\n" for record in records)
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


def _vertex_markers(body: dict[str, Any]) -> list[dict[str, Any]]:
    """Markers in Claude's order: tools, system, messages."""
    found = [tool["cache_control"] for tool in body.get("tools") or () if "cache_control" in tool]
    found += [block["cache_control"] for block in body.get("system") or () if "cache_control" in block]
    return found + [block["cache_control"] for m in body["messages"] for block in m["content"]
                    if isinstance(block, dict) and "cache_control" in block]


async def test_vertex_claude_asks_for_an_hour_only_after_a_pause(tmp_path: Path, fake_time: FakeTime,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("GOOGLE_CLOUD_PROJECT", "GCLOUD_PROJECT", "CLOUDSDK_CORE_PROJECT", "VERTEX_PROJECT",
                "GOOGLE_APPLICATION_CREDENTIALS"):
        monkeypatch.delenv(key, raising=False)
    gcloud = tmp_path / "gcloud"
    gcloud.mkdir()
    (gcloud / "application_default_credentials.json").write_text(json.dumps(
        {"type": "authorized_user", "client_id": "demo", "client_secret": "demo", "refresh_token": "demo"}))
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(gcloud))
    sent: list[tuple[float, dict[str, Any]]] = []
    wants_tool = {"value": False}

    def api(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append((fake_time.now, body))
        fake_time.now += 30                    # the time the model takes to answer
        last = body["messages"][-1]["content"]
        answered = any(isinstance(block, dict) and block.get("type") == "tool_result" for block in last)
        if wants_tool["value"] and not answered:
            return _anthropic_sse([{"type": "tool_use", "id": "toolu_demo", "name": body["tools"][0]["name"]}],
                                  "tool_use")
        return _anthropic_sse([{"type": "text", "text": "ok"}], "end_turn")

    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    paths.ensure()
    account = GoogleCloudAccount(paths.config / "google-cloud", client=httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"access_token": "demo", "expires_in": 3600}))))
    account.configure(auth_mode="adc", project_id="demo-project", location="us-east5")
    backend = GoogleCloudBackend(account, client=httpx.AsyncClient(transport=httpx.MockTransport(api)))
    usage: list[dict[str, Any]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        if kind == "usage":
            usage.append(payload)

    async def execute_tool(_name: str, _args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    async def approve(_request: dict[str, Any]) -> dict[str, Any]:
        return {"decision": "accept"}

    static = "Project instructions:\nRispondi in italiano."
    turn = "\nKira service metadata. {\"run_id\": \"run-2\"}"
    history = [{"role": "user", "content": "leggi il README", "run_id": "run-1", "run_state": "completed"},
               {"role": "assistant", "content": "Il README descrive l'orto."}]
    # (seconds since the chat's last request, or None for none; whether the model uses a tool)
    cases = [(None, False, CACHE_TTL_SHORT), (60.0, True, CACHE_TTL_SHORT), (400.0, True, CACHE_TTL_LONG),
             (290.0, True, CACHE_TTL_SHORT), (7_200.0, False, CACHE_TTL_LONG)]
    try:
        for number, (pause, tool, ttl) in enumerate(cases):
            wants_tool["value"] = tool
            before = len(sent)
            outcome = await backend.run(RunContext(
                run_id=f"run-{number + 2}", project={"id": "p", "root": str(tmp_path), "permission": "read_only"},
                session={"id": "s", "backend": "google_cloud", "model": "claude-opus-5-5",
                         "settings": {"tools": True, "reasoning_effort": "medium"}},
                prompt="ciao ci sei?", supplied_context=static + turn, supplied_turn_context=turn,
                history=history if pause is not None else [], emit=emit, execute_tool=execute_tool,
                approve=approve, cancel=asyncio.Event(), assistant_instructions="Kira instructions.",
                previous_request_at=None if pause is None else fake_time.now - pause))
            assert outcome["state"] == "completed", outcome
            requests = sent[before:]
            assert len(requests) == (2 if tool else 1)
            for _at, body in requests:
                marks = _vertex_markers(body)
                # System, last tool, stable context and end of the history: one duration, four at most.
                assert marks and all(mark == MARKER[ttl] for mark in marks), (number, marks)
                assert len(marks) <= 4 and "cache_control" not in body
            for item, (at, _body) in zip(usage[-len(requests):], requests, strict=True):
                assert item["cache_ttl"] == ttl and item["request_started_at"] == at
    finally:
        await backend.close()
        await account.close()


# What the user sees -------------------------------------------------------------------

def test_line_and_card_say_how_long_the_provider_was_asked_to_keep_the_cache() -> None:
    from kira.ui import i18n
    from kira.ui.metrics import present_metrics, request_estimate_line

    estimate = {"method": "kira_estimate_v1", "bytes_per_token": 3, "bytes": {"tools": 300, "prompt": 12},
                "tokens": {"tools": 100, "prompt": 4}, "estimated_tokens": 104, "provider_input_tokens": 120}
    base = {"source": "kira_cloud", "input_tokens": 120, "cached_input_tokens": 90, "output_tokens": 5,
            "request_estimate": estimate}
    for ttl, shown in (("5m", "5 minuti"), ("1h", "1 ora")):
        usage = {**base, "cache_ttl": ttl}
        line = str(request_estimate_line(usage))
        assert line.endswith(f"in cache dal fornitore: 90 · ricordo chiesto al fornitore: {shown}")
        card = next(c for c in present_metrics(usage, {})["cards"]
                    if c["title"] == "Composizione stimata dell’ultima richiesta")
        assert {"label": "Ricordo chiesto al fornitore", "value": shown} in card["rows"]
        assert "oppure 1 ora quando l’ultima richiesta della chat al modello" in card["note"]
    # Without a choice (other models and providers) nothing is added.
    line = str(request_estimate_line(base))
    assert line.endswith("in cache dal fornitore: 90")
    card = next(c for c in present_metrics(base, {})["cards"]
                if c["title"] == "Composizione stimata dell’ultima richiesta")
    assert all(row["label"] != "Ricordo chiesto al fornitore" for row in card["rows"])
    catalog = json.loads((Path(i18n.__file__).parent / "translations/en/cost_telemetry.json").read_text())
    assert catalog["ricordo chiesto al fornitore: {duration}"] == "cache time asked of the provider: {duration}"
    assert catalog["5 minuti"] == "5 minutes" and catalog["1 ora"] == "1 hour"
