"""Private, offline OpenAI API routes in Kira Terminal."""
from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kira.backends.openai_api import ASTRA, catalog
from kira.cli import DOCTOR_BACKENDS
from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.terminal import commands, panels, render
from kira.terminal.texts import backend_label, provider_need
from kira.terminal.workspace import STEERING_BACKENDS, Workspace
from kira.ui import text


@pytest.fixture
def ui(tmp_path, monkeypatch):
    monkeypatch.delitem(sys.modules, "kira.ui.i18n", raising=False)
    text.use_language("it")
    paths = Paths(*(tmp_path / key for key in ("config", "data", "state", "run")))
    connection = SimpleNamespace(paths=paths, settings={}, enabled=lambda: {"openai_api", "openai_chatgpt"})
    workspace = Workspace(connection, render.Renderer(width=120, color=False), commit=lambda _: None, changed=lambda: None)
    workspace.project = {"id": "test"}
    workspace.backend = "openai_api"
    workspace.model = ASTRA
    messages = []
    monkeypatch.setattr(workspace, "say", lambda *args: messages.append(args))
    return SimpleNamespace(workspace=workspace, messages=messages, commit=lambda _: None)


def actions(monkeypatch, *choices):
    wanted = iter(choices)
    async def choose(title, items, **kwargs):
        key = next(wanted)
        if key is None:
            return None
        return "choose", next(row for row in items if row.key == key)
    monkeypatch.setattr(panels, "choose", choose)


def request(monkeypatch, ui, *answers):
    calls = AsyncMock(side_effect=answers)
    monkeypatch.setattr(ui.workspace, "request", calls)
    return calls


def status(source):
    return {"account": {"source": source, "configured": source != "none"}}


def test_api_is_an_independent_provider(ui):
    assert "openai_api" in DOCTOR_BACKENDS and "openai_api" in STEERING_BACKENDS
    assert backend_label("openai_api") == "OpenAI API"
    assert provider_need("openai_api") == "Chiave API OpenAI"
    assert ui.workspace.tools_for_new_chat()
    assert ui.workspace.enabled == ["openai_chatgpt", "openai_api"]


async def test_secret_prompt_saves_only_via_the_api_account(monkeypatch, ui):
    actions(monkeypatch, "configure")
    ask = AsyncMock(return_value=" private-test-value ")
    monkeypatch.setattr(panels, "ask", ask)
    ui.workspace.models["openai_api"] = [{"id": "previous"}]
    calls = request(monkeypatch, ui, status("none"), status("saved"))
    await commands.account(ui, "openai_api")
    assert ask.await_args.kwargs["secret"]
    assert calls.await_args.args == ("backend.account", {"backend": "openai_api", "action": "configure",
                                                        "api_key": "private-test-value"})
    assert "openai_api" not in ui.workspace.models
    assert "private-test-value" not in repr((ui.messages, ui.workspace.accounts))
    assert "/modello" in ui.messages[0][0]


@pytest.mark.parametrize("entered", [None, "", "   "])
async def test_cancel_does_not_change_the_key(monkeypatch, ui, entered):
    actions(monkeypatch, "configure")
    monkeypatch.setattr(panels, "ask", AsyncMock(return_value=entered))
    calls = request(monkeypatch, ui, status("saved"))
    await commands.account(ui, "openai_api")
    assert calls.await_count == 1 and calls.await_args.args[1]["action"] == "status"
    assert not ui.messages


async def test_check_is_a_catalog_read_and_logout_can_fall_back_to_environment(monkeypatch, ui):
    actions(monkeypatch, "check", "logout")
    checked = status("saved")
    checked["account"].update(checked=True, model_count=6)
    calls = request(monkeypatch, ui, status("saved"), checked, status("saved"), status("environment"))
    await commands.account(ui, "openai_api")
    await commands.account(ui, "openai_api")
    assert [c.args[1]["action"] for c in calls.await_args_list] == ["status", "check", "status", "logout"]
    assert "6" in ui.messages[0][0] and "OPENAI_API_KEY" in ui.messages[1][0]


async def test_disabled_provider_never_reads_or_contacts_openai(monkeypatch, ui):
    ui.workspace.connection.enabled = lambda: set()
    calls = request(monkeypatch, ui)
    await commands.account(ui, "openai_api")
    assert not calls.await_count and ui.messages[0][1] == "warning"


@pytest.mark.parametrize("code", ["AUTH_REQUIRED", "INVALID_ARGUMENT", "OPENAI_API_ERROR"])
async def test_credential_errors_never_print_provider_text(monkeypatch, ui, code):
    actions(monkeypatch, "check")
    request(monkeypatch, ui, status("environment"), KiraError(code, "credential-from-upstream"))
    await commands.account(ui, "openai_api")
    assert "credential-from-upstream" not in repr(ui.messages)
    assert ui.messages[0][1] == "error"


async def test_switch_from_an_active_chatgpt_selection_uses_the_api_and_new_effort(monkeypatch, ui):
    workspace = ui.workspace
    workspace.backend = "openai_chatgpt"
    workspace.session = {"id": "old-chat", "backend": "openai_chatgpt", "model": "other"}
    workspace.model = "other"
    rows = catalog({"data": [{"id": ASTRA}]})
    calls = request(monkeypatch, ui, {"models": []}, {"models": rows}, {"session": {"id": "new-chat"}})
    actions(monkeypatch, "openai_api\0" + ASTRA, "max")
    await commands.model(ui)
    assert (workspace.backend, workspace.model, workspace.effort) == ("openai_api", ASTRA, "max")
    assert not workspace.session
    await workspace._create_session()
    method, params = calls.await_args.args
    assert method == "session.create"
    assert params["backend"] == "openai_api" and params["model"] == ASTRA
    assert params["settings"] == {"tools": True, "reasoning_effort": "max", "web_search": "disabled"}
    assert "USD" in commands.model_detail(workspace, "openai_api", rows[0])[1]


async def test_web_choice_is_scoped_to_the_current_chat(monkeypatch, ui):
    actions(monkeypatch, "search", "live", "search", "cached")
    calls = request(monkeypatch, ui, status("saved"), {"session": {"id": "chat", "settings": {"web_search": "live"}}},
                    status("saved"), {})
    await commands.account(ui, "openai_api")
    await ui.workspace._create_session()
    assert calls.await_args.args[1]["settings"]["web_search"] == "live"
    await commands.account(ui, "openai_api")
    assert calls.await_args.args == ("session.web.update", {"project_id": "test", "session_id": "chat",
                                                           "web_search": "cached"})
    ui.workspace.new_chat()
    assert ui.workspace.pending_web_search == "disabled"


def test_api_turn_estimates_replace_duplicate_rounds_and_leave_unknown_prices_blank(ui):
    turn = ui.workspace._turn({"id": "run"})
    for seq, (index, inputs) in enumerate([(0, 100), (1, 200), (0, 300)], 1):
        turn.receive({"type": "usage", "seq": seq, "payload": {"source": "openai_api", "round": index,
                                                              "input_tokens": inputs, "output_tokens": 10}})
    assert "520 token" in turn.api_usage_line() and "USD" in turn.api_usage_line()
    turn.receive({"type": "usage", "seq": 4, "payload": {"source": "openai_api", "round": 2,
                                                       "input_tokens": 20, "model": "unpriced"}})
    assert turn.api_usage_line() == "540 token"
    partial = ui.workspace._turn({"id": "total"})
    partial.receive({"type": "usage", "seq": 1, "payload": {"source": "openai_api", "total_tokens": 200}})
    assert partial.api_usage_line() == "200 token"


@pytest.mark.parametrize(("entered", "expected"), [("0,875", 0.875), ("", 0.0), ("bad", 0.0), (None, 0.0)])
async def test_manual_eur_conversion_is_local_and_optional(monkeypatch, ui, entered, expected):
    from kira.ui.preferences import read_preferences

    actions(monkeypatch, "currency")
    monkeypatch.setattr(panels, "ask", AsyncMock(return_value=entered))
    calls = request(monkeypatch, ui, status("none"))
    await commands.account(ui, "openai_api")
    assert calls.await_count == 1
    assert read_preferences(ui.workspace.connection.paths.config)["openai_api_eur_per_usd"] == expected
    turn = ui.workspace._turn({"id": "run"})
    turn.receive({"type": "usage", "seq": 1, "payload": {"source": "openai_api", "input_tokens": 1_000, "output_tokens": 10}})
    assert ("EUR" in turn.api_usage_line(expected)) == bool(expected)


@pytest.mark.parametrize("model,kind", [("gpt-image-1", "image"), ("gpt-image-2", "image"),
                                        ("gpt-4o-mini-tts", "audio"), ("tts-1", "audio"), ("tts-1-hd", "audio")])
async def test_manual_media_turn_has_no_tools_handoff_web_or_mention_expansion(ui, model, kind, monkeypatch):
    from kira.backends.openai_media import catalog_entry
    workspace = ui.workspace
    workspace.pending_web_search = "live"
    workspace.session = {"id": "text", "backend": "openai_api", "model": ASTRA}
    await workspace.choose_model("openai_api", model, "high")
    assert workspace.api_media == kind and not workspace.session
    assert workspace.pending_web_search == "disabled"
    row = catalog_entry(model)
    row["usage_estimate"] = {"dots": 4}
    row["pricing"] = {"input_per_1m_usd": 1, "output_per_1m_usd": 2, "cached_input_per_1m_usd": 0}
    assert "USD" not in str(commands.model_detail(workspace, "openai_api", row))
    calls = request(monkeypatch, ui, {"session": {"id": "media"}}, {"run": {"id": "one"}}, {})
    monkeypatch.setattr(workspace, "expand_mentions", lambda prompt: pytest.fail("No agent context for media"))
    references = ["one", "two"] if kind == "image" else []
    assert await workspace.send("Literal @file:readme", attachments=references)
    assert [c.args[0] for c in calls.await_args_list] == ["session.create", "run.start", "run.subscribe"]
    create = calls.await_args_list[0].args[1]
    assert "handoff" not in create and create["settings"] == {"tools": False}
    send = calls.await_args_list[1].args[1]
    assert send["prompt"] == "Literal @file:readme" and send.get("attachments", []) == references
    assert not await workspace.send("Do not queue or steer")
    assert calls.await_count == 3


@pytest.mark.parametrize("model,instructions", [("gpt-4o-mini-tts", "Warm"), ("tts-1", ""), ("tts-1-hd", "")])
async def test_voice_options_obey_the_model_and_stay_in_this_chat(ui, monkeypatch, model, instructions):
    workspace = ui.workspace
    await workspace.choose_model("openai_api", model)
    actions(monkeypatch, "voice", "alloy", "voice", "echo")
    ask = AsyncMock(side_effect=["1,25", "Warm", "1.5", "Calm"] if instructions else ["1,25", "1.5"])
    monkeypatch.setattr(panels, "ask", ask)
    calls = request(monkeypatch, ui, status("saved"), {"session": {"id": "speech", "backend": "openai_api",
                                                                  "model": model}},
                    status("saved"), {"session": {"id": "speech", "backend": "openai_api", "model": model}})
    await commands.account(ui, "openai_api")
    await workspace._create_session()
    settings = calls.await_args_list[1].args[1]["settings"]
    assert settings == {"tools": False, "voice": {"model": model, "voice": "alloy", "speed": 1.25,
                                                **({"instructions": instructions} if instructions else {})}}
    await commands.account(ui, "openai_api")
    assert calls.await_args.args[0] == "session.configure"
    assert calls.await_args.args[1]["voice"]["voice"] == "echo"
    assert calls.await_args.args[1]["voice"]["speed"] == 1.5
    assert ask.await_count == (4 if instructions else 2)
    workspace.new_chat()
    assert not workspace.pending_voice


async def test_speech_refuses_attachments_and_overlong_prompts_without_calls(ui, monkeypatch):
    workspace = ui.workspace
    await workspace.choose_model("openai_api", "tts-1")
    ui.attachments = [{"id": "private-image"}]
    calls = request(monkeypatch, ui)
    assert not await workspace.send("read", attachments=["private-image"])
    await commands.attach(ui, "--clear")
    assert not ui.attachments
    assert not await workspace.send("a" * 4097)
    assert not await workspace.send("a", mode="plan")
    await commands.run(ui, "/research", "history", "/research history")
    assert not calls.await_count


@pytest.mark.parametrize("tool,folder,ext", [("image_generation", "generated_images", "png"),
                                             ("audio_generation", "generated_audio", "wav")])
def test_saved_result_opens_in_terminal_and_has_a_script_target(ui, tool, folder, ext):
    from kira.terminal.chat import open_command
    from kira.terminal.script import summary

    workspace = ui.workspace
    rendered = []
    workspace.commit = lambda block: rendered.append(workspace.renderer.ansi(block))
    turn = workspace._turn({"id": "run"})
    path = f"{folder}/sample.{ext}"
    args = {"tool_id": "media", "name": f"openai_api.{tool}"}
    for seq, (kind, payload) in enumerate([
        ("tool.started", args),
        ("tool.completed", {**args, "result": {"ok": True, "path": path}}),
        ("message.completed", {"item_id": "media", "content": "", "audio": {"ai_generated": ext == "wav"}}),
        ("run.state", {"state": "completed"}),
    ], 1):
        turn.receive({"type": kind, "payload": payload, "seq": seq})
    assert open_command(path) in "".join(rendered)
    assert summary(workspace, turn, ok=True, error=None)["tools"][0]["target"] == path
    if ext == "wav":
        assert "IA" in turn.final_text
