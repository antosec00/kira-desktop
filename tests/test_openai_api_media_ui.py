"""OpenAI media controls use only the selected account. No provider is contacted."""

import pytest
from PySide6.QtCore import QMetaObject

from kira.backends.openai_media import catalog_entry
from test_ui_image_editor import app as app, open_editor
from test_ui_voice import workspace as workspace

API = "openai_api"
IMAGE = "gpt-image-1"
SPEECH = "gpt-4o-mini-tts"
TEXT = "gpt-6.3-astra"


def use_api(view, model):
    view._settings.update(openai_api_enabled=True, kira_cloud_enabled=True)
    view._catalogs[API] = {"available": True, "models": [
        {"id": TEXT, "name": "GPT-6.3 Astra", "capabilities": {"tools": True, "images": True}},
        catalog_entry(IMAGE), catalog_entry(SPEECH), catalog_entry("tts-1")]}
    view._backend, view._model = API, model
    if view._session:
        view._session.update(backend=API, model=model)
    view.changed.emit()


def test_voice_is_local_until_send_and_never_asks_kira_cloud_for_an_estimate(workspace):
    view = workspace
    bar = view.voice
    bar.estimate("Earlier cloud draft")
    use_api(view, SPEECH)
    bar._ask_service()  # A delayed estimate from the provider that was in use before.
    assert view.audioGenerationSelected and view.apiMediaSelected and bar.active
    assert {row["id"] for row in bar.voices} >= {"alloy", "nova"}
    assert bar.speedAvailable and bar.instructionsLimit > 0
    bar.setVoice("nova")
    bar.setSpeed(1.25)
    bar.setInstructions("Piano")
    estimate = bar.estimate("Testo sintetico.")
    assert not estimate["cost"] and not estimate["confirm"] and not estimate["blocked"]
    assert "OpenAI API" in bar.pricingNotice
    assert not bar._estimate_timer.isActive() or bar._wanted is None
    bar._ask_service()
    assert not any(c[0] == "backend.account" for c in view.calls)
    assert bar.estimate("a" * 4097)["blocked"]
    request, _ = view.new_chat_request()
    assert request["backend"] == API and request["settings"]["voice"] == {
        "model": SPEECH, "voice": "nova", "speed": 1.25, "instructions": "Piano"}
    view._model = "tts-1"
    assert bar.active and bar.instructionsLimit == 0 and not bar.instructions
    assert not bar.check_send("a" * 4097, "execute")


def test_speech_voice_persists_without_crossing_providers(workspace):
    view = workspace
    use_api(view, SPEECH)
    view._session = {"id": "test", "project_id": "p", "backend": API, "model": SPEECH, "settings": {}}
    view.voice.setVoice("nova")
    view.send("Testo sintetico.")
    method, params, accepted, _ = view.calls[-1]
    assert method == "session.configure" and params["voice"] == {"model": SPEECH, "voice": "nova"}
    view._backend = "kira_cloud"
    view._catalogs["kira_cloud"]["models"].append(catalog_entry(SPEECH))
    assert view.voice.selectedVoice != "nova"
    accepted({"session": {**view._session, "settings": {"voice": params["voice"]}}})
    assert not any(c[0] == "run.start" for c in view.calls)


@pytest.mark.parametrize("model", [SPEECH, IMAGE])
def test_media_models_require_manual_submission_and_are_not_agents(workspace, model):
    view = workspace
    use_api(view, model)
    view._session = {"id": "test", "project_id": "p", "backend": API, "model": model, "settings": {}}
    assert view.apiMediaSelected
    assert not view.toolsEnabled and not view.canUseTools and not view.web.available
    assert not view.workbench.steeringAvailable and view.workbench.goalUnavailableReason
    view.workbench.createTrigger("cron", "@daily", "Task", 1)
    view.workbench.enqueue("Task")
    view.workbench.startAutonomousGoal("Task")
    view.teams.prepareDraft()
    assert not view.teams.draft["model"]
    assert [row["id"] for row in view.teams.models] == [TEXT]
    view.teams._project_id = "p"
    view.teams._draft.update(goal="Task", model=model)
    view.teams.startTeam()
    assert not any(c[0] in {"queue.add", "trigger.create", "goal.start", "team.start"} for c in view.calls)


def test_api_image_editor_stays_on_the_originating_provider(app, qtbot):
    ui = app()
    use_api(ui.view, IMAGE)
    ui.calls.clear()
    open_editor(ui, qtbot)
    assert ui.editor.chatEditable and ui.editor.openaiApi and ui.editor.providerOn
    assert ui.view.imageGenerationSelected and ui.view.referenceImageLimit > 0
    assert ui.editor.priceText == "" and ui.find("imageEditorApiPrice").isVisible()
    assert [row["id"] for row in ui.editor.models] == [IMAGE]
    assert all(t["enabled"] for t in ui.editor.tools)
    context = ui.engine.rootContext().contextProperty("chatContext")
    assert not context.directContext
    context.compact()
    ui.view.workbench.setMode("plan")
    ui.editor.setText("Modifica il colore.")
    ui.editor.submit()
    method, params, _, _ = ui.calls[-1]
    assert params["mode"] == "plan"
    assert method == "run.start" and params["attachments"] == [ui.picture["id"]]
    assert params["image_edit"]["source"] == ui.picture["id"]
    assert "session.context.compact" not in ui.methods()
    assert not any((c[1] or {}).get("backend") == "kira_cloud" for c in ui.calls)


def test_api_image_editor_only_enables_openai_api_and_refuses_a_late_switch(app, qtbot):
    ui = app(kira_cloud=False)
    use_api(ui.view, IMAGE)
    ui.view._settings.update(kira_cloud_enabled=False, openai_api_enabled=False)
    open_editor(ui, qtbot)
    assert not ui.editor.providerOn and "OpenAI API" in ui.editor.blocker
    assert QMetaObject.invokeMethod(ui.find("imageEditorTurnOn"), "clicked")
    assert ui.last("settings.update")[1] == {"openai_api_enabled": True}
    ui.view._session["backend"] = "kira_cloud"
    ui.editor.setText("Modifica il colore.")
    ui.editor.submit()
    assert "run.start" not in ui.methods()


def test_voice_bar_and_receipt_are_ready_without_a_quota_or_price(app, qtbot):
    ui = app()
    use_api(ui.view, SPEECH)
    qtbot.waitUntil(lambda: ui.find("voiceBar").isVisible())
    assert ui.find("voiceInstructions").isVisible() and ui.find("voiceSpeed").isVisible()
    assert not ui.find("voiceCost").isVisible()
    assert "OpenAI API" in ui.find("voicePricingNotice").property("text")
    ui.emit("first", "tool.started", {"tool_id": "speech", "name": "openai_api.audio_generation",
                                      "source": API, "arguments": {"model": SPEECH}})
    assert ui.view.transcript.rows[-1]["receiptLabel"] == "Lettura ad alta voce"
