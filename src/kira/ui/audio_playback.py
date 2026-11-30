"""Play the audio a voice model produced, without any audio library.

Kira Desktop ships Qt without its multimedia modules (they would almost double the
package), so playback uses what the system already has:

- Windows: ``winsound`` from the Python standard library (WAV files);
- Linux: the first of ``pw-play`` (PipeWire), ``paplay`` (PulseAudio) or ``aplay``
  (ALSA), the same family of programs that dictation uses to record;
- macOS: ``afplay``.

None of them can pause. Pause stops playback and remembers the position; play resumes
from there by playing a private copy of the rest of the file (WAV frames are cut with
the standard ``wave`` module). One clip plays at a time.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from kira.domain.audio_files import wav_seconds, wav_tail
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]
AUDIO_SUFFIXES = frozenset({".wav", ".mp3"})
#: Program and arguments, before the file path, in order of preference.
LINUX_PLAYERS: tuple[tuple[str, ...], ...] = (("pw-play",), ("paplay",), ("aplay", "-q"))
TICK_MS = 200


def detect_player() -> tuple[str, ...] | None:
    """The command that plays a WAV file on this computer; ("winsound",) on Windows."""
    if sys.platform == "win32":
        return ("winsound",)
    if sys.platform == "darwin":
        return ("afplay",) if shutil.which("afplay") else None
    for command in LINUX_PLAYERS:
        if shutil.which(command[0]):
            return command
    return None


def _winsound() -> Any:
    """Python's own Windows sound module (only on Windows)."""
    return importlib.import_module("winsound")


class AudioPlayback(QObject):
    changed = Signal()

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self._player: tuple[str, ...] | None | bool = False  # False: not looked up yet
        self._process: subprocess.Popen[bytes] | None = None
        self._path = ""
        self._duration = 0.0
        self._offset = 0.0          # where the current or paused playback started, in seconds
        self._started = 0.0         # monotonic time when the current playback started
        self._playing = False
        self._error = ""
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ state for QML
    @qt_property(str, notify=changed)
    def currentPath(self) -> str:
        return self._path

    @qt_property(bool, notify=changed)
    def playing(self) -> bool:
        return self._playing

    @qt_property(float, notify=changed)
    def position(self) -> float:
        if self._playing:
            return min(self._duration, self._offset + time.monotonic() - self._started)
        return self._offset

    @qt_property(float, notify=changed)
    def duration(self) -> float:
        return self._duration

    @qt_property(str, notify=changed)
    def error(self) -> str:
        return self._error

    # ------------------------------------------------------------------ files
    def _roots(self) -> list[Path]:
        project = getattr(self.workspace, "_project", {})
        roots = [self.workspace.paths.artifacts]
        if isinstance(project, dict) and project.get("root"):
            roots.append(Path(str(project["root"])))
        return roots

    def validated(self, audio: Json) -> Path:
        """The recorded file, only where Kira saves audio and only as an audio file."""
        raw = str(audio.get("path") or "") if isinstance(audio, dict) else ""
        with contextlib.suppress(OSError, ValueError):
            file = Path(raw)
            if raw and file.is_absolute() and not file.is_symlink() and file.suffix.casefold() in AUDIO_SUFFIXES:
                resolved = file.resolve(strict=True)
                if resolved.is_file() and any(resolved.is_relative_to(root.resolve()) for root in self._roots()):
                    return resolved
        raise ValueError(tr("L'audio non è più disponibile su questo computer."))

    # ------------------------------------------------------------------ playback
    def _command(self) -> tuple[str, ...] | None:
        if self._player is False:
            self._player = detect_player()
        return self._player if isinstance(self._player, tuple) else None

    def _private_copy(self) -> Path:
        directory = self.workspace.paths.runtime / "audio-playback"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.is_symlink():
            raise OSError("playback directory must not be a symlink")
        return directory / "resume.wav"

    def _start(self, file: Path) -> None:
        command = self._command()
        if command is None:
            raise RuntimeError(tr("Nessun programma audio trovato: installa PipeWire (pw-play), PulseAudio "
                                  "(paplay) o alsa-utils (aplay), oppure salva il file e aprilo con un altro "
                                  "lettore."))
        if command == ("winsound",):
            winsound = _winsound()
            winsound.PlaySound(str(file), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return
        self._process = subprocess.Popen(
            [*command, str(file)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)

    def _halt(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=1.0)
            if process.poll() is None:
                process.kill()
        if self._command() == ("winsound",):
            with contextlib.suppress(Exception):
                _winsound().PlaySound(None, 0)

    @Slot("QVariantMap")
    def toggle(self, audio: Json) -> None:
        """Play the clip, pause it if it is playing, resume it where it was paused."""
        path = str(audio.get("path") or "") if isinstance(audio, dict) else ""
        if self._playing and path == self._path:
            self.pause()
            return
        self.play(audio)

    @Slot("QVariantMap")
    def play(self, audio: Json) -> None:
        self._error = ""
        try:
            file = self.validated(audio)
            if file.suffix.casefold() != ".wav":
                # MP3 is never decoded here: the system player opens it.
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(file)))
                self.changed.emit()
                return
            resume = str(file) == self._path and 0 < self._offset < self._duration - 0.2
            self._halt()
            if str(file) != self._path:
                self._path, self._offset = str(file), 0.0
                self._duration = wav_seconds(file) or float(audio.get("seconds") or 0.0)
            if not resume:
                self._offset = 0.0
            source = file
            if self._offset > 0:
                wav_tail(file, self._offset, self._private_copy())
                source = self._private_copy()
            self._start(source)
        except (OSError, ValueError, RuntimeError) as error:
            self._playing = False
            self._timer.stop()
            self._error = str(error) or tr("Riproduzione non riuscita.")
            self.workspace._problem(self._error)
            self.changed.emit()
            return
        self._started = time.monotonic()
        self._playing = True
        self._timer.start()
        self.changed.emit()

    @Slot()
    def pause(self) -> None:
        if not self._playing:
            return
        self._offset = self.position
        self._playing = False
        self._timer.stop()
        self._halt()
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        self._halt()
        self._playing = False
        self._offset = 0.0
        self._timer.stop()
        self.changed.emit()

    @Slot()
    def _tick(self) -> None:
        finished = self.position >= self._duration > 0
        if self._process is not None and self._process.poll() is not None:
            finished = True
            if self._process.returncode not in (0, None) and time.monotonic() - self._started < 1.0:
                self._error = tr("Il programma audio non è riuscito a riprodurre il file.")
                self.workspace._problem(self._error)
        if finished:
            self._process = None
            self._playing = False
            self._offset = 0.0
            self._timer.stop()
        self.changed.emit()

    # ------------------------------------------------------------------ files for the user
    @Slot("QVariantMap", str)
    def saveAs(self, audio: Json, url: str) -> None:
        """Copy the clip to a place the user chose; the original stays where Kira saved it."""
        destination = QUrl(url)
        if not destination.isLocalFile():
            self.workspace._problem(tr("Scegli un file locale in cui salvare l'audio."))
            return
        target = Path(destination.toLocalFile())

        def copy() -> str:
            source = self.validated(audio)
            if target.suffix.casefold() != source.suffix.casefold():
                final = target.with_name(target.name + source.suffix)
            else:
                final = target
            shutil.copyfile(source, final)
            return str(final)

        self.workspace._background(copy, lambda saved: self.workspace._problem(
            tr("Audio salvato: {path}", path=saved)))

    @Slot("QVariantMap")
    def openFolder(self, audio: Json) -> None:
        """Show the folder that holds the saved clip."""
        def folder() -> str:
            return str(self.validated(audio).parent)

        def show(path: str) -> None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

        self.workspace._background(folder, show)

    @Slot(str, result=str)
    def suggestedName(self, path: str) -> str:
        return os.path.basename(path) if path else "kira-audio.wav"

    def close(self) -> None:
        self._timer.stop()
        self._halt()
