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


@pytest.fixture
def whisper_model(tmp_path, monkeypatch):
    """whisper.cpp works only with a model named in KIRA_WHISPER_MODEL."""
    model = make_model(tmp_path / "ggml-base.bin")
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(model))
    return model


def make_model(path: Path) -> Path:
    """A file the size of a small model (sparse: no disk used); whisper.cpp models have tens of MB."""
    with path.open("wb") as handle:
        handle.write(b"lmgg")
        handle.truncate(2 << 20)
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
    monkeypatch.setattr(ambient, "detect_local_whisper", lambda *_: engine)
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
    monkeypatch.setattr(ambient, "detect_local_whisper", lambda *_: None)
    monkeypatch.setattr(ambient.subprocess, "run", no_network)
    import httpx
    monkeypatch.setattr(httpx, "post", no_network)
    with pytest.raises(VoiceError) as raised:
        transcribe_audio_file(audio, language="it")
    assert raised.value.code == "no_engine"
    assert not hasattr(ambient, "httpx")


@pytest.mark.parametrize("language", ["it", "en"])
def test_the_local_engine_receives_the_language(audio, whisper_model, monkeypatch, language):
    seen = []

    class Done:
        returncode = 0
        stdout = "ciao\n"

    monkeypatch.setattr(ambient, "detect_local_whisper", lambda *_: ENGINE)
    monkeypatch.setattr(ambient.subprocess, "run", lambda command, **kwargs: seen.append(command) or Done())
    assert transcribe_audio_file(audio, language=language)["text"] == "ciao"
    assert seen[0][seen[0].index("-l") + 1] == language


def test_a_failing_engine_and_a_short_recording_have_their_own_codes(audio, whisper_model, tmp_path, monkeypatch):
    class Silent:
        returncode = 0
        stdout = ""

    monkeypatch.setattr(ambient, "detect_local_whisper", lambda *_: ENGINE)
    monkeypatch.setattr(ambient.subprocess, "run", lambda *args, **kwargs: Silent())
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
                        lambda **_: {"available": False, "missing": ["engine"], "platform_supported": True})
    voice.refreshDictation()
    assert voice.dictationAvailable is False
    assert "whisper" in voice.dictationHint.lower()
    started = []
    monkeypatch.setattr(controller_module.subprocess, "Popen", lambda *a, **k: started.append(a))
    voice.startDictation("composer")
    assert started == [] and voice.recording is False
    monkeypatch.setattr(controller_module, "probe_voice_capabilities",
                        lambda **_: {"available": True, "missing": [], "platform_supported": True})
    voice.refreshDictation()
    assert voice.dictationAvailable is True and voice.dictationHint == ""
    # Windows: nothing to install yet, so no line either.
    monkeypatch.setattr(controller_module, "probe_voice_capabilities",
                        lambda **_: {"available": False, "missing": ["recorder", "engine"], "platform_supported": False})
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
    assert "La dettatura vocale non invia l'audio a nessuno" in italian and "l'audio non esce dal computer" in italian
    assert "Voice dictation sends the audio to no one" in english and "the audio never leaves the computer" in english


def test_sys_is_imported_for_the_platform_check():
    assert ambient.sys is sys


# --- whisper.cpp needs its model (revisione indipendente, importante 1) ---------------

def _only_whisper_cpp_on_path(monkeypatch):
    monkeypatch.setattr(ambient.shutil, "which", lambda name: "/usr/bin/whisper-cli" if name == "whisper-cli" else None)
    monkeypatch.setattr("importlib.util.find_spec", lambda name, *a, **k: None)


def test_whisper_cpp_without_a_model_is_not_an_engine(monkeypatch, tmp_path):
    _only_whisper_cpp_on_path(monkeypatch)
    monkeypatch.delenv("KIRA_WHISPER_MODEL", raising=False)
    assert ambient.detect_local_whisper("it") is None
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(tmp_path / "missing.bin"))
    assert ambient.detect_local_whisper("it") is None
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(tmp_path))  # a folder is not a model
    assert ambient.detect_local_whisper("it") is None
    monkeypatch.setattr(ambient, "detect_audio_recorder", lambda: RECORDER)
    found = probe_voice_capabilities(language="it")
    assert found["available"] is False and found["missing"] == ["engine"]


def test_whisper_cpp_with_a_model_is_offered_in_both_languages(monkeypatch, tmp_path):
    _only_whisper_cpp_on_path(monkeypatch)
    model = make_model(tmp_path / "ggml-base.bin")
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(model))
    monkeypatch.setattr(ambient, "detect_audio_recorder", lambda: RECORDER)
    for language in ("it", "en"):
        assert ambient.detect_local_whisper(language) == ("whisper-cli", "/usr/bin/whisper-cli")
        assert probe_voice_capabilities(language=language)["available"] is True


@pytest.mark.parametrize("name", ["ggml-base.en.bin", "ggml-tiny.en-q5_1.bin", "GGML-SMALL.EN.BIN"])
def test_an_english_only_model_is_offered_only_in_english(monkeypatch, tmp_path, name):
    _only_whisper_cpp_on_path(monkeypatch)
    model = make_model(tmp_path / name)
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(model))
    assert ambient.detect_local_whisper("it") is None
    assert ambient.detect_local_whisper("en") == ("whisper-cli", "/usr/bin/whisper-cli")


def test_whisper_cpp_receives_the_model(audio, monkeypatch, tmp_path):
    _only_whisper_cpp_on_path(monkeypatch)
    model = make_model(tmp_path / "ggml-small.bin")
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(model))
    seen = []

    class Done:
        returncode = 0
        stdout = "ciao\n"

    monkeypatch.setattr(ambient.subprocess, "run", lambda command, **kwargs: seen.append(command) or Done())
    assert transcribe_audio_file(audio, language="it") == {"text": "ciao", "engine": "whisper-cli"}
    assert seen[0][seen[0].index("-m") + 1] == str(model)
    assert seen[0][seen[0].index("-l") + 1] == "it"


def test_the_guides_say_how_whisper_cpp_gets_its_model_and_who_downloads_models():
    root = Path(__file__).resolve().parents[1] / "docs"
    for path in (root / "it" / "PERMESSI_E_SICUREZZA.md", root / "en" / "PERMISSIONS_AND_SECURITY.md",
                 root / "it" / "GUIDA_UTENTE.md", root / "en" / "USER_GUIDE.md"):
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert "KIRA_WHISPER_MODEL" in text, path.name
        assert "il modello che gli hai dato tu" not in text and "the model you gave it" not in text, path.name
    for path in (root / "it" / "PERMESSI_E_SICUREZZA.md", root / "en" / "PERMISSIONS_AND_SECURITY.md"):
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert "Hugging Face" in text and "faster-whisper" in text, path.name


# --- seconda revisione: minori 1, 2 e 3 -------------------------------------------------

def test_an_unreadable_or_tiny_model_is_not_an_engine_and_the_hint_says_so(monkeypatch, tmp_path):
    """Minore 1: a model Kira cannot read gives no microphone and a hint about the file."""
    _only_whisper_cpp_on_path(monkeypatch)
    monkeypatch.setattr(ambient, "detect_audio_recorder", lambda: RECORDER)
    empty = tmp_path / "ggml-base.bin"
    empty.write_bytes(b"")
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(empty))
    assert ambient.detect_local_whisper("it") is None
    found = probe_voice_capabilities(language="it")
    assert found["available"] is False and found["whisper_model_issue"] == "unreadable"
    if hasattr(ambient.os, "geteuid") and ambient.os.geteuid() != 0:  # root reads everything
        locked = make_model(tmp_path / "ggml-small.bin")
        locked.chmod(0)
        try:
            monkeypatch.setenv("KIRA_WHISPER_MODEL", str(locked))
            assert ambient.detect_local_whisper("it") is None
            assert probe_voice_capabilities(language="it")["whisper_model_issue"] == "unreadable"
        finally:
            locked.chmod(0o600)
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(tmp_path / "missing.bin"))
    assert probe_voice_capabilities(language="it")["whisper_model_issue"] == "missing"
    monkeypatch.delenv("KIRA_WHISPER_MODEL")
    assert probe_voice_capabilities(language="it")["whisper_model_issue"] == ""


@pytest.mark.parametrize("name", ["ggml-distil-large-v3.bin", "ggml-distil-medium.en.bin", "Distil-Small.bin"])
def test_distil_models_are_english_only(monkeypatch, tmp_path, name):
    """Minore 2: the distil models understand only English, like the «.en» ones."""
    _only_whisper_cpp_on_path(monkeypatch)
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(make_model(tmp_path / name)))
    assert ambient.detect_local_whisper("it") is None
    assert ambient.detect_local_whisper("en") == ("whisper-cli", "/usr/bin/whisper-cli")
    monkeypatch.setattr(ambient, "detect_audio_recorder", lambda: RECORDER)
    assert probe_voice_capabilities(language="it")["whisper_model_issue"] == "english_only"
    assert probe_voice_capabilities(language="en")["whisper_model_issue"] == ""


def test_a_multilingual_model_with_a_name_like_distil_is_not_mistaken(monkeypatch, tmp_path):
    _only_whisper_cpp_on_path(monkeypatch)
    monkeypatch.setenv("KIRA_WHISPER_MODEL", str(make_model(tmp_path / "ggml-large-v3-turbo.bin")))
    assert ambient.detect_local_whisper("it") == ("whisper-cli", "/usr/bin/whisper-cli")


@pytest.mark.parametrize(("issue", "words"), [
    ("english_only", ("solo l'inglese", "ggml-base.bin", "interfaccia in inglese")),
    ("unreadable", ("KIRA_WHISPER_MODEL", "leggere")),
    ("missing", ("KIRA_WHISPER_MODEL", "non c'è")),
])
def test_the_hint_names_the_problem_of_the_model(workspace, monkeypatch, issue, words):
    """Minori 1 e 2: the variable is already set, so the hint speaks of the model."""
    voice = workspace.ambient
    monkeypatch.setattr(controller_module, "probe_voice_capabilities",
                        lambda **_: {"available": False, "missing": ["engine"], "platform_supported": True,
                                     "whisper_model_issue": issue})
    voice.refreshDictation()
    assert voice.dictationAvailable is False
    for word in words:
        assert word in voice.dictationHint, voice.dictationHint
    assert voice.dictationShortHint == "Dettatura non disponibile"


def test_a_recorder_missing_too_keeps_the_general_hint(workspace, monkeypatch):
    voice = workspace.ambient
    monkeypatch.setattr(controller_module, "probe_voice_capabilities",
                        lambda **_: {"available": False, "missing": ["recorder", "engine"],
                                     "platform_supported": True, "whisper_model_issue": "english_only"})
    voice.refreshDictation()
    assert "registratore" in voice.dictationHint


def test_whisper_cpp_stopping_with_an_error_points_at_the_model(audio, whisper_model, workspace, monkeypatch):
    """Minore 1: a file that is not a model makes whisper-cli fail, not «speak closer»."""
    class Failed:
        returncode = 3
        stdout = ""
        stderr = "whisper_model_load: invalid model data (bad magic)\nerror: failed to initialize whisper context\n"

    monkeypatch.setattr(ambient, "detect_local_whisper", lambda *_: ENGINE)
    monkeypatch.setattr(ambient.subprocess, "run", lambda *args, **kwargs: Failed())
    with pytest.raises(VoiceError) as raised:
        transcribe_audio_file(audio, language="it")
    assert raised.value.code == "model_failed"
    text = workspace.ambient._voice_error_text(raised.value)
    assert "KIRA_WHISPER_MODEL" in text and "più vicino" not in text


class _FakeFasterWhisper:
    """faster_whisper.WhisperModel that remembers how it was built; ``cached`` = model on disk."""

    cached = True
    calls: list[dict] = []

    def __init__(self, name, **kwargs):
        type(self).calls.append(dict(kwargs))
        if kwargs.get("local_files_only") and not type(self).cached:
            raise FileNotFoundError("not in the cache")

    def transcribe(self, path, language=None):
        return [type("Segment", (), {"text": " ciao "})()], None


@pytest.fixture
def faster_whisper(monkeypatch):
    import types

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = _FakeFasterWhisper
    _FakeFasterWhisper.calls = []
    _FakeFasterWhisper.cached = True
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    monkeypatch.setattr(ambient, "detect_local_whisper", lambda *_: ("faster_whisper", "python:faster_whisper"))
    return _FakeFasterWhisper


def test_faster_whisper_with_the_model_on_disk_does_not_go_online(audio, faster_whisper):
    """Minore 3: with the model in the cache, no request to Hugging Face."""
    assert transcribe_audio_file(audio, language="it") == {"text": "ciao", "engine": "faster-whisper"}
    assert faster_whisper.calls == [{"device": "cpu", "compute_type": "int8", "local_files_only": True}]


def test_faster_whisper_downloads_the_model_only_when_it_is_missing(audio, faster_whisper):
    faster_whisper.cached = False
    assert transcribe_audio_file(audio, language="it")["text"] == "ciao"
    assert [call.get("local_files_only") for call in faster_whisper.calls] == [True, None]


def test_the_guides_say_when_dictation_connects():
    """Minore 3: only to download a missing model; with the model on disk, nothing."""
    root = Path(__file__).resolve().parents[1] / "docs"
    italian = " ".join((root / "it" / "PERMESSI_E_SICUREZZA.md").read_text(encoding="utf-8").split())
    english = " ".join((root / "en" / "PERMISSIONS_AND_SECURITY.md").read_text(encoding="utf-8").split())
    assert "Quando il modello è già sul computer, la dettatura non si collega a nessuno" in italian
    assert "When the model is already on the computer, dictation connects to no one" in english
    for path in (root / "it" / "GUIDA_UTENTE.md", root / "en" / "USER_GUIDE.md"):
        assert "distil" in path.read_text(encoding="utf-8"), path.name


# --- terza revisione: minori 1 e 2 ----------------------------------------------------

def _fake_whisper_cli(tmp_path: Path, monkeypatch, script: str) -> None:
    """A real executable ``whisper-cli`` on PATH that runs ``script`` (sh) and nothing else."""
    folder = tmp_path / "fakebin"
    folder.mkdir()
    binary = folder / "whisper-cli"
    binary.write_text("#!/bin/sh\n" + script + "\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))


@pytest.mark.parametrize(("script", "expected"), [
    # whisper.cpp cannot load the file named in KIRA_WHISPER_MODEL
    ("echo 'whisper_model_load: invalid model data (bad magic)' >&2\n"
     "echo 'error: failed to initialize whisper context' >&2\nexit 3", "model_failed"),
    ("echo 'whisper_init_from_file_with_params_no_state: failed to load model' >&2\nexit 3", "model_failed"),
    # the recording, not the model (the reviewer's case, and the exit 0 of some versions)
    ("echo \"error: failed to read audio file 'voice.wav'\" >&2\nexit 2", "audio_failed"),
    ("echo \"error: failed to read audio file 'voice.wav'\" >&2\nexit 0", "audio_failed"),
    ("echo \"error: failed to open 'voice.wav' as WAV file\" >&2\nexit 2", "audio_failed"),
    ("echo \"error: input file not found 'voice.wav'\" >&2\nexit 2", "audio_failed"),
    # memory or anything else: neither the model nor the recording is blamed
    ("echo 'ggml_backend_cpu_buffer_type_alloc_buffer: failed to allocate buffer' >&2\n"
     "echo 'error: failed to initialize whisper context' >&2\nexit 3", "engine_error"),
    ("kill -9 $$", "engine_error"),
    ("echo 'something unexpected' >&2\nexit 1", "engine_error"),
    # it ran and wrote nothing: the old «speak closer»
    ("exit 0", "engine_failed"),
])
def test_a_whisper_cpp_error_blames_the_model_only_when_it_says_so(audio, whisper_model, tmp_path, monkeypatch,
                                                                     script, expected):
    """Terza revisione, minore 1: a broken recording or a stop for memory is not «check the model»."""
    _fake_whisper_cli(tmp_path, monkeypatch, script)
    assert ambient.detect_local_whisper("it") == ("whisper-cli", str(tmp_path / "fakebin" / "whisper-cli"))
    with pytest.raises(VoiceError) as raised:
        transcribe_audio_file(audio, language="it")
    assert raised.value.code == expected


def test_the_audio_and_engine_errors_do_not_speak_of_the_model(workspace):
    from PySide6.QtQml import QQmlEngine

    from kira.ui.i18n import Localization

    engine = QQmlEngine()
    localization = Localization(workspace, engine, engine)
    try:
        for language, model_word, nobody in (("it", "modell", "nessuno"), ("en", "model", "anyone")):
            localization.setLanguage(language)
            texts = {code: workspace.ambient._voice_error_text(VoiceError(code))
                     for code in ("model_failed", "audio_failed", "engine_error")}
            assert "KIRA_WHISPER_MODEL" in texts["model_failed"], texts
            for code in ("audio_failed", "engine_error"):
                assert model_word not in texts[code].lower(), texts[code]
                assert nobody in texts[code], texts[code]
            assert len(set(texts.values())) == 3
            assert ("trascrizione" in texts["engine_error"]) is (language == "it")
    finally:
        localization.setLanguage("it")
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("error", [
    RuntimeError("CTranslate2: requested int8 compute type, but the target device does not support it"),
    MemoryError(),
    OSError("model.bin: cannot read"),
    TypeError("__init__() got an unexpected keyword argument 'local_files_only'"),
])
def test_faster_whisper_does_not_go_online_when_the_model_fails_for_another_reason(audio, faster_whisper,
                                                                                   monkeypatch, error):
    """Terza revisione, minore 2: online only for a model not on the computer yet."""
    def failing(self, name, **kwargs):
        type(self).calls.append(dict(kwargs))
        raise error

    monkeypatch.setattr(faster_whisper, "__init__", failing)
    with pytest.raises(VoiceError) as raised:
        transcribe_audio_file(audio, language="it")
    # one try, with the model on disk only: no second try that could reach Hugging Face
    assert faster_whisper.calls == [{"device": "cpu", "compute_type": "int8", "local_files_only": True}]
    assert raised.value.code == "engine_error"


def test_faster_whisper_goes_online_for_the_missing_model_of_huggingface_hub(audio, faster_whisper, monkeypatch):
    """The error of huggingface_hub for a model not in the cache is a FileNotFoundError."""
    class LocalEntryNotFoundError(FileNotFoundError, ValueError):
        pass

    real_init = faster_whisper.__init__

    def init(self, name, **kwargs):
        if kwargs.get("local_files_only"):
            type(self).calls.append(dict(kwargs))
            raise LocalEntryNotFoundError("Cannot find an appropriate cached snapshot folder")
        real_init(self, name, **kwargs)

    monkeypatch.setattr(faster_whisper, "__init__", init)
    assert transcribe_audio_file(audio, language="it")["text"] == "ciao"
    assert [call.get("local_files_only") for call in faster_whisper.calls] == [True, None]


def test_the_guides_say_a_failing_model_on_disk_does_not_go_online():
    root = Path(__file__).resolve().parents[1] / "docs"
    italian = " ".join((root / "it" / "PERMESSI_E_SICUREZZA.md").read_text(encoding="utf-8").split())
    english = " ".join((root / "en" / "PERMISSIONS_AND_SECURITY.md").read_text(encoding="utf-8").split())
    assert "se il modello sul computer non si carica, la dettatura si ferma senza collegarsi" in italian
    assert "if the model on the computer does not load, dictation stops without connecting" in english
