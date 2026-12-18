"""Voice dictation (A4, controllo del 17/12/2026).

Choices of the owner: dictation stays, without the undeclared fallback to OpenAI,
and its button shows only where it works (a recorder and a transcription engine on
this computer); otherwise a line says what to install. The transcription language
is the interface language and the errors are translated.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

import kira.domain.ambient as ambient
import kira.ui.ambient_controller as controller_module
from kira.domain.ambient import VoiceError, probe_voice_capabilities, transcribe_audio_file
from kira.domain.paths import Paths

QML = Path(__file__).resolve().parents[1] / "src" / "kira" / "ui" / "qml"
RECORDER = ("arecord", ["arecord"])
ENGINE = ("whisper-cli", "/usr/bin/whisper-cli")


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "voice.wav"
    path.write_bytes(b"RIFF" + b"\x00" * 200)
    return path


def no_network(*args, **kwargs):
    raise AssertionError("dictation must never send audio over the network")


@pytest.mark.parametrize(("recorder", "engine", "available", "missing"), [
    (RECORDER, ENGINE, True, []),
    (None, ENGINE, False, ["recorder"]),
    (RECORDER, None, False, ["engine"]),
    (None, None, False, ["recorder", "engine"]),
])
def test_dictation_is_available_only_with_a_recorder_and_an_engine(monkeypatch, recorder, engine, available,
                                                                   missing):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "x" * 24)  # never a reason to offer dictation
    monkeypatch.setattr(ambient, "detect_audio_recorder", lambda: recorder)
    monkeypatch.setattr(ambient, "detect_local_whisper", lambda: engine)
    found = probe_voice_capabilities()
    assert found["available"] is available
    assert found["missing"] == missing
    assert "cloud_stt_configured" not in found


def test_windows_has_no_recorder(monkeypatch):
    monkeypatch.setattr(ambient.sys, "platform", "win32")
    monkeypatch.setattr(ambient.shutil, "which", lambda name: "C:\\Tools\\" + name + ".exe")
    assert ambient.detect_audio_recorder() is None
    assert probe_voice_capabilities()["platform_supported"] is False


def test_no_audio_goes_to_openai_without_a_local_engine(audio, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "x" * 24)
    monkeypatch.setattr(ambient, "detect_local_whisper", lambda: None)
    monkeypatch.setattr(ambient.subprocess, "run", no_network)
    import httpx
    monkeypatch.setattr(httpx, "post", no_network)
    with pytest.raises(VoiceError) as raised:
        transcribe_audio_file(audio, language="it")
    assert raised.value.code == "no_engine"
    assert not hasattr(ambient, "httpx")


@pytest.mark.parametrize("language", ["it", "en"])
def test_the_local_engine_receives_the_language(audio, monkeypatch, language):
    seen = []

    class Done:
        returncode = 0
        stdout = "ciao\n"

    monkeypatch.setattr(ambient, "detect_local_whisper", lambda: ENGINE)
    monkeypatch.setattr(ambient.subprocess, "run", lambda command, **kwargs: seen.append(command) or Done())
    assert transcribe_audio_file(audio, language=language)["text"] == "ciao"
    assert seen[0][seen[0].index("-l") + 1] == language


def test_a_failing_engine_and_a_short_recording_have_their_own_codes(audio, tmp_path, monkeypatch):
    class Failed:
        returncode = 1
        stdout = ""

    monkeypatch.setattr(ambient, "detect_local_whisper", lambda: ENGINE)
    monkeypatch.setattr(ambient.subprocess, "run", lambda *args, **kwargs: Failed())
    with pytest.raises(VoiceError) as raised:
        transcribe_audio_file(audio, language="it")
    assert raised.value.code == "engine_failed"
    short = tmp_path / "short.wav"
    short.write_bytes(b"RIFF")
    with pytest.raises(VoiceError) as raised:
        transcribe_audio_file(short, language="it")
    assert raised.value.code == "too_short"


@pytest.fixture
def workspace(qapp, tmp_path, monkeypatch):
    from kira.ui.controller import Workspace

    view = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    yield view
    view.close()
    view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_window_transcribes_in_the_interface_language_and_translates_errors(workspace, monkeypatch, tmp_path):
    from PySide6.QtQml import QQmlEngine

    from kira.ui.i18n import Localization

    languages = []

    def transcribe(path, *, language):
        languages.append(language)
        raise VoiceError("no_engine")

    monkeypatch.setattr(controller_module, "transcribe_audio_file", transcribe)
    monkeypatch.setattr(workspace, "_background", lambda work, done: done(work()))
    engine = QQmlEngine()
    localization = Localization(workspace, engine, engine)
    voice = workspace.ambient
    wav = tmp_path / "rec.wav"
    try:
        for code, expected in (("en", "transcription engine"), ("it", "motore di trascrizione")):
            localization.setLanguage(code)
            wav.write_bytes(b"RIFF" + b"\x00" * 200)
            voice._recording, voice._record_path, voice._record_proc = True, wav, None
            voice.stopDictation()
            assert languages[-1] == code
            assert expected in voice.voiceStatusLabel
    finally:
        localization.setLanguage("it")
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_button_follows_the_probe(workspace, monkeypatch):
    voice = workspace.ambient
    monkeypatch.setattr(controller_module, "probe_voice_capabilities",
                        lambda: {"available": False, "missing": ["engine"], "platform_supported": True})
    voice.refreshDictation()
    assert voice.dictationAvailable is False
    assert "whisper" in voice.dictationHint.lower()
    started = []
    monkeypatch.setattr(controller_module.subprocess, "Popen", lambda *a, **k: started.append(a))
    voice.startDictation("composer")
    assert started == [] and voice.recording is False
    monkeypatch.setattr(controller_module, "probe_voice_capabilities",
                        lambda: {"available": True, "missing": [], "platform_supported": True})
    voice.refreshDictation()
    assert voice.dictationAvailable is True and voice.dictationHint == ""
    # Windows: nothing to install yet, so no line either.
    monkeypatch.setattr(controller_module, "probe_voice_capabilities",
                        lambda: {"available": False, "missing": ["recorder", "engine"], "platform_supported": False})
    voice.refreshDictation()
    assert voice.dictationAvailable is False and voice.dictationHint == ""


@pytest.mark.parametrize(("name", "button"), [("Main.qml", "voiceDictationButton"),
                                               ("AmbientOverlay.qml", "spotlightVoiceButton")])
def test_the_buttons_are_shown_only_where_dictation_works(name, button):
    text = (QML / name).read_text(encoding="utf-8")
    block = text[text.index(f'objectName: "{button}"'):]
    block = block[:block.index("}")]
    assert "visible: ambient.dictationAvailable" in block
    assert "API" not in block
    assert "dictationHint" in text


def test_the_guide_lists_no_network_contact_for_dictation():
    root = Path(__file__).resolve().parents[1] / "docs"
    italian = (root / "it" / "PERMESSI_E_SICUREZZA.md").read_text(encoding="utf-8")
    english = (root / "en" / "PERMISSIONS_AND_SECURITY.md").read_text(encoding="utf-8")
    assert "La dettatura vocale non contatta nessuno" in italian and "l'audio non esce dal computer" in italian
    assert "Voice dictation contacts no one" in english and "the audio never leaves\nthe computer" in english


def test_sys_is_imported_for_the_platform_check():
    assert ambient.sys is sys
