"""Ambient AI domain: Active Window & Selection inspection, Audio capture & local Whisper STT."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from kira.domain.contracts import Json

MAX_SELECTION_CHARS = 12_000


def _helper_environment() -> dict[str, str]:
    """Local selection and speech helpers do not need the OpenAI API credential."""
    return {key: value for key, value in os.environ.items() if key.upper() != "OPENAI_API_KEY"}


def _run_quick(cmd: list[str], timeout: float = 0.35) -> str:
    """Run a fast local inspection helper without blocking the UI or raising."""
    try:
        proc = subprocess.run(
            cmd,
            env=_helper_environment(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def read_os_primary_selection() -> str:
    """Read highlighted text from Linux X11/Wayland primary selection via CLI tools if available."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return ""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        out = _run_quick(["wl-paste", "--primary", "--no-newline"], timeout=0.25)
        if out:
            return out[:MAX_SELECTION_CHARS]
    if shutil.which("xclip"):
        out = _run_quick(["xclip", "-o", "-selection", "primary"], timeout=0.25)
        if out:
            return out[:MAX_SELECTION_CHARS]
    if shutil.which("xsel"):
        out = _run_quick(["xsel", "-ob"], timeout=0.25)
        if out:
            return out[:MAX_SELECTION_CHARS]
    return ""


def inspect_active_window() -> dict[str, str]:
    """Inspect the currently focused desktop window (X11 / Wayland / KDE Plasma)."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return {"app_name": "", "window_title": "", "wm_class": ""}

    window_title = ""
    wm_class = ""

    # 1. Try kdotool on KDE Plasma Wayland/X11
    if shutil.which("kdotool"):
        win_id = _run_quick(["kdotool", "getactivewindow"], timeout=0.25)
        if win_id:
            window_title = _run_quick(["kdotool", "getwindowname", win_id], timeout=0.25)
            wm_class = _run_quick(["kdotool", "getwindowclassname", win_id], timeout=0.25)

    # 2. Try xdotool + xprop on X11 / XWayland
    if not window_title and shutil.which("xdotool"):
        win_id = _run_quick(["xdotool", "getactivewindow"], timeout=0.25)
        if win_id:
            window_title = _run_quick(["xdotool", "getwindowname", win_id], timeout=0.25)
            if shutil.which("xprop"):
                raw_class = _run_quick(["xprop", "-id", win_id, "WM_CLASS"], timeout=0.25)
                if "=" in raw_class:
                    parts = [p.strip().strip('"') for p in raw_class.split("=", 1)[1].split(",")]
                    wm_class = parts[-1] if parts else ""

    app_name = wm_class or ""
    if not app_name and " — " in window_title:
        app_name = window_title.rsplit(" — ", 1)[-1].strip()
    elif not app_name and " - " in window_title:
        app_name = window_title.rsplit(" - ", 1)[-1].strip()

    return {
        "app_name": app_name[:120],
        "window_title": window_title[:300],
        "wm_class": wm_class[:120],
    }


def build_ambient_context(
    *,
    app_name: str = "",
    window_title: str = "",
    selection: str = "",
) -> Json:
    """Format active window metadata and selected text into an inspectable chip model."""
    clean_app = (app_name or "").strip()
    clean_title = (window_title or "").strip()
    clean_sel = (selection or "").strip()[:MAX_SELECTION_CHARS]

    # Ignore Kira's own window title if no external selection is provided
    if clean_title.startswith("Kira Desktop") or clean_app.lower() in {"kira", "kira-desktop", "python3"}:
        if not clean_sel:
            clean_app = ""
            clean_title = ""

    lines = [line for line in clean_sel.splitlines() if line.strip()] if clean_sel else []
    line_count = len(lines)
    char_count = len(clean_sel)
    has_context = bool(clean_sel or clean_title or clean_app)

    if not has_context:
        return {
            "has_context": False,
            "app_name": "",
            "window_title": "",
            "selection": "",
            "selection_lines": 0,
            "selection_chars": 0,
            "chip_label": "",
            "preview": "",
            "formatted_block": "",
        }

    source_label = clean_app or clean_title or "Selezione"
    if clean_app and clean_title and clean_app.lower() not in clean_title.lower():
        source_label = f"{clean_app} · {clean_title[:45]}"
    elif clean_title:
        source_label = clean_title[:55]

    if clean_sel:
        if line_count > 1:
            chip_label = f"{source_label} · {line_count} righe selezionate"
        else:
            chip_label = f"{source_label} · {char_count} caratteri selezionati"
    else:
        chip_label = f"Finestra: {source_label}"

    preview = clean_sel[:280].replace("\n", " ↵ ") if clean_sel else clean_title

    header_parts = []
    if clean_app:
        header_parts.append(f"Applicazione: {clean_app}")
    if clean_title:
        header_parts.append(f"Finestra: {clean_title}")
    header_str = " | ".join(header_parts) if header_parts else "Selezione attiva del sistema"

    if clean_sel:
        formatted_block = (
            f"[Contesto Finestra Attiva — {header_str}]\n"
            f"```\n{clean_sel}\n```"
        )
    else:
        formatted_block = f"[Contesto Finestra Attiva — {header_str}]"

    return {
        "has_context": True,
        "app_name": clean_app,
        "window_title": clean_title,
        "selection": clean_sel,
        "selection_lines": line_count,
        "selection_chars": char_count,
        "chip_label": chip_label,
        "preview": preview,
        "formatted_block": formatted_block,
    }


def format_prompt_with_ambient_context(prompt: str, context: Json | None) -> str:
    """Attach the captured ambient context block to the user prompt when present."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return ""
    if not isinstance(context, dict) or not context.get("has_context"):
        return clean_prompt
    block = str(context.get("formatted_block") or "").strip()
    if not block:
        return clean_prompt
    return f"{block}\n\n{clean_prompt}"


class VoiceError(ValueError):
    """Why dictation could not produce text; ``code`` is translated by the window.

    Codes: ``too_short`` (empty or too short a recording), ``no_engine`` (no
    transcription engine on this computer), ``engine_failed`` (the engine ran and
    gave no text), ``model_failed`` (whisper.cpp could not load the file in
    KIRA_WHISPER_MODEL), ``audio_failed`` (the engine could not read the recording),
    ``engine_error`` (the engine stopped with another error, for example memory).
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def detect_audio_recorder() -> tuple[str, list[str]] | None:
    """Return (backend_name, command_prefix_without_output_path) for native 16kHz mono WAV capture.

    Only the Linux sound servers are supported: on Windows (and macOS) there is no
    recorder Kira knows how to drive, so dictation is not offered there.
    """
    if not sys.platform.startswith("linux"):
        return None
    if shutil.which("pw-record"):
        return ("pw-record", ["pw-record", "--rate=16000", "--channels=1", "--format=s16"])
    if shutil.which("parecord"):
        return ("parecord", ["parecord", "--rate=16000", "--channels=1", "--format=s16le", "--file-format=wav"])
    if shutil.which("arecord"):
        return ("arecord", ["arecord", "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "wav"])
    if shutil.which("ffmpeg"):
        return (
            "ffmpeg",
            ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "pulse", "-i", "default", "-ac", "1", "-ar", "16000"],
        )
    return None


# whisper.cpp has no model of its own: Kira uses it only with the model file named here.
WHISPER_MODEL_ENV = "KIRA_WHISPER_MODEL"
# English-only models ignore «-l» and always write English: «.en» in the name, and the
# distil models (distil-large-v3, distil-medium.en, …).
_ENGLISH_ONLY_MODEL = re.compile(r"\.en(?:[-_.]|$)|distil", re.IGNORECASE)
# The smallest whisper.cpp models (tiny, quantized) weigh about 30 MB: a file under 1 MiB
# is an empty file or something else.
_WHISPER_MODEL_MIN_BYTES = 1 << 20
# What whisper-cli writes on stderr when it stops: memory first (a failed allocation can
# also stop the model load), then the model, then the recording.
_WHISPER_CPP_MEMORY_ERROR = re.compile(r"failed to allocate|out of memory|bad_alloc", re.IGNORECASE)
_WHISPER_CPP_MODEL_ERROR = re.compile(
    r"failed to (?:initialize whisper context|load model)|invalid model|bad magic", re.IGNORECASE)
_WHISPER_CPP_AUDIO_ERROR = re.compile(
    r"failed to (?:read|open|decode)[^\n]*(?:audio|wav)|input file not found|no input files", re.IGNORECASE)


def whisper_cpp_model_issue(language: str = "") -> str:
    """Why the model in ``KIRA_WHISPER_MODEL`` cannot be used in ``language``, or "".

    "" (no variable, or a usable model), "missing" (no file there), "unreadable" (Kira
    cannot read it, or it is too small to be a model), "english_only" (an English-only
    model with another interface language).
    """
    raw = os.environ.get(WHISPER_MODEL_ENV, "").strip()
    if not raw:
        return ""
    path = Path(raw).expanduser()
    try:
        if not path.is_file():
            return "missing"
        if path.stat().st_size < _WHISPER_MODEL_MIN_BYTES:
            return "unreadable"
        with path.open("rb") as handle:
            handle.read(4)
    except OSError:
        return "unreadable"
    if _ENGLISH_ONLY_MODEL.search(path.name) and not (language or "").strip().lower().startswith("en"):
        return "english_only"
    return ""


def whisper_cpp_model(language: str = "") -> Path | None:
    """The whisper.cpp model file from ``KIRA_WHISPER_MODEL``, if it suits ``language``.

    Without it ``whisper-cli`` looks for ``models/ggml-base.en.bin`` next to the current
    folder and dictation would never return text. A file Kira cannot read does not count,
    and an English-only model counts only for an English interface.
    """
    raw = os.environ.get(WHISPER_MODEL_ENV, "").strip()
    if not raw or whisper_cpp_model_issue(language):
        return None
    return Path(raw).expanduser()


def _whisper_cpp_binary() -> tuple[str, str] | None:
    for binary in ("whisper-cli", "whisper-cpp"):
        resolved = shutil.which(binary)
        if resolved:
            return (binary, resolved)
    return None


def detect_local_whisper(language: str = "") -> tuple[str, str] | None:
    """Detect a local Whisper engine that can transcribe ``language``.

    whisper.cpp (`whisper-cli`, `whisper-cpp`) counts only with a model from
    ``KIRA_WHISPER_MODEL``; then the Whisper program (`whisper`) and `faster_whisper`.
    """
    if whisper_cpp_model(language) is not None:
        found = _whisper_cpp_binary()
        if found is not None:
            return found
    resolved = shutil.which("whisper")
    if resolved:
        return ("whisper", resolved)
    try:
        import importlib.util

        if importlib.util.find_spec("faster_whisper") is not None:
            return ("faster_whisper", "python:faster_whisper")
    except Exception:
        pass
    return None


def probe_voice_capabilities(language: str = "") -> Json:
    """Whether dictation works on this computer, in ``language``: a recorder and a local engine.

    Nothing is sent over the network: without a local engine there is no dictation.
    """
    rec = detect_audio_recorder()
    local_stt = detect_local_whisper(language)
    missing = [part for part, found in (("recorder", rec), ("engine", local_stt)) if found is None]
    # With whisper.cpp installed and the variable set, the hint speaks of the model.
    model_issue = whisper_cpp_model_issue(language) if local_stt is None and _whisper_cpp_binary() else ""
    return {
        "audio_recorder": rec[0] if rec else None,
        "local_stt": local_stt[0] if local_stt else None,
        "available": not missing,
        "missing": missing,
        "platform_supported": sys.platform.startswith("linux"),
        "whisper_model_issue": model_issue,
    }


def _whisper_cpp_failure(proc: subprocess.CompletedProcess[str]) -> str:
    """The VoiceError code for a whisper-cli run that gave no text, or "" (no error seen).

    Only a message about the model blames the model; a stop by a signal (for example the
    system out of memory) or an unknown error is ``engine_error``.
    """
    stderr = getattr(proc, "stderr", None)
    stderr = stderr if isinstance(stderr, str) else ""
    if _WHISPER_CPP_MEMORY_ERROR.search(stderr):
        return "engine_error"
    if _WHISPER_CPP_MODEL_ERROR.search(stderr):
        return "model_failed"
    if _WHISPER_CPP_AUDIO_ERROR.search(stderr):
        return "audio_failed"
    return "engine_error" if proc.returncode != 0 else ""


def transcribe_audio_file(wav_path: Path, *, language: str = "it") -> Json:
    """Transcribe with the local Whisper engine, in ``language`` (the interface language).

    The audio never leaves the computer; without a local engine VoiceError("no_engine").
    """
    if not wav_path.is_file() or wav_path.stat().st_size < 100:
        raise VoiceError("too_short")
    code = (language or "").strip().lower()[:2] or "auto"

    local = detect_local_whisper(code)
    if local is None:
        raise VoiceError("no_engine")
    kind, binary = local
    if kind == "faster_whisper":
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]

            # With the model already in the cache, no request to Hugging Face (not even to
            # check for a newer revision). Online only when the model is not on the computer
            # yet: huggingface_hub then says LocalEntryNotFoundError, a FileNotFoundError.
            # Any other error (memory, CTranslate2, a broken cache, a library too old for
            # local_files_only) stops here, without going online.
            try:
                wmodel = WhisperModel("base", device="cpu", compute_type="int8", local_files_only=True)
            except FileNotFoundError:
                wmodel = WhisperModel("base", device="cpu", compute_type="int8")
            segments, _ = wmodel.transcribe(str(wav_path), language=None if code == "auto" else code)
            text = " ".join(seg.text.strip() for seg in segments).strip()
        except Exception:
            raise VoiceError("engine_error") from None
        if text:
            return {"text": text, "engine": "faster-whisper"}
    elif kind in {"whisper-cli", "whisper-cpp"}:
        model = whisper_cpp_model(code)
        if model is None:  # the model went away after the check
            raise VoiceError("no_engine")
        proc: subprocess.CompletedProcess[str] | None = None
        try:
            proc = subprocess.run(
                [binary, "-m", str(model), "-f", str(wav_path), "-l", code, "-nt"],
                env=_helper_environment(),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return {"text": proc.stdout.strip(), "engine": kind}
        except Exception:
            pass
        if proc is not None:
            failure = _whisper_cpp_failure(proc)
            if failure:
                raise VoiceError(failure)
    elif kind == "whisper":
        try:
            out_dir = wav_path.parent
            command = [binary, str(wav_path), "--model", "base", "--output_format", "txt",
                       "--output_dir", str(out_dir)]
            if code != "auto":
                command += ["--language", code]
            proc = subprocess.run(command, env=_helper_environment(), capture_output=True, text=True, timeout=45, check=False)
            txt_file = wav_path.with_suffix(".txt")
            if proc.returncode == 0 and txt_file.is_file():
                text = txt_file.read_text(encoding="utf-8", errors="ignore").strip()
                txt_file.unlink(missing_ok=True)
                if text:
                    return {"text": text, "engine": "whisper"}
        except Exception:
            pass
    raise VoiceError("engine_failed")
