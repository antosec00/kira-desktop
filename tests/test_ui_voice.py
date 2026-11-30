"""The «Voce» bar, the cost confirmation and the audio player in the conversation."""

import io
import math
import os
import struct
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from kira.domain import voice
from kira.domain.paths import Paths
from kira.ui import audio_playback
from kira.ui.controller import Workspace

GEMINI = {"id": "gemini-3.8-flash-tts", "name": "Gemini 3.8 Flash TTS", "kind": "audio",
          "descriptions": {"it": "Voce naturale.", "en": "Natural voice."},
          "capabilities": {"audio_output": True},
          "audio": {"voices": [{"id": "kore", "name": "Kore", "lang": "multi", "gender": "female"},
                               {"id": "puck", "name": "Puck", "lang": "multi", "gender": "male"}],
                    "default_voice": {"it": "kore", "en": "puck"}, "max_input_chars": 3000,
                    "pricing_basis": "audio_duration",
                    "controls": {"instructions": {"max_chars": 500}, "dialogue": {"max_voices": 2},
                                 "tags": {"items": [{"category": "sound", "insert": "<laugh>",
                                                     "labels": {"it": "Risata", "en": "Laugh"}}]}}},
          "pricing": {"eur": {"per_kchar": 0.018, "per_minute_est": 0.016}}}
GROK = {"id": "grok-voice-tts-1.0", "name": "Grok Voice TTS 1.0", "kind": "audio", "capabilities": {"audio_output": True},
        "audio": {"voices": [{"id": "eve", "name": "Eve", "lang": "multi"}], "default_voice": {"it": "eve"},
                  "max_input_chars": 4000,
                  "controls": {"language": {"options": ["auto", "it", "en"]}, "speed": {"min": 0.7, "max": 1.5},
                               "tags": {"items": [{"category": "delivery", "open": "<whisper>", "close": "</whisper>",
                                                   "labels": {"it": "Sussurro"}}]}}},
        "pricing": {"eur": {"per_kchar": 0.018, "per_minute_est": 0.016}}}
ELEVEN = {"id": "eleven-v4", "name": "ElevenLabs v4", "kind": "audio", "premium": True,
          "capabilities": {"audio_output": True},
          "audio": {"voices": [{"id": "sarah", "name": "Sarah", "lang": "multi"}], "max_input_chars": 4000},
          "pricing": {"eur": {"per_kchar": 0.096, "per_minute_est": 0.087}}}


def ui_row(row: dict) -> dict:
    """A catalog row as the service hands it to the interface (see KiraCloudBackend.discover)."""
    eur = row["pricing"]["eur"]
    return {"id": row["id"], "name": row["name"], "description": "Descrizione.",
            "descriptions": row.get("descriptions", {}),
            "capabilities": {"tools": False, "images": False, "image_generation": False, "audio_generation": True},
            "audio": voice.audio_spec(row), "premium": row.get("premium") is True, "pricing_notice": {},
            "tools_verified": False,
            "pricing": {"currency": "EUR", "per_kchar": eur.get("per_kchar", 0.0),
                        "per_minute": eur.get("per_minute_est", 0.0), "per_second": eur.get("per_second", 0.0)}}


def clip_file(folder: Path, seconds: float = 1.0) -> Path:
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(8000)
        writer.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(n / 3))) for n in range(int(seconds * 8000))))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "kira-20261130-101500.wav"
    path.write_bytes(output.getvalue())
    return path


@pytest.fixture
def workspace(qapp, tmp_path, monkeypatch):
    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    view._connected_value = True
    root = tmp_path / "project"
    root.mkdir()
    view._project = {"id": "p", "name": "Voci", "root": str(root), "permission": "project_write", "memory": {}}
    view._projects = [view._project]
    view._backend, view._model, view._effort = "kira_cloud", "gemini-3.8-flash-tts", ""
    view._catalogs = {"kira_cloud": {"available": True, "account": {"connected": True, "plan_active": True},
                                     "models": [ui_row(GEMINI), ui_row(GROK), ui_row(ELEVEN),
                                                {"id": "kira-auto", "name": "Kira Auto", "tools_verified": True,
                                                 "capabilities": {"tools": True}}]}}
    view._preferences["onboarding_complete"] = True
    calls: list = []
    monkeypatch.setattr(view.client, "request", lambda *args, **kwargs: calls.append(args) or True)
    view.calls = calls
    yield view
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_bar_offers_only_what_the_model_declares(workspace) -> None:
    bar = workspace.voice
    assert workspace.audioGenerationSelected and bar.active and bar.modelName == "Gemini 3.8 Flash TTS"
    assert bar.showVoice and [row["id"] for row in bar.voices] == ["kore", "puck"]
    assert bar.voices[0]["label"] == "Kore · Multilingue · femminile"
    assert bar.selectedVoice == "kore" and bar.dialogueAvailable and bar.instructionsLimit == 500
    assert not bar.speedAvailable and bar.languages == [] and bar.tagsAvailable
    assert bar.tagGroups == [{"category": "sound", "label": "Suoni", "items": [
        {"label": "Risata", "insert": "<laugh>", "open": "", "close": "", "sample": "<laugh>"}]}]
    # Descriptions follow the interface language.
    assert next(row for row in workspace.models if row["id"] == GEMINI["id"])["description"] == "Voce naturale."

    workspace._model = GROK["id"]
    assert bar.speedAvailable and (bar.speedMin, bar.speedMax) == (0.7, 1.5)
    assert [row["code"] for row in bar.languages] == ["auto", "it", "en"] and bar.language == "auto"
    assert not bar.dialogueAvailable and bar.instructionsLimit == 0
    bar.setSpeed(1.25)
    bar.setLanguage("en")
    assert bar.speed == 1.25 and bar.speedLabel.endswith("1,25") and bar.language == "en"
    assert bar.saved_setting() == {"model": GROK["id"], "speed": 1.25, "language": "en"}

    workspace._model = "kira-auto"
    assert not bar.active and not workspace.audioGenerationSelected


def test_estimate_limits_and_confirmation_before_sending(workspace) -> None:
    bar = workspace.voice
    shown = bar.estimate("Buongiorno a tutti.")
    assert shown["counter"] == "19 / 3.000 caratteri" and shown["cost"].startswith("circa 0,000")
    assert shown["duration"].startswith("circa ") and not shown["blocked"] and not shown["confirm"]
    too_long = bar.estimate("a" * 3001)
    assert too_long["blocked"] and "massimo 3.000" in too_long["warning"]
    # Sending a text that is too long is refused in the app: nothing reaches the service.
    workspace._session = {"id": "s", "project_id": "p", "settings": {}}
    workspace.sendMode("a" * 3001, "execute")
    assert "Testo troppo lungo" in workspace._notice and not workspace.calls

    # Above 0.10 € a message needs a confirmation.
    workspace._model = ELEVEN["id"]
    asked: list[str] = []
    bar.confirmationRequested.connect(asked.append)
    text = "Parole da leggere. " * 80
    assert bar.estimate(text)["confirm"]
    workspace.sendMode(text, "execute")
    assert asked and "circa 0,15" in asked[0] and not workspace.calls
    # Confirmed: the chat's voice choices are saved first, then the message goes.
    bar.confirmSend()
    method, params = workspace.calls[0][:2]
    assert method == "session.configure" and params["voice"] == {"model": ELEVEN["id"]}


def test_new_chat_carries_the_voice_choices(workspace) -> None:
    workspace.voice.setInstructions("tono calmo")
    request, _soul = workspace.new_chat_request()
    assert request["settings"]["voice"] == {"model": GEMINI["id"], "instructions": "tono calmo"}
    # A chat opened later brings back what was saved with it.
    workspace._session = {"id": "s2", "settings": {"voice": {"model": GEMINI["id"], "voice": "puck"}}}
    assert workspace.voice.selectedVoice == "puck"


def test_audio_answer_becomes_a_player_row_and_plays_without_libraries(workspace, monkeypatch, tmp_path) -> None:
    view = workspace
    saved = clip_file(Path(view._project["root"]) / "generated_audio")
    view._session = {"id": "s", "project_id": "p", "settings": {}}
    view._runs["run"] = {"id": "run", "project_id": "p", "session_id": "s", "created_at": "2026-01-01T10:00:00Z",
                         "state": "running"}
    view._event({"run_id": "run", "seq": 1, "type": "tool.started", "timestamp": "2026-01-01T10:01:00Z",
                 "payload": {"tool_id": "t", "name": "kira_cloud.audio_generation", "source": "kira_cloud",
                             "arguments": {"model": GEMINI["id"], "chars": 19}}})
    assert view.transcript.rows[-1]["receiptLabel"] == "Lettura ad alta voce"
    audio = {"path": str(saved), "name": saved.name, "in_project": True, "mime": "audio/wav", "seconds": 1.0,
             "model": GEMINI["id"], "model_name": "Gemini 3.8 Flash TTS", "voice": "Kore", "chars": 19,
             "cost_eur": 0.0004}
    view._event({"run_id": "run", "seq": 2, "type": "message.completed", "timestamp": "2026-01-01T10:01:01Z",
                 "payload": {"item_id": "a", "content": "", "audio": audio}})
    assert view.transcript.rows[-1]["audio"]["path"] == str(saved)

    started: list[list[str]] = []

    class Player:
        def __init__(self, argv, **_kwargs):
            started.append(argv)
            self.returncode = None

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.returncode = -9

    monkeypatch.setattr(audio_playback, "detect_player", lambda: ("pw-play",))
    monkeypatch.setattr(audio_playback.subprocess, "Popen", Player)
    player = view.audio
    player.toggle(audio)
    assert player.playing and started[-1] == ["pw-play", str(saved)] and player.duration == pytest.approx(1.0)
    player._started -= 0.4  # 0.4 s later
    player.toggle(audio)  # pause
    assert not player.playing and player.position == pytest.approx(0.4, abs=0.05)
    player.toggle(audio)  # resume from there, with a private copy of the rest
    resumed = Path(started[-1][1])
    assert resumed.parent == view.paths.runtime / "audio-playback" and resumed.stat().st_mode & 0o077 == 0
    player.stop()

    # Only files where Kira saves audio are played.
    outside = clip_file(tmp_path / "elsewhere")
    player.play({"path": str(outside)})
    assert not player.playing and "non è più disponibile" in view._notice


def test_qml_bar_and_player_load_in_the_window(workspace, qtbot, qtlog) -> None:
    from kira.ui.app import create_engine

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    view = workspace
    saved = clip_file(Path(view._project["root"]) / "generated_audio")
    view._session = {"id": "s", "project_id": "p", "settings": {}}
    engine = create_engine(view)
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    window.resize(1380, 900)
    qtbot.wait(60)
    try:
        def find(name):
            return next((item for item in walk(window.contentItem()) if item.objectName() == name), None)

        bar = find("voiceBar")
        assert bar is not None and bar.isVisible()
        prompt = find("prompt")
        assert prompt.property("placeholderText").startswith("Scrivi il testo da leggere")
        prompt.setProperty("text", "Ciao")
        qtbot.wait(30)
        assert find("voiceCharacters").property("text") == "4 / 3.000 caratteri"
        assert find("voiceCost").property("text").startswith("Costo stimato: circa")
        assert find("voiceInstructions").isVisible() and find("voiceDialogueButton").isVisible()
        assert not find("voiceSpeed").isVisible()
        # The tag goes where the cursor is, in the model's own syntax.
        prompt.setProperty("cursorPosition", 4)
        from PySide6.QtCore import QMetaObject, Q_ARG

        QMetaObject.invokeMethod(bar, "insertTag", Q_ARG("QVariant", {"insert": " <laugh>", "open": "", "close": ""}))
        assert prompt.property("text") == "Ciao <laugh>"
        view.transcript.append(kind="assistant", title="KIRA", body="", status="completo", runId="run", toolId="a",
                               audio={"path": str(saved), "name": saved.name, "in_project": True, "seconds": 1.0,
                                      "model_name": "Gemini 3.8 Flash TTS", "voice": "Kore", "chars": 4,
                                      "cost_eur": 0.0001})
        qtbot.waitUntil(lambda: find("audioPlay") is not None, timeout=3000)
        assert find("audioTime").property("text") == "0:00 / 0:01"
        assert "Voce sintetica generata con AI" in find("audioReceipt").property("text")
        view._model = "kira-auto"
        view.changed.emit()
        qtbot.wait(30)
        assert not bar.isVisible()
        assert not any("ReferenceError" in record.message or "binding loop" in record.message.lower()
                       or "TypeError:" in record.message for record in qtlog.records), \
            [record.message for record in qtlog.records]
    finally:
        window.setProperty("closeConfirmed", True)
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_service_estimate_replaces_the_local_one_after_a_pause(workspace, qtbot) -> None:
    bar = workspace.voice
    local = bar.estimate("Buongiorno a tutti.")
    assert local["source"] == "local"
    qtbot.waitUntil(lambda: any(call[0] == "backend.account" for call in workspace.calls), timeout=3000)
    method, params, done = next(call for call in workspace.calls if call[0] == "backend.account")[:3]
    assert params == {"backend": "kira_cloud", "action": "voice_estimate", "model": GEMINI["id"],
                      "text": "Buongiorno a tutti.", "voice": {"model": GEMINI["id"]}}
    done({"cost_eur_est": 0.12, "cost_usd_est": 0.13, "max_cost_eur": 0.2, "max_cost_usd": 0.21,
          "seconds_est": 75.0, "free_lane": False, "over_request_cap": False})
    shown = bar.estimate("Buongiorno a tutti.")
    assert shown["source"] == "service" and shown["cost"] == "circa 0,12 €" and shown["confirm"]
    assert shown["duration"] == "circa 1 min 15 s"
    # The confirmation follows the service's figure.
    asked: list[str] = []
    bar.confirmationRequested.connect(asked.append)
    workspace._session = {"id": "s", "project_id": "p", "settings": {}}
    workspace.sendMode("Buongiorno a tutti.", "execute")
    assert asked == ["Questo audio costerà circa 0,12 €. Vuoi inviarlo?"]
