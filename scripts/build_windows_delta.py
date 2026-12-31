"""Generate optional Windows reconstruction files from the ordinary NSIS staging trees.

Run with PYTHONPATH=src python3 -m scripts.build_windows_delta build/release-assets.
This never replaces the standalone installer or its uninstaller.
"""
from __future__ import annotations

import hashlib
import lzma
import mmap
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from kira.domain import windows_delta as delta
from scripts import build_windows as build


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sources(stage: Path) -> dict[str, bytes]:
    result = {}
    for folder in ("runtime", "tools"):
        for path in sorted((stage / folder).rglob("*")):
            # Bytecode has build-specific paths and timestamps. Always ship it,
            # the app, branded launcher and small files as literals.
            if path.suffix == ".pyc" or path.name == "KiraDesktop.exe":
                continue
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size < 16384:
                continue
            relative = path.relative_to(stage).as_posix()
            try:
                delta.source(stage, relative)
            except ValueError:
                continue
            result.setdefault(digest(path), relative.encode())
    return result


def pack(image: Path, stage: Path, target: Path) -> None:
    if image.stat().st_size > delta.MAX_IMAGE:
        raise ValueError("Image exceeds differential reconstruction limit")
    known = sources(stage)
    with image.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data, \
            lzma.open(target, "wb", preset=4) as output:
        # NSIS firstheader followed by length-prefixed uncompressed blocks
        # and a trailing CRC. Unknown layouts must never produce a partial release.
        start = data.find(b"\xef\xbe\xad\xdeNullsoftInst") - 4
        if start < 0 or start + 32 > len(data) or start + struct.unpack_from("<I", data, start + 24)[0] != len(data):
            raise ValueError("Unexpected NSIS header")
        pos, literal = start + 28, 0
        output.write(delta.MAGIC)
        while pos < len(data) - 4:
            length = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            if pos + length > len(data) - 4:
                raise ValueError("Unexpected NSIS block")
            if length >= 16384:
                path = known.get(hashlib.sha256(memoryview(data)[pos:pos+length]).hexdigest())
                if path:
                    output.write(delta.RECORD.pack(pos - literal, 0))
                    with memoryview(data)[literal:pos] as chunk:
                        output.write(chunk)
                    output.write(delta.RECORD.pack(length, len(path)))
                    output.write(path)
                    literal = pos + length
            pos += length
        if pos != len(data) - 4:
            raise ValueError("Unexpected NSIS trailer")
        output.write(delta.RECORD.pack(len(data) - literal, 0))
        with memoryview(data)[literal:] as chunk:
            output.write(chunk)
        output.write(delta.RECORD.pack(0, 0))


def publishable(image: Path, stage: Path, edition: str, version: str, assets: Path) -> None:
    full = assets / f"kira-{edition}_windows_amd64_setup.exe"
    if image.stat().st_size > delta.MAX_IMAGE:
        print(f"Image exceeds reconstruction limit for {edition}, keeping the full package only")
        return
    expected = digest(image)
    name = delta.prefix(edition, version, stage) + expected + ".kdelta"
    target = image.parent / name
    pack(image, stage, target)
    if target.stat().st_size >= min(delta.MAX_PATCH, full.stat().st_size):
        print(f"No saving for {edition}, keeping the full package only")
        return
    candidate = image.with_suffix(".rebuilt.exe")
    delta.rebuild(target, stage, candidate, digest(target), expected)
    build.verify_installer(candidate)
    shutil.copyfile(target, assets / name)
    print(f"{edition}: {target.stat().st_size} download bytes, {image.stat().st_size} reconstructed bytes")


def main(assets: Path) -> None:
    version = build._read_version()
    for edition in ("desktop", "terminal"):
        original = build.installer_work_dir(edition)
        stage = original / "stage"
        with tempfile.TemporaryDirectory(dir=original) as scratch:
            work = Path(scratch)
            shutil.copyfile(original / "kira.ico", work / "kira.ico")
            shutil.copytree(original / "nsis", work / "nsis")
            (work / "uninstaller").mkdir()
            image = work / f"{edition}.exe"
            command = build.makensis_command(version, stage, work, image, edition=edition)
            command.insert(-1, "-DKIRA_RECONSTRUCT")
            subprocess.run(command, check=True, stdin=subprocess.DEVNULL)
            publishable(image, stage, edition, version, assets)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
