"""Async IPC client and service bootstrap. No provider execution lives in the GUI."""

import asyncio
import contextlib
import json
import os
import subprocess
import sys
import ntpath
import posixpath
import uuid
from pathlib import Path
from typing import Any

from kira import __version__
from kira.domain import ipc
from kira.domain.catalog_pages import CatalogPages
from kira.domain.contracts import IPC_VERSION, MAX_FRAME_BYTES, KiraError
from kira.domain.edition import EDITION_FILE, SYSTEMD_UNIT, installation, read_edition_file
from kira.domain.paths import Paths
from kira.domain.updating import refuse_while_updating

START_POLLS = 100
START_POLL_SECONDS = 0.1
#: The code of a service that answers for another Kira (VERSION_MISMATCH, like another version).
INSTALLATION_MISMATCH = "VERSION_MISMATCH"


def running_installed_package() -> bool:
    """True for the code of the Linux package (its launcher.py), not for a source checkout."""
    return installation().launcher is not None


def other_installation(hello: dict) -> str:
    """Why a service that answered ``hello`` belongs to another Kira, or "" when it is this one's.

    Another edition (Kira Desktop or Kira Terminal alone) or another folder: after switching
    edition the old folder may be gone, and its service must not keep answering.
    """
    current = installation()
    if "edition" not in hello and "root" not in hello:
        return ""  # a service from before editions: its version already differs from this one
    if hello.get("edition") != current.edition:
        return (f"The running Kira service belongs to {hello.get('edition') or 'another edition'} and this is "
                f"{current.edition}")
    if hello.get("root") != str(current.root):
        return "The running Kira service runs from another installation folder"
    return ""


class Client:
    def __init__(self, paths: Paths | None = None):
        self.paths = paths or Paths.from_env()
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.pending: dict[str, asyncio.Future] = {}
        self.events: asyncio.Queue[dict] = asyncio.Queue(maxsize=4096)
        self.team_events: asyncio.Queue[dict] = asyncio.Queue(maxsize=4096)
        self._reader_task: asyncio.Task | None = None
        self._legacy_maintenance = False

    async def connect(self, *, same_version: bool = True, same_installation: bool = True) -> dict:
        """Connect and handshake; the protocol must match, and the version unless relaxed.

        ``same_version=False`` is only for stopping a service of another
        version, which still enforces its own idle checks. With ``same_version`` the
        service must also be this Kira's (edition and folder) unless ``same_installation``
        is False: a copy of the sources that uses the installed service.
        """
        token = ""
        tcp = ipc.tcp_transport()
        self._legacy_maintenance = False
        if tcp:
            try:
                host, port, token = ipc.read_endpoint(self.paths.socket)
            except (OSError, ValueError) as exc:
                raise FileNotFoundError(str(self.paths.socket)) from exc
            if not token and same_version:
                raise KiraError("VERSION_MISMATCH", "This Kira service predates authenticated connections")
            self._legacy_maintenance = not token
            self.reader, self.writer = await asyncio.open_connection(
                host, port, limit=MAX_FRAME_BYTES
            )
        else:
            self.reader, self.writer = await asyncio.open_unix_connection(
                str(self.paths.socket), limit=MAX_FRAME_BYTES
            )
        try:
            if tcp:
                ipc.verify_tcp_peer(self.writer.get_extra_info("sockname")[1], port)
            self._reader_task = asyncio.create_task(self._read())
            if token:
                # Loopback TCP: the service reads no command before this secret.
                # A refusal usually means the service restarted since the file
                # was read, so it is reported like an unreachable service.
                try:
                    await self.request(ipc.AUTH_METHOD, {"token": token}, timeout=ipc.AUTH_TIMEOUT)
                except KiraError as exc:
                    raise ConnectionError("Kira service refused this connection's secret") from exc
            hello = await self.request("hello")
            if hello.get("version") != IPC_VERSION:
                raise KiraError("VERSION_MISMATCH", "The running Kira service uses an incompatible protocol")
            if same_version and hello.get("app_version") != __version__:
                raise KiraError("VERSION_MISMATCH", (
                    f"The running Kira service is version {hello.get('app_version')} and this is "
                    f"{__version__}: stop the old service with `kira stop-service` "
                    "after active work finishes"))
            mismatch = other_installation(hello) if same_version and same_installation else ""
            if mismatch:
                raise KiraError(INSTALLATION_MISMATCH, f"{mismatch}: stop it with `kira stop-service` "
                                                       "after active work finishes")
        except BaseException:
            await self.close()
            raise
        return hello

    async def _read(self) -> None:
        try:
            assert self.reader is not None
            while line := await self.reader.readline():
                if len(line) > MAX_FRAME_BYTES:
                    raise KiraError("FRAME_TOO_LARGE", "Service frame exceeds IPC limit")
                message = json.loads(line)
                if message.get("version") != IPC_VERSION:
                    raise KiraError("VERSION_MISMATCH", "Incompatible service protocol")
                if "event" in message:
                    self.events.put_nowait(message["event"])
                elif "team_event" in message:
                    self.team_events.put_nowait(message["team_event"])
                else:
                    future = self.pending.pop(str(message.get("id")), None)
                    if future and not future.done():
                        if "error" in message:
                            error = message["error"]
                            future.set_exception(KiraError(error["code"], error["message"]))
                        else:
                            future.set_result(message.get("result", {}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(exc)
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("Kira service disconnected"))
            self.pending.clear()
            if self.writer:
                self.writer.close()

    async def request(self, method: str, params: dict | None = None, timeout: float = 45) -> Any:
        if self._legacy_maintenance and method not in {"hello", "service.clients", "service.shutdown"}:
            raise KiraError("VERSION_MISMATCH", "Only the legacy service shutdown flow is available")
        if method != "backend.discover" or not params or params.get("backend") != "kira_cloud" or "cursor" in params:
            return await self._request_one(method, params, timeout)
        pages = CatalogPages()
        async with asyncio.timeout(timeout):
            while True:
                result = await self._request_one(method, params, timeout)
                cursor = pages.append(result)
                if cursor is None:
                    return result
                params = {"backend": "kira_cloud", "cursor": cursor}

    async def _request_one(self, method: str, params: dict | None, timeout: float) -> Any:
        if self.writer is None or self.writer.is_closing():
            raise ConnectionError("Not connected to Kira service")
        request_id = str(uuid.uuid4())
        frame = json.dumps({"version": IPC_VERSION, "id": request_id, "method": method,
                            "params": params or {}}, ensure_ascii=False).encode() + b"\n"
        if len(frame) > MAX_FRAME_BYTES:
            raise KiraError("FRAME_TOO_LARGE", "Request exceeds IPC limit")
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        try:
            self.writer.write(frame)
            await self.writer.drain()
            return await asyncio.wait_for(future, timeout)
        finally:
            self.pending.pop(request_id, None)

    async def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reader_task
        if self.writer:
            self.writer.close()
            with contextlib.suppress(ConnectionError):
                await self.writer.wait_closed()

    async def __aenter__(self) -> "Client":
        await self.connect()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()


def _still_installed(hello: dict) -> bool:
    """Whether the Kira that started this service is still in its folder (not a leftover)."""
    root = Path(str(hello.get("root") or ""))
    if not hello.get("root") or not root.is_dir():
        return False
    written = read_edition_file(root)
    return not (root / EDITION_FILE).exists() or written == hello.get("edition")


async def _stop_idle_mismatched_service(paths: Paths, mismatch: KiraError, *,
                                        spare_other_editions: bool = False) -> bool:
    """Ask a running service of another app_version to stop if idle; preserve BUSY work.

    With ``spare_other_editions`` (the window) a service of the other edition is stopped only
    when its Kira is no longer installed: a window left open after switching to Kira Terminal
    must not stop Kira Terminal's service each time it reconnects.
    """
    client = Client(paths)
    try:
        hello = await client.connect(same_version=False)
    except (OSError, ConnectionError, asyncio.TimeoutError):
        return True
    if spare_other_editions and hello.get("edition") not in (None, installation().edition) \
            and _still_installed(hello):
        await client.close()
        raise mismatch
    try:
        await client.request("service.shutdown", timeout=5)
    except KiraError as exc:
        if exc.code == "BUSY":
            raise KiraError("VERSION_MISMATCH", f"{mismatch} ({exc})") from exc
        raise mismatch from exc
    except (OSError, ConnectionError, asyncio.TimeoutError):
        # A service whose files were removed (another edition installed over it) may end
        # without answering: whether it is gone is checked below.
        pass
    finally:
        await client.close()
    for _ in range(30):
        probe = Client(paths)
        try:
            await probe.connect(same_version=False)
        except (OSError, ConnectionError, asyncio.TimeoutError):
            return True
        finally:
            await probe.close()
        await asyncio.sleep(START_POLL_SECONDS)
    return False


async def _systemctl(*argv: str, timeout: float = 10) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        "systemctl", "--user", *argv, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        raise
    return int(process.returncode or 0), output.decode("utf-8", "replace").strip()


async def reload_stale_unit() -> bool:
    """After a package update, make systemd read the new unit file before it is used again.

    The package has no maintainer scripts, so nothing tells the user's systemd that
    the unit changed (for example ``OOMPolicy=continue``): it keeps the old one,
    for a running service too, until a ``daemon-reload``. systemd says so in
    ``NeedDaemonReload``; only then is the reload asked. A reload re-reads the
    unit files and leaves running services and their work alone.
    """
    try:
        code, stale = await _systemctl("show", "--property=NeedDaemonReload", "--value",
                                       "kira-desktop.service", timeout=5)
        if code != 0 or stale != "yes":
            return False
        code, _ = await _systemctl("daemon-reload", timeout=30)
        return code == 0
    except (OSError, TimeoutError):
        return False


def absolute_search_path(value: str) -> str:
    """``PYTHONPATH`` for a service started in its own folder: relative entries named the caller's.

    They are made absolute against the caller's folder, so a developer's modules are still found.
    Empty entries, which Python reads as the current folder and which usually come from
    ``PYTHONPATH=$PYTHONPATH:…`` with nothing before, are dropped: only a folder someone named
    is kept.
    """
    flavour = ntpath if os.pathsep == ";" else posixpath
    here = os.getcwd()
    return os.pathsep.join(entry if flavour.isabs(entry) else flavour.normpath(flavour.join(here, entry))
                           for entry in value.split(os.pathsep) if entry)


async def ensure_service(paths: Paths | None = None, *, spare_other_editions: bool = False) -> None:
    """Start the installed systemd unit or a detached background service, then verify hello.

    While an update holds the profile (:mod:`kira.domain.updating`) nothing is started:
    KiraError UPDATING says so, and the caller tries again later. ``spare_other_editions``:
    see :func:`_stop_idle_mismatched_service`.
    """
    paths = paths or Paths.from_env()
    paths.ensure()
    refuse_while_updating(paths)

    replaced_idle = False

    async def available(*, allow_idle_replace: bool = False) -> bool:
        nonlocal replaced_idle
        client = Client(paths)
        try:
            await client.connect()
            return True
        except KiraError as exc:
            if allow_idle_replace and exc.code == "VERSION_MISMATCH":
                await client.close()
                replaced_idle = await _stop_idle_mismatched_service(
                    paths, exc, spare_other_editions=spare_other_editions)
                return False
            raise
        except (OSError, ConnectionError, asyncio.TimeoutError):
            return False
        finally:
            await client.close()

    # The packaged unit runs the packaged code: a source checkout or a KIRA_HOME
    # profile always starts its own detached service with the same environment.
    packaged_unit = (running_installed_package() and SYSTEMD_UNIT.exists()
                     and not os.environ.get("KIRA_HOME") and paths == Paths.from_env())
    if packaged_unit:
        await reload_stale_unit()
    if await available(allow_idle_replace=True):
        return
    systemd_started = False
    if packaged_unit:
        try:
            if replaced_idle:
                stop_proc = await asyncio.create_subprocess_exec(
                    "systemctl", "--user", "stop", "kira-desktop.service",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )
                await asyncio.wait_for(stop_proc.wait(), 10)
            process = await asyncio.create_subprocess_exec(
                "systemctl", "--user", "start", "kira-desktop.service",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            systemd_started = await asyncio.wait_for(process.wait(), 10) == 0
        except (OSError, TimeoutError):
            pass
    if not systemd_started:
        # A new session ensures GUI closure does not signal the service.
        log_path = paths.state / "service.log"
        if log_path.is_symlink():
            raise PermissionError("Refusing symlinked service log")
        if log_path.exists() and log_path.stat().st_size > 2_000_000:
            log_path.replace(paths.state / "service.previous.log")
        log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            # The package's launcher runs with the package's interpreter: the one running now.
            launcher = installation().launcher
            command = ([sys.executable, "-I", str(launcher), "service"]
                       if launcher is not None and launcher.exists()
                       else [sys.executable, "-P", "-m", "kira.service.server"])
            child_env = dict(os.environ)
            src_root = str(Path(__file__).resolve().parents[1])
            existing_pp = absolute_search_path(child_env.get("PYTHONPATH", ""))
            child_env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing_pp}" if existing_pp else src_root
            popen_kwargs: dict[str, Any] = {
                "stdin": subprocess.DEVNULL,
                "stdout": log_fd,
                "stderr": log_fd,
                "start_new_session": True,
                # On Windows too: the service gets only the three handles above. Inheriting the
                # caller's (a pipe, as in `kira.cmd rpc … | findstr`) would keep that pipe open
                # for as long as the service runs, and the command reading it would never end.
                "close_fds": True,
                "env": child_env,
                # Never the caller's folder (often a project): -P keeps it off sys.path, and the
                # service does not hold it open (on Windows it could not be renamed or deleted).
                "cwd": str(paths.state),
            }
            if sys.platform == "win32":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.Popen(command, **popen_kwargs)
        finally:
            os.close(log_fd)
    for _ in range(START_POLLS):
        if await available():
            return
        await asyncio.sleep(START_POLL_SECONDS)
    if systemd_started:
        raise ConnectionError("Kira service did not start. Inspect its log with "
                              "`journalctl --user -u kira-desktop.service`")
    raise ConnectionError(f"Kira service did not start. Inspect {paths.state / 'service.log'}")
