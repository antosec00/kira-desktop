"""Rebuild one Windows installer without modifying or executing installed files.

The signed release index authenticates both the XZ file and, in its name, the
SHA-256 of the entire resulting PE. A record is a length, a UTF-8 path length,
then either that path or literal bytes. Paths are read-only and relative to the
installed runtime or tools. The output is always a single private file.
"""
from __future__ import annotations

import hashlib
import lzma
import re
import stat
import struct
from pathlib import Path
from typing import BinaryIO

MAGIC = b"KiraDelta1\0"
RECORD = struct.Struct("<IH")
MAX_IMAGE = 768 * 1024 * 1024
MAX_PATCH = 128 * 1024 * 1024
MAX_RECORDS = 32768
MAX_PATH = 512


def prefix(edition: str, version: str, root: Path) -> str:
    lock = root / "requirements.lock.txt"
    if not stat.S_ISREG(lock.lstat().st_mode) or lock.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Missing or invalid package lock")
    key = hashlib.sha256(lock.read_bytes()).hexdigest()[:24]
    return f"kira-{edition}_{version}_windows_amd64_v1_{key}_"


def source(root: Path, relative: str) -> Path:
    parts = relative.split("/")
    if len(parts) < 2 or parts[0] not in ("runtime", "tools"):
        raise ValueError("Invalid source folder")
    path = root
    for part in parts:
        if (not re.fullmatch(r"[a-zA-Z0-9_+.@ -]+", part) or part.endswith((".", " "))
                or re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])", part.split(".")[0])):
            raise ValueError("Invalid source component")
        path = path / part
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Linked source")
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("Not a regular source")
    return path


def _copy(reader: BinaryIO | lzma.LZMAFile, writer: BinaryIO, count: int) -> None:
    while count:
        block = reader.read(min(count, 1024 * 1024))
        if not block:
            raise ValueError("Truncated update")
        writer.write(block)
        count -= len(block)


def rebuild(patch: Path, root: Path, destination: Path, patch_digest: str, image_digest: str) -> None:
    """Authenticate before parsing, bound expansion and remove any failed output."""
    with patch.open("rb") as raw:
        if patch.stat().st_size > MAX_PATCH or hashlib.file_digest(raw, "sha256").hexdigest() != patch_digest:
            raise ValueError("Unexpected update data")
        raw.seek(0)
        with lzma.LZMAFile(raw, format=lzma.FORMAT_XZ) as data:
            if data.read(len(MAGIC)) != MAGIC:
                raise ValueError("Unknown format")
            output = destination.open("xb")
            try:
                with output:
                    total = 0
                    for _ in range(MAX_RECORDS):
                        header = data.read(RECORD.size)
                        if len(header) != RECORD.size:
                            raise ValueError("Missing record")
                        length, size = RECORD.unpack(header)
                        if not length:
                            if size or not total or data.read(1):
                                raise ValueError("Invalid end record")
                            break
                        total += length
                        if total > MAX_IMAGE or size > MAX_PATH:
                            raise ValueError("Update exceeds limits")
                        if size:
                            path = source(root, data.read(size).decode("utf-8"))
                            if path.stat().st_size != length:
                                raise ValueError("Local file changed")
                            with path.open("rb") as local:
                                _copy(local, output, length)
                        else:
                            _copy(data, output, length)
                    else:
                        raise ValueError("Too many records")
                with destination.open("rb") as candidate:
                    if hashlib.file_digest(candidate, "sha256").hexdigest() != image_digest:
                        raise ValueError("Reconstructed installer does not match release")
            except BaseException:
                destination.unlink(missing_ok=True)
                raise
