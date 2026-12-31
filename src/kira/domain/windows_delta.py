"""Rebuild one Windows installer without modifying or executing installed files.

The signed release index authenticates both the XZ file and, in its name, the
SHA-256 of the entire resulting PE. A record is a length, a UTF-8 path length,
then either that path or literal bytes. Paths are read-only and relative to the
installed runtime or tools. The output is always a single private file.
"""
from __future__ import annotations

import hashlib
import lzma
import os
import re
import stat
import struct
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

MAGIC = b"KiraDelta1\0"
RECORD = struct.Struct("<IH")
MAX_IMAGE = 768 * 1024 * 1024
MAX_PATCH = 128 * 1024 * 1024
MAX_RECORDS = 32768
MAX_PATH = 512
# The v1 publisher writes a single XZ stream with preset 4. A bound on the
# reconstructed file alone would not limit the XZ dictionary allocation.
MAX_DECODER_MEMORY = 64 * 1024 * 1024
_CHUNK = 1024 * 1024


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def prefix(edition: str, version: str, root: Path) -> str:
    lock = root / "requirements.lock.txt"
    info = lock.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
        raise ValueError("Missing or invalid package lock")
    with lock.open("rb") as stream:
        raw = stream.read(info.st_size + 1)
    if len(raw) != info.st_size:
        raise ValueError("Package lock changed")
    key = hashlib.sha256(raw).hexdigest()[:24]
    return f"kira-{edition}_{version}_windows_amd64_v1_{key}_"


def source(root: Path, relative: str) -> Path:
    parts = relative.split("/")
    if len(relative) > MAX_PATH or len(parts) < 2 or parts[0] not in ("runtime", "tools"):
        raise ValueError("Invalid source folder")
    path = root
    for part in parts:
        if (not re.fullmatch(r"[a-zA-Z0-9_+.@ -]+", part) or part.endswith((".", " "))
                or re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])", part.split(".")[0])):
            raise ValueError("Invalid source component")
        path = path / part
        info = path.lstat()
        if _linked(info):
            raise ValueError("Linked source")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Not a regular source")
    return path


class _Recipe:
    """Read bounded slices of the authenticated recipe without extracting it."""

    def __init__(self, stream: BinaryIO):
        self.stream = stream
        self.decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=MAX_DECODER_MEMORY)

    def read(self, size: int) -> bytes:
        result = b""
        while len(result) < size:
            if self.decoder.eof:
                if self.decoder.unused_data or self.stream.read(1):
                    raise ValueError("Trailing update data")
                break
            block = b""
            if self.decoder.needs_input:
                block = self.stream.read(128 * 1024)
                if not block:
                    raise ValueError("Truncated update data")
            result += self.decoder.decompress(block, max_length=size - len(result))
        return result


def _copy(reader: BinaryIO | _Recipe, writer: BinaryIO, count: int) -> None:
    while count:
        block = reader.read(min(count, _CHUNK))
        if not block:
            raise ValueError("Truncated update")
        writer.write(block)
        count -= len(block)


def _assemble(data: _Recipe, root: Path, output: BinaryIO) -> None:
    total = 0
    for _ in range(MAX_RECORDS):
        header = data.read(RECORD.size)
        if len(header) != RECORD.size:
            raise ValueError("Missing record")
        length, size = RECORD.unpack(header)
        if not length:
            if size or not total or data.read(1):
                raise ValueError("Invalid end record")
            return
        total += length
        if total > MAX_IMAGE or size > MAX_PATH:
            raise ValueError("Update exceeds limits")
        if size:
            relative = data.read(size)
            if len(relative) != size:
                raise ValueError("Truncated reference")
            path = source(root, relative.decode("utf-8"))
            with path.open("rb") as local:
                # The last lstat already checked the path. Check size and type
                # on the opened file instead of resolving that path twice more.
                info = os.fstat(local.fileno())
                if info.st_size != length or not stat.S_ISREG(info.st_mode):
                    raise ValueError("Local file changed")
                _copy(local, output, length)
        else:
            _copy(data, output, length)
    raise ValueError("Too many records")


def _digest(path: Path) -> str:
    with path.open("rb") as candidate:
        return hashlib.file_digest(candidate, "sha256").hexdigest()


def rebuild(patch: Path, root: Path, destination: Path, patch_digest: str, image_digest: str,
            *, verify_image: Callable[[Path], str] = _digest) -> None:
    """Authenticate before parsing and verify the resulting on-disk image.

    The client can do its regular full-file hash and PE identity check in
    verify_image. It must return the digest read from the finished file.
    """
    info = patch.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError("Not a regular update file")
    with patch.open("rb") as raw:
        info = os.fstat(raw.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PATCH
                or hashlib.file_digest(raw, "sha256").hexdigest() != patch_digest):
            raise ValueError("Unexpected update data")
        raw.seek(0)
        data = _Recipe(raw)
        if data.read(len(MAGIC)) != MAGIC:
            raise ValueError("Unknown format")
        # As for ordinary downloads, never overwrite a file and never grant
        # broader permissions than the current user needs.
        output = open(destination, "xb", opener=lambda path, flags: os.open(path, flags, 0o600))
        try:
            with output:
                _assemble(data, root, output)
            if verify_image(destination) != image_digest:
                raise ValueError("Reconstructed installer does not match release")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
