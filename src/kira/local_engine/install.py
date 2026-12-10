"""Download and install the pinned llama.cpp build into the Kira profile.

The archives go to a temporary file, at a moderate write rate with regular flushes (a
DRAM-less SSD saturates under long bursts and freezes the whole computer), and their
SHA-256 is checked *before* anything is extracted. Extraction refuses absolute paths,
``..``, links and devices; it writes into a staging folder that then replaces the
versioned engine folder with a rename. Older engine folders are removed.

The SHA-256 of every extracted file is recorded with the current engine; ``verify_engine``
checks them again (and that no file was added or removed) before the service first starts
the engine, so a modified engine is refused instead of run.

The functions are synchronous: the service runs them in a worker thread and cancels them
through a ``threading.Event``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
import contextlib
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tarfile
import threading
import time
from typing import IO, Any
from urllib.parse import urlsplit
import zipfile

import httpx

from kira.domain.paths import Paths
from kira.local_engine import LocalEngineError
from kira.local_engine.builds import Asset, Variant

MiB = 1024 * 1024
CURRENT_FILE = "current.json"
MAX_MEMBERS = 20_000
MAX_EXTRACTED_BYTES = 8 * 1024 * MiB
SPACE_MARGIN = 256 * MiB
# Extracted size over archive size, for the first disk check (the exact check follows).
EXTRACT_ESTIMATE = 3
_SYMLINK_HOPS = 8
_BAD_CHARS = re.compile(r'[\x00-\x1f<>:"|?*]')
_INSTALL_LOCK = threading.Lock()


@dataclass(frozen=True)
class WriteSettings:
    """How gently Kira writes: rate limit, flush interval and chunk size."""
    bytes_per_second: int | None = 48 * MiB
    sync_every: int = 16 * MiB
    chunk_size: int = 1 * MiB


@dataclass(frozen=True)
class Progress:
    phase: str
    """``download``, ``extract`` or ``done``."""
    done: int
    total: int
    asset: str | None = None


@dataclass(frozen=True)
class InstalledEngine:
    directory: Path
    build: str
    variant: str

    def server(self, system: str) -> Path:
        return self.directory / ("llama-server.exe" if system == "windows" else "llama-server")


class InstallCancelled(LocalEngineError):
    def __init__(self) -> None:
        super().__init__("LOCAL_ENGINE_CANCELLED", "The Kira Local engine download was cancelled")


class _Writer:
    """Rate-limited writes with periodic flushes; sleeping is interruptible by ``cancel``."""

    def __init__(self, settings: WriteSettings, cancel: threading.Event,
                 clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.cancel = cancel
        self.clock = clock
        self.started: float | None = None
        self.written = 0
        self.unsynced = 0

    def check(self) -> None:
        if self.cancel.is_set():
            raise InstallCancelled()

    def write(self, stream: IO[bytes], data: bytes) -> None:
        self.check()
        if self.started is None:
            self.started = self.clock()
        stream.write(data)
        self.written += len(data)
        self.unsynced += len(data)
        if self.unsynced >= self.settings.sync_every:
            self.sync(stream)
        rate = self.settings.bytes_per_second
        if rate:
            ahead = self.written / rate - (self.clock() - self.started)
            if ahead > 0 and self.cancel.wait(ahead):
                raise InstallCancelled()

    def sync(self, stream: IO[bytes]) -> None:
        stream.flush()
        os.fsync(stream.fileno())
        self.unsynced = 0


def engine_dir(paths: Paths) -> Path:
    return paths.data / "local-engine" / "engine"


def installed_engine(paths: Paths) -> InstalledEngine | None:
    """The engine recorded as current, if its folder is still there."""
    root = engine_dir(paths)
    try:
        record = json.loads((root / CURRENT_FILE).read_text(encoding="utf-8"))
        build, variant_id, folder = record["build"], record["variant"], record["folder"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not all(isinstance(value, str) for value in (build, variant_id, folder)) or folder != f"{build}-{variant_id}":
        return None
    if folder.startswith(".") or "/" in folder or "\\" in folder:
        return None
    directory = root / folder
    if directory.is_symlink() or not directory.is_dir():
        return None
    return InstalledEngine(directory, build, variant_id)


def _allowed_url(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme == "https":
        return True
    # Plain HTTP only for loopback test servers; the checksum is verified either way.
    return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")


def _client() -> httpx.Client:
    def guard(request: httpx.Request) -> None:
        if not _allowed_url(str(request.url)):
            raise LocalEngineError("LOCAL_ENGINE_DOWNLOAD", "The engine download was redirected to an insecure address")

    return httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30.0, read=60.0),
                        event_hooks={"request": [guard]}, headers={"User-Agent": "Kira-Desktop"})


def _report(progress: Callable[[Progress], None] | None, event: Progress) -> None:
    if progress:
        progress(event)


def _free_space(path: Path) -> int:
    return shutil.disk_usage(path).free


def _space_error(needed: int, free: int) -> LocalEngineError:
    return LocalEngineError("LOCAL_ENGINE_DISK_SPACE",
                            f"Kira Local needs {needed / 1024**3:.1f} GB free on the disk of the Kira profile "
                            f"to install its engine; {free / 1024**3:.1f} GB are free")


def download_asset(asset: Asset, directory: Path, *, client: httpx.Client, writer: _Writer,
                   progress: Callable[[Progress], None] | None = None) -> Path:
    """Download one archive to ``directory`` and verify its size and SHA-256."""
    if not _allowed_url(asset.url):
        raise LocalEngineError("LOCAL_ENGINE_DOWNLOAD", "The engine address is not secure")
    target = directory / f"{asset.name}.part"
    digest = hashlib.sha256()
    done = 0
    try:
        with client.stream("GET", asset.url) as response:
            if response.status_code != 200:
                raise LocalEngineError("LOCAL_ENGINE_DOWNLOAD",
                                       f"The engine download failed (HTTP {response.status_code})")
            length = response.headers.get("Content-Length")
            if length is not None and length.isdigit() and int(length) != asset.size:
                raise LocalEngineError("LOCAL_ENGINE_CHECKSUM",
                                       "The downloaded engine has an unexpected size and was rejected")
            with open(target, "wb") as stream:
                for chunk in response.iter_bytes(writer.settings.chunk_size):
                    done += len(chunk)
                    if done > asset.size:
                        raise LocalEngineError("LOCAL_ENGINE_CHECKSUM",
                                               "The downloaded engine is larger than expected and was rejected")
                    digest.update(chunk)
                    writer.write(stream, chunk)
                    _report(progress, Progress("download", done, asset.size, asset.name))
                writer.sync(stream)
        if done != asset.size or digest.hexdigest() != asset.sha256:
            raise LocalEngineError("LOCAL_ENGINE_CHECKSUM",
                                   "The downloaded engine does not match its expected SHA-256 and was rejected")
    except httpx.HTTPError as exc:
        target.unlink(missing_ok=True)
        raise LocalEngineError("LOCAL_ENGINE_DOWNLOAD", f"The engine download failed: {exc}") from exc
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def _parts(name: str) -> tuple[str, ...]:
    """Validated relative path parts of an archive member, or an error."""
    text = name.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise _unsafe(name)
    parts = tuple(part for part in text.split("/") if part not in ("", "."))
    if not parts or any(part == ".." or _BAD_CHARS.search(part) or part.endswith((" ", "."))
                        for part in parts):
        raise _unsafe(name)
    return parts


def _unsafe(name: str) -> LocalEngineError:
    return LocalEngineError("LOCAL_ENGINE_ARCHIVE", f"The engine archive contains an unsafe path: {name!r}")


@dataclass
class _Member:
    parts: tuple[str, ...]
    kind: str
    """``file``, ``dir`` or ``link`` (a symbolic link, never created on disk)."""
    size: int = 0
    executable: bool = False
    target: str = ""
    handle: Any = None


def _zip_members(archive: zipfile.ZipFile) -> list[_Member]:
    members = []
    for info in archive.infolist():
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise LocalEngineError("LOCAL_ENGINE_ARCHIVE", f"The engine archive contains a link: {info.filename!r}")
        parts = _parts(info.filename)
        if info.is_dir():
            members.append(_Member(parts, "dir"))
        else:
            members.append(_Member(parts, "file", info.file_size, bool(mode & 0o111), handle=info))
    return members


def _tar_members(archive: tarfile.TarFile) -> list[_Member]:
    members = []
    for info in archive.getmembers():
        parts = _parts(info.name)
        if info.isdir():
            members.append(_Member(parts, "dir"))
        elif info.isreg():
            members.append(_Member(parts, "file", info.size, bool(info.mode & 0o111), handle=info))
        elif info.issym():
            # Shared-library aliases (libllama.so.1 -> libllama.so.1.1.1): a plain name in the
            # same folder, resolved inside the archive and written as a copy, never as a link.
            target = info.linkname
            if not target or "/" in target or "\\" in target or target in (".", "..") or _BAD_CHARS.search(target):
                raise LocalEngineError("LOCAL_ENGINE_ARCHIVE",
                                       f"The engine archive contains an unsafe link: {info.name!r}")
            members.append(_Member(parts, "link", target=target))
        else:
            raise LocalEngineError("LOCAL_ENGINE_ARCHIVE",
                                   f"The engine archive contains an unsupported entry: {info.name!r}")
    return members


def _strip_top_folder(members: list[_Member]) -> list[_Member]:
    """Archives with a single top folder (``llama-b13120/…``) are extracted without it."""
    firsts = {member.parts[0] for member in members}
    if len(firsts) != 1 or not any(len(member.parts) > 1 for member in members):
        return members
    if any(len(member.parts) == 1 and member.kind != "dir" for member in members):
        return members
    return [_Member(member.parts[1:], member.kind, member.size, member.executable, member.target, member.handle)
            for member in members if len(member.parts) > 1]


@contextlib.contextmanager
def _open_archive(path: Path, kind: str) -> Iterator[tuple[list[_Member], Callable[[_Member], IO[bytes]]]]:
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as archive:
                yield _strip_top_folder(_zip_members(archive)), lambda member: archive.open(member.handle)
        else:
            with tarfile.open(path, "r:gz") as tar:
                def open_member(member: _Member) -> IO[bytes]:
                    stream = tar.extractfile(member.handle)
                    if stream is None:
                        raise _unsafe(member.handle.name)
                    return stream

                yield _strip_top_folder(_tar_members(tar)), open_member
    except (zipfile.BadZipFile, tarfile.TarError, EOFError) as exc:
        raise LocalEngineError("LOCAL_ENGINE_ARCHIVE", "The engine archive is damaged") from exc


def _copy(source: IO[bytes], target: Path, executable: bool, limit: int, writer: _Writer) -> int:
    total = 0
    with open(target, "xb") as stream:
        while chunk := source.read(writer.settings.chunk_size):
            total += len(chunk)
            if total > limit:
                raise LocalEngineError("LOCAL_ENGINE_ARCHIVE", "An engine file is larger than its archive declares")
            writer.write(stream, chunk)
        writer.sync(stream)
    target.chmod(0o755 if executable else 0o644)
    return total


def extract_archive(path: Path, kind: str, destination: Path, *, writer: _Writer,
                    progress: Callable[[Progress], None] | None = None, name: str | None = None) -> None:
    """Extract a verified archive into ``destination`` (which may already hold other files)."""
    root = destination.resolve()
    with _open_archive(path, kind) as (members, open_member):
        if len(members) > MAX_MEMBERS:
            raise LocalEngineError("LOCAL_ENGINE_ARCHIVE", "The engine archive has too many entries")
        total = sum(member.size for member in members if member.kind == "file")
        if total > MAX_EXTRACTED_BYTES:
            raise LocalEngineError("LOCAL_ENGINE_ARCHIVE", "The engine archive is implausibly large once extracted")
        seen: dict[tuple[str, ...], _Member] = {}
        for member in members:
            key = tuple(part.lower() for part in member.parts)
            if key in seen and not (member.kind == "dir" and seen[key].kind == "dir"):
                raise LocalEngineError("LOCAL_ENGINE_ARCHIVE",
                                       f"The engine archive repeats an entry: {'/'.join(member.parts)!r}")
            seen[key] = member
        done = 0
        for member in members:
            target = root.joinpath(*member.parts)
            if root not in target.parents:
                raise _unsafe("/".join(member.parts))
            if member.kind == "dir":
                target.mkdir(parents=True, exist_ok=True)
            elif member.kind == "file":
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    raise LocalEngineError("LOCAL_ENGINE_ARCHIVE",
                                           f"Two engine archives contain {'/'.join(member.parts)!r}")
                with open_member(member) as source:
                    done += _copy(source, target, member.executable, member.size, writer)
                _report(progress, Progress("extract", done, total, name or path.name))
        for member in members:
            if member.kind == "link":
                _materialize_link(member, seen, root, writer)


def _materialize_link(member: _Member, seen: dict[tuple[str, ...], _Member], root: Path, writer: _Writer) -> None:
    current = member
    for _ in range(_SYMLINK_HOPS):
        parts = current.parts[:-1] + (current.target,)
        resolved = seen.get(tuple(part.lower() for part in parts))
        if resolved is None:
            break
        if resolved.kind == "file":
            target = root.joinpath(*member.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(root.joinpath(*resolved.parts), "rb") as source:
                _copy(source, target, resolved.executable, resolved.size, writer)
            return
        if resolved.kind != "link":
            break
        current = resolved
    raise LocalEngineError("LOCAL_ENGINE_ARCHIVE",
                           f"The engine archive contains a link that does not lead to one of its files: "
                           f"{'/'.join(member.parts)!r}")


def _uncompressed_size(path: Path, kind: str) -> int:
    with _open_archive(path, kind) as (members, _):
        return sum(member.size for member in members if member.kind in ("file", "link"))


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.exists():
        shutil.rmtree(path, ignore_errors=True)


def _write_current(root: Path, variant: Variant, files: dict[str, str]) -> None:
    temporary = root / f".{CURRENT_FILE}.{secrets.token_hex(4)}"
    temporary.write_text(json.dumps({"build": variant.build, "variant": variant.id, "folder": variant.folder,
                                     "files": files}), encoding="utf-8")
    os.replace(temporary, root / CURRENT_FILE)


def _file_digest(path: Path, cancel: threading.Event | None = None) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(4 * MiB):
            if cancel is not None and cancel.is_set():
                raise InstallCancelled()
            digest.update(chunk)
    return digest.hexdigest()


def _tree(directory: Path) -> tuple[list[str], list[str]]:
    """Relative POSIX paths of the regular files under ``directory``, and of anything else."""
    files: list[str] = []
    other: list[str] = []
    for current, folders, names in os.walk(directory, followlinks=False):
        base = Path(current)
        for name in list(folders):
            if (base / name).is_symlink():
                other.append((base / name).relative_to(directory).as_posix())
                folders.remove(name)
        for name in names:
            path = base / name
            relative = path.relative_to(directory).as_posix()
            (files if path.is_file() and not path.is_symlink() else other).append(relative)
    return sorted(files), sorted(other)


def digest_tree(directory: Path, cancel: threading.Event | None = None) -> dict[str, str]:
    """The SHA-256 of every file of an extracted engine, by relative POSIX path."""
    files, other = _tree(directory)
    if other:
        raise LocalEngineError("LOCAL_ENGINE_ARCHIVE", f"The engine folder contains a link: {other[0]!r}")
    return {name: _file_digest(directory / name, cancel) for name in files}


def verify_engine(paths: Paths, engine: InstalledEngine, cancel: threading.Event | None = None) -> None:
    """Check the engine's files against the SHA-256 recorded at installation.

    A changed, added or removed file, a link, or a missing record means the engine is no
    longer the one Kira installed: ``LOCAL_ENGINE_MODIFIED``, and Kira offers to reinstall it.
    """
    try:
        record = json.loads((engine_dir(paths) / CURRENT_FILE).read_text(encoding="utf-8"))
        expected = record["files"] if record.get("folder") == engine.directory.name else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        expected = None
    if not isinstance(expected, dict) or not expected or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in expected.items()):
        raise _modified("Kira has no record of its files")
    files, other = _tree(engine.directory)
    if other:
        raise _modified(f"{other[0]} is a link")
    extra = sorted(set(files) - set(expected))
    missing = sorted(set(expected) - set(files))
    if extra:
        raise _modified(f"{extra[0]} was added")
    if missing:
        raise _modified(f"{missing[0]} is missing")
    for name in files:
        if _file_digest(engine.directory / name, cancel) != expected[name]:
            raise _modified(f"{name} was changed")


def _modified(detail: str) -> LocalEngineError:
    return LocalEngineError("LOCAL_ENGINE_MODIFIED",
                            f"The Kira Local engine was modified after its installation ({detail}) and was "
                            "refused. Reinstall it in Settings → Connections → Kira Local: the next message "
                            "downloads it again")


def remove_engine(paths: Paths) -> bool:
    """Delete every installed engine, so the next use downloads it again; Kira Local must be stopped."""
    root = engine_dir(paths)
    if not root.is_dir():
        return False
    if not _INSTALL_LOCK.acquire(blocking=False):
        raise LocalEngineError("LOCAL_ENGINE_BUSY", "The Kira Local engine is being installed")
    try:
        (root / CURRENT_FILE).unlink(missing_ok=True)
        for entry in root.iterdir():
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink(missing_ok=True)
    except OSError as exc:
        raise LocalEngineError("LOCAL_ENGINE_BUSY", "Stop Kira Local before reinstalling its engine") from exc
    finally:
        _INSTALL_LOCK.release()
    return True


def remove_old_engines(paths: Paths) -> list[str]:
    """Delete engine folders other than the current one; folders still in use stay."""
    root = engine_dir(paths)
    current = installed_engine(paths)
    removed: list[str] = []
    if not root.is_dir():
        return removed
    for entry in root.iterdir():
        if entry.name == CURRENT_FILE or (current and entry.name == current.directory.name):
            continue
        _remove(entry)
        if not entry.exists():
            removed.append(entry.name)
    return removed


def install_engine(paths: Paths, variant: Variant, *, progress: Callable[[Progress], None] | None = None,
                   cancel: threading.Event | None = None, settings: WriteSettings | None = None,
                   force: bool = False, client: httpx.Client | None = None) -> InstalledEngine:
    """Download, verify and install ``variant``; returns the installed engine.

    An installed engine of the same build and variant is reused unless ``force``.
    """
    cancel = cancel or threading.Event()
    writer = _Writer(settings or WriteSettings(), cancel)
    if not _INSTALL_LOCK.acquire(blocking=False):
        raise LocalEngineError("LOCAL_ENGINE_BUSY", "The Kira Local engine is already being installed")
    try:
        current = installed_engine(paths)
        if (not force and current and current.build == variant.build and current.variant == variant.id
                and current.server(variant.system).is_file()):
            _report(progress, Progress("done", variant.download_bytes, variant.download_bytes))
            return current
        root = engine_dir(paths)
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        needed = variant.download_bytes * (1 + EXTRACT_ESTIMATE) + SPACE_MARGIN
        free = _free_space(root)
        if free < needed:
            raise _space_error(needed, free)
        token = secrets.token_hex(6)
        downloads = root / f".download-{token}"
        staging = root / f".staging-{token}"
        downloads.mkdir(mode=0o700)
        try:
            own_client = client is None
            http = client or _client()
            try:
                archives = [download_asset(asset, downloads, client=http, writer=writer, progress=progress)
                            for asset in variant.assets]
            finally:
                if own_client:
                    http.close()
            extracted = sum(_uncompressed_size(path, asset.kind) for path, asset in zip(archives, variant.assets))
            free = _free_space(root)
            if free < extracted + SPACE_MARGIN:
                raise _space_error(extracted + SPACE_MARGIN, free)
            staging.mkdir(mode=0o700)
            for path, asset in zip(archives, variant.assets):
                extract_archive(path, asset.kind, staging, writer=writer, progress=progress, name=asset.name)
                path.unlink()
            if not (staging / variant.server_name).is_file():
                raise LocalEngineError("LOCAL_ENGINE_ARCHIVE", f"The engine archive has no {variant.server_name}")
            files = digest_tree(staging, cancel)
            writer.check()
            final = root / variant.folder
            if final.exists() or final.is_symlink():
                try:
                    final.rename(root / f".old-{token}")
                except OSError as exc:
                    raise LocalEngineError("LOCAL_ENGINE_BUSY",
                                           "Stop Kira Local before reinstalling its engine") from exc
            staging.rename(final)
            _write_current(root, variant, files)
        finally:
            _remove(downloads)
            _remove(staging)
        remove_old_engines(paths)
        _report(progress, Progress("done", variant.download_bytes, variant.download_bytes))
        installed = installed_engine(paths)
        assert installed is not None
        return installed
    finally:
        _INSTALL_LOCK.release()
