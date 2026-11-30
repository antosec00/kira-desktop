"""Audio files produced by a voice model: type check, duration and partial copies.

Only the standard library is used. A WAV file (PCM) is read with ``wave``; an MP3 file is
recognised by its header but never decoded.
"""

from __future__ import annotations

import contextlib
import io
import os
import wave
from pathlib import Path

#: Largest audio file Kira keeps from one request (a few minutes of 44.1 kHz stereo).
MAX_AUDIO_BYTES = 64 * 1024 * 1024
MEDIA_TYPES = {"wav": "audio/wav", "mp3": "audio/mpeg"}


def audio_type(data: bytes) -> tuple[str, str] | None:
    """The (extension, media type) proven by the bytes; a declared type alone is never trusted."""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav", MEDIA_TYPES["wav"]
    if data[:3] == b"ID3" or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3", MEDIA_TYPES["mp3"]
    return None


def wav_seconds(source: bytes | str | Path) -> float:
    """Duration of a PCM WAV file in seconds; 0 when it cannot be read as one."""
    stream: io.BytesIO | str = io.BytesIO(source) if isinstance(source, bytes) else str(source)
    try:
        with contextlib.closing(wave.open(stream, "rb")) as reader:
            rate = reader.getframerate()
            return reader.getnframes() / rate if rate > 0 else 0.0
    except (wave.Error, EOFError, OSError, ValueError):
        return 0.0


def wav_tail(source: Path, start_seconds: float, destination: Path) -> float:
    """Write the part of `source` from `start_seconds` to a new private WAV file.

    Returns the duration written. Used to resume playback where it was paused, with
    players that can only start a file from the beginning.
    """
    with contextlib.closing(wave.open(str(source), "rb")) as reader:
        params = reader.getparams()
        rate = params.framerate
        if rate <= 0:
            raise ValueError("invalid sample rate")
        first = min(params.nframes, max(0, int(start_seconds * rate)))
        reader.setpos(first)
        frames = reader.readframes(params.nframes - first)
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as stream, contextlib.closing(wave.open(stream, "wb")) as writer:
        writer.setnchannels(params.nchannels)
        writer.setsampwidth(params.sampwidth)
        writer.setframerate(rate)
        writer.writeframes(frames)
    return (params.nframes - first) / rate
