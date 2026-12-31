"""Audio produced by a voice model: one file, kept like a generated picture.

The file keeps the bytes the service delivered, including any provenance marking. It is
written into the project (``generated_audio/``) when the turn may modify the project,
otherwise next to the run's private records. Nothing is ever overwritten.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from kira.service import openai_media
from kira.domain.audio_files import MAX_AUDIO_BYTES, audio_type, wav_seconds
from kira.domain.contracts import Json, KiraError, WRITE_PERMISSIONS
from kira.service.generated_images import BACKENDS, _write_new

if TYPE_CHECKING:
    from kira.service.server import Service

FOLDER = "generated_audio"


class GeneratedAudio:
    def __init__(self, service: Service) -> None:
        self.service = service

    def attach(self, session: Json, project: Json, run_id: str, mode: str, options: Json) -> Json:
        if session["backend"] not in BACKENDS and openai_media.kind(session) != "audio":
            return options
        options = dict(options)
        writable = mode == "execute" and project.get("permission") in WRITE_PERMISSIONS
        positions = itertools.count(1)

        async def save(data: bytes, declared: str, tool_id: str) -> Json:
            record = await asyncio.to_thread(self._write, project, run_id, data, writable, next(positions))
            if record["in_project"]:
                await self.service.emit(run_id, "artifact.created", {
                    "path": record["path"], "kind": "file", "sha256": record["sha256"],
                    "tool_id": tool_id, "source": session["backend"]})
            return record

        options["save_generated_audio"] = save
        return options

    def _write(self, project: Json, run_id: str, data: bytes, writable: bool, position: int) -> Json:
        if not isinstance(data, bytes) or not 0 < len(data) <= MAX_AUDIO_BYTES:
            raise KiraError("OUTPUT_LIMIT", "The generated audio is empty or exceeds 64 MiB")
        kind = audio_type(data)
        if kind is None:
            raise KiraError("INVALID_ATTACHMENT", "The generated content is not a supported audio file")
        extension, media_type = kind
        stem = "kira-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        destination: Path | None = None
        if writable:
            try:
                destination = self._project_file(Path(project["root"]), stem, extension, data)
            except (OSError, ValueError):
                destination = None
        in_project = destination is not None
        if destination is None:
            try:
                destination = self._private_file(run_id, f"audio-{position}", extension, data)
            except OSError as exc:
                raise KiraError("UNSAFE_PATH", "The generated audio could not be saved privately") from exc
        record: Json = {"path": str(destination), "name": destination.name, "in_project": in_project,
                        "mime": media_type, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        seconds = wav_seconds(data) if extension == "wav" else 0.0
        if seconds:
            record["seconds"] = round(seconds, 3)
        return record

    @staticmethod
    def _project_file(root: Path, stem: str, extension: str, data: bytes) -> Path:
        root = root.resolve(strict=True)
        directory = root / FOLDER
        if directory.is_symlink():
            raise ValueError("The generated audio folder is a symlink")
        directory.mkdir(exist_ok=True)
        resolved = directory.resolve(strict=True)
        resolved.relative_to(root)
        return _write_new(resolved, stem, extension, data, 0o644)

    def _private_file(self, run_id: str, stem: str, extension: str, data: bytes) -> Path:
        directory = self.service.paths.artifacts / run_id
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink():
            raise OSError("Artifact directory must not be a symlink")
        return _write_new(directory, stem, extension, data, 0o600)
