"""A turn started in Kira Terminal: no Canvas, and the model knows that the person reads it in a terminal."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.domain.surfaces import SURFACE_TERMINAL, SURFACE_WINDOW, TERMINAL_INSTRUCTIONS, surface
from kira.service.server import Service


class RecordingBackend:
    """Records what each turn offers the model, and what Kira tells it about where the person is."""

    def __init__(self) -> None:
        self.turns: list[dict] = []

    async def discover(self):
        return {"available": True, "models": [{"id": "m1", "name": "M1"}]}

    async def start_login(self):
        return {"url": None, "message": "not required"}

    async def run(self, ctx):
        names = {f"{namespace.get('name')}.{tool.get('name')}"
                 for namespace in ctx.client_tools for tool in namespace.get("tools", [])}
        call = ctx.client_tool_call
        environment = await call("call_environment", "kira.environment", {})
        canvas = await call("call_canvas", "kira.help_read", {"ref": "capability:canvas"})
        self.turns.append({"tools": names, "instructions": ctx.assistant_instructions,
                           "environment": environment, "canvas": canvas})
        await ctx.emit("message.completed", {"content": "Fatto"})
        return {"state": "completed", "outcome": {"ok": True}}

    async def close(self):
        pass


async def _finished(service: Service, run_id: str) -> None:
    for _ in range(200):
        if service.store.one("runs", run_id)["state"] in {"completed", "failed", "cancelled", "interrupted"}:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("the turn did not finish")


def _capability(result: dict) -> dict:
    assert result["ok"] is True, result
    return json.loads(result["content"])


@pytest.fixture
async def chat(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    backend = RecordingBackend()
    paths = Paths(*(tmp_path / "home" / key for key in ("config", "data", "state", "runtime")))
    service = Service(paths, backend_factory=lambda *_: backend)
    await service.start()
    try:
        project = (await service.dispatch("project.create", {
            "name": "Prova", "root": str(workspace), "permission": "read_only"}))["project"]
        session = (await service.dispatch("session.create", {
            "project_id": project["id"], "backend": "ollama", "model": "m1", "settings": {"tools": True}}))["session"]
        yield service, backend, session
    finally:
        await service.close()


def test_a_request_is_the_windows_unless_it_names_the_terminal() -> None:
    assert surface({}) == SURFACE_WINDOW
    assert surface({"surface": "window"}) == SURFACE_WINDOW
    assert surface({"surface": "terminal"}) == SURFACE_TERMINAL
    for wrong in ("phone", "Terminal", "", None, 1):
        with pytest.raises(KiraError) as refused:
            surface({"surface": wrong})
        assert refused.value.code == "INVALID_ARGUMENT"


async def test_a_terminal_turn_has_no_canvas_and_the_model_knows_where_it_is(chat) -> None:
    service, backend, session = chat
    run = (await service.dispatch("run.start", {
        "session_id": session["id"], "prompt": "Crea un file di esempio", "request_id": str(uuid4()),
        "mode": "execute", "surface": "terminal"}))["run"]
    await _finished(service, run["id"])
    assert service.store.one("runs", run["id"])["state"] == "completed"
    turn = backend.turns[-1]
    assert "kira.canvas" not in turn["tools"]
    assert "kira.environment" in turn["tools"] and "kira.help_read" in turn["tools"]
    assert TERMINAL_INSTRUCTIONS in turn["instructions"]
    assert "Interactive Canvas" not in turn["instructions"]
    assert turn["environment"]["ok"] is True and turn["environment"]["environment"]["interface"] == "terminal"
    canvas = _capability(turn["canvas"])
    assert canvas["status"] == "blocked" and canvas["allowed"] is False
    assert "Kira Terminal" in canvas["reason"]
    # The same chat continued in the window: the Canvas is back and nothing speaks of the terminal.
    run = (await service.dispatch("run.start", {
        "session_id": session["id"], "prompt": "Disegnalo nel Canvas", "request_id": str(uuid4()),
        "mode": "execute"}))["run"]
    await _finished(service, run["id"])
    turn = backend.turns[-1]
    assert "kira.canvas" in turn["tools"]
    assert TERMINAL_INSTRUCTIONS not in turn["instructions"] and "Kira Terminal" not in turn["instructions"]
    assert "Interactive Canvas" in turn["instructions"]
    assert turn["environment"]["environment"]["interface"] == "window"
    canvas = _capability(turn["canvas"])
    assert canvas["status"] != "blocked" and "Kira Terminal" not in canvas["reason"]
    assert service.run_surfaces == {}  # nothing is kept once the turns are over


async def test_a_request_queued_from_the_terminal_starts_as_a_terminal_turn(chat) -> None:
    service, backend, session = chat
    service.prompt_queue.set_paused(session["project_id"], True)  # it waits until the queue goes on
    item = (await service.dispatch("queue.add", {
        "session_id": session["id"], "prompt": "Crea un file di esempio", "request_id": str(uuid4()),
        "mode": "execute", "surface": "terminal"}))["item"]
    window = (await service.dispatch("queue.add", {
        "session_id": session["id"], "prompt": "Ora dalla finestra", "request_id": str(uuid4()),
        "mode": "execute"}))["item"]
    item_id = item.get("item_id") or item.get("id")
    assert service.prompt_queue.surfaces == {item_id: "terminal"}
    await service.dispatch("queue.resume", {"project_id": session["project_id"]})
    for _ in range(300):
        if len(backend.turns) == 2 and not service.store.project_active(session["project_id"]):
            break
        await asyncio.sleep(0.02)
    assert [("kira.canvas" in turn["tools"], TERMINAL_INSTRUCTIONS in turn["instructions"])
            for turn in backend.turns] == [(False, True), (True, False)]
    assert [turn["environment"]["environment"]["interface"] for turn in backend.turns] == ["terminal", "window"]
    assert window and service.prompt_queue.surfaces == {}


async def test_an_unknown_surface_is_refused_and_starts_nothing(chat) -> None:
    service, backend, session = chat
    for method in ("run.start", "queue.add"):
        with pytest.raises(KiraError) as refused:
            await service.dispatch(method, {"session_id": session["id"], "prompt": "ciao",
                                            "request_id": str(uuid4()), "surface": "phone"})
        assert refused.value.code == "INVALID_ARGUMENT"
    assert service.store.all("SELECT id FROM runs") == []
    assert service.store.all("SELECT id FROM prompt_queue") == []
    assert backend.turns == []


async def test_kira_terminal_sends_its_turns_and_its_queued_requests_as_the_terminals() -> None:
    from types import SimpleNamespace

    from kira.terminal.workspace import Workspace

    sent: list[tuple[str, dict]] = []

    async def request(method, params=None, **options):
        sent.append((method, dict(params or {})))
        if method == "run.start":
            return {"run": {"id": "run-1", "state": "running", "session_id": "chat-1"}}
        if method == "run.subscribe":
            return {"events": [], "has_more": False}
        if method == "queue.add":
            return {"item": {"item_id": "item-1"}}
        return {}

    turns: list[object] = []
    workspace = SimpleNamespace(
        project={"id": "p1"}, session={"id": "chat-1"}, backend="ollama", model="m1", enabled={"ollama"},
        active_turn=None, sending=False, changed=lambda: None, say=lambda *_: None, request=request,
        expand_mentions=lambda text: text, queue_items=set(),
        _turn=lambda run, own_prompt: turns.append(run) or SimpleNamespace(id=run["id"], receive=lambda _e: None))
    assert await Workspace.send(workspace, "ciao")  # type: ignore[arg-type]
    assert await Workspace._enqueue(workspace, "e poi", "execute", [])  # type: ignore[arg-type]
    started = [params for method, params in sent if method in {"run.start", "queue.add"}]
    assert [params.get("surface") for params in started] == ["terminal", "terminal"]


async def test_kira_terminal_alone_never_offers_the_windows_features(chat, monkeypatch) -> None:
    """Without the window every turn is a terminal turn: no Canvas, browser, Computer or Studio.

    The same chat in Kira Desktop gets the browser and Computer (test above for the Canvas).
    """
    from kira.domain import edition as editions
    from kira.domain.surfaces import TERMINAL_EDITION_INSTRUCTIONS

    service, backend, session = chat
    monkeypatch.setattr(editions, "edition", lambda: editions.TERMINAL)
    capability_ids = ("canvas", "browser", "computer", "studio", "image_editor")
    run = (await service.dispatch("run.start", {
        "session_id": session["id"], "prompt": "Apri il sito nel browser", "request_id": str(uuid4()),
        "mode": "execute"}))["run"]
    await _finished(service, run["id"])
    turn = backend.turns[-1]
    assert not {name for name in turn["tools"] if name.split(".")[0] in {"browser", "computer", "studio"}}
    assert "kira.canvas" not in turn["tools"]
    assert TERMINAL_EDITION_INSTRUCTIONS in turn["instructions"] and TERMINAL_INSTRUCTIONS in turn["instructions"]
    assert turn["environment"]["environment"]["interface"] == "terminal"
    for identity in capability_ids:
        page = service.knowledge.read(session["project_id"], session["id"], f"capability:{identity}")
        capability = json.loads(page["content"])
        assert capability["status"] == "blocked" and capability["allowed"] is False, capability
        assert capability["reason"].startswith("Only in Kira Desktop"), capability


async def test_the_windows_features_answer_desktop_only_in_kira_terminal_alone(chat, monkeypatch) -> None:
    from kira.domain import edition as editions
    from kira.service import image_edit

    service, _, session = chat
    monkeypatch.setattr(editions, "edition", lambda: editions.TERMINAL)
    with pytest.raises(KiraError) as refused:
        image_edit.painting()
    assert refused.value.code == "DESKTOP_ONLY"
    with pytest.raises(KiraError) as refused:
        await service.web.browser_dispatch("browser.open", {"project_id": session["project_id"],
                                                            "session_id": session["id"]}, object())
    assert refused.value.code == "DESKTOP_ONLY"
    with pytest.raises(KiraError) as refused:
        await service.studio._render(session["project_id"], export=False)
    assert refused.value.code == "DESKTOP_ONLY"
    hello = await service.dispatch("hello", {})
    assert not any(hello["capabilities"][name] for name in (
        "ambient_spotlight", "embedded_browser", "image_editor", "interactive_canvas"))
    assert "studio_m1" not in hello["capabilities"]


@pytest.mark.parametrize("window", [True, False])
async def test_studio_is_offered_only_where_the_window_is(chat, monkeypatch, window) -> None:
    """Studio draws with Qt: in Kira Terminal alone it is never attached (even once it is offered)."""
    from kira.domain import edition as editions

    service, _backend, session = chat
    attached: list[str] = []

    def record(session, project, run_id, cancel, mode, options):
        attached.append(run_id)
        return options

    monkeypatch.setattr(editions, "window_available", lambda: window)
    monkeypatch.setattr(service.studio, "attach", record)
    run = (await service.dispatch("run.start", {
        "session_id": session["id"], "prompt": "Crea un file di esempio", "request_id": str(uuid4()),
        "mode": "execute"}))["run"]
    await _finished(service, run["id"])
    assert attached == ([run["id"]] if window else [])
