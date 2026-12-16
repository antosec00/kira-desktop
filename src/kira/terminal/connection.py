"""Kira Terminal's link to the Kira service: start it when needed, talk to it, explain failures.

The service is Kira's engine for the window and for the terminal alike: one database, the
same chats, accounts and permissions. The terminal is only another client of it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from kira import __version__
from kira.client import Client, ensure_service, other_installation, running_installed_package
from kira.domain.updating import CODE as UPDATING, after_update, refuse_while_updating
from kira.domain.contracts import KiraError
from kira.domain.edition import DESKTOP_ONLY_CODE, SYSTEMD_UNIT, installed_launcher, is_terminal
from kira.domain.paths import Paths
from kira.domain.providers import PROVIDER_SWITCHES, provider_request_allowed
from kira.ui.text import tr
from kira.ui.service_errors import service_error_text

Json = dict[str, Any]
START_SECONDS = 40


class ServiceProblem(Exception):
    """The service cannot be used; the message is for the person, in the app's language."""


def unreachable_text(paths: Paths) -> str:
    # No path: messages may end up in a script's log (--json). The log is service.log in Kira's
    # state folder, and the window's Diagnostics shows it.
    del paths
    if is_terminal():
        return tr("Kira Terminal non riesce a raggiungere il servizio di Kira. Riprova tra qualche secondo; se "
                  "continua, «kira doctor» mostra cosa non va.")
    return tr("Kira Terminal non riesce a raggiungere il servizio di Kira. Riprova tra qualche secondo; se "
              "continua, apri la finestra (kira-desktop): la sua diagnostica mostra cosa non va.")


def version_text(service_version: Any) -> str:
    return tr("Il servizio di Kira acceso è la versione {service}, Kira Terminal è la {terminal}. Quando Kira ha "
              "finito il lavoro in corso, fermalo con «kira stop-service» e riprova.",
              service=str(service_version or "?"), terminal=__version__)


def installation_text() -> str:
    """A service of another edition or folder is busy: it was left alone."""
    return tr("Il servizio di Kira acceso è di un’altra installazione di Kira (un’altra edizione o un’altra "
              "cartella). Quando ha finito il lavoro in corso, fermalo con «kira stop-service» e riprova.")


def installed_unit_applies() -> bool:
    """A copy of Kira (not the installed package) on a computer where Kira is installed.

    The installed service is that computer's Kira: the terminal starts that one, never a
    service of its own on the same profile.
    """
    return (sys.platform.startswith("linux") and not running_installed_package() and SYSTEMD_UNIT.exists()
            and installed_launcher() is not None and not os.environ.get("KIRA_HOME"))


async def _reachable(paths: Paths) -> Json | None:
    client = Client(paths)
    try:
        return await asyncio.wait_for(client.connect(same_version=False), 5)
    except (OSError, ConnectionError, TimeoutError, KiraError):
        return None
    finally:
        await client.close()


def replaced_text(old_version: Any) -> str:
    return tr("Il servizio di Kira {old} era acceso ma non lavorava: Kira lo ha fermato e ha avviato la {new}. "
              "Se la finestra di Kira {old} è aperta, chiudila e riaprila.", old=str(old_version or "?"),
              new=__version__)


def replaced_installation_text() -> str:
    return tr("Il servizio di un’altra installazione di Kira era acceso ma non lavorava: Kira lo ha fermato e "
              "ha avviato il suo.")


async def start_service(paths: Paths) -> str:
    """Make sure a service answers on ``paths``; start it the way this Kira is installed.

    Returns what the person must know about it: an idle service of another version that
    was stopped and replaced (the window does the same, but the terminal says it).
    While an update holds the profile nothing is started (KiraError UPDATING).
    """
    refuse_while_updating(paths)
    if not installed_unit_applies():
        before = await _reachable(paths)
        await ensure_service(paths)
        version = (before or {}).get("app_version")
        if before is not None and version and version != __version__:
            return replaced_text(version)
        if before is not None and other_installation(before):
            return replaced_installation_text()
        return ""
    if await _reachable(paths) is not None:
        return ""
    started = False
    with contextlib.suppress(OSError, TimeoutError):
        process = await asyncio.create_subprocess_exec(
            "systemctl", "--user", "start", "kira-desktop.service",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        started = await asyncio.wait_for(process.wait(), 15) == 0
    if not started:
        # No user manager (a container, some remote sessions): the installed service, detached,
        # as the window of the installed package would start it.
        _start_installed_detached(paths)
    for _ in range(150):
        if await _reachable(paths) is not None:
            return ""
        await asyncio.sleep(0.1)
    raise ConnectionError("Kira service did not start")


def _start_installed_detached(paths: Paths) -> None:
    paths.ensure()
    log_path = paths.state / "service.log"
    if log_path.is_symlink():
        raise PermissionError("Refusing symlinked service log")
    launcher = installed_launcher()
    if launcher is None:
        raise FileNotFoundError("The installed Kira service is missing")
    descriptor = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
        subprocess.Popen(["/usr/bin/python3", "-I", str(launcher), "service"], stdin=subprocess.DEVNULL,
                         stdout=descriptor, stderr=descriptor, start_new_session=True, close_fds=True,
                         env=environment, cwd=str(paths.state))
    finally:
        os.close(descriptor)


class Connection:
    """One IPC connection, with the window's guard for providers that are off."""

    def __init__(self, paths: Paths | None = None):
        self.paths = paths or Paths.from_env()
        self.client: Client | None = None
        self.hello: Json = {}
        self.settings: Json = {}
        #: What happened while starting that the person must read (shown once).
        self.notices: list[str] = []

    def take_notices(self) -> list[str]:
        """The notices not shown yet: each one is shown once, at the start or after reconnecting."""
        notices, self.notices = self.notices, []
        return notices

    async def open(self, *, start: bool = True, wait_update: Callable[[str], object] | None = None) -> Json:
        """Connect, starting the service if needed. With ``wait_update`` (at the start of Kira
        Terminal, ``kira -p``), an update that is ending is waited for: said with it, at most
        :data:`kira.domain.updating.WAIT_SECONDS`; then the usual «Kira si sta aggiornando»."""
        async def starting() -> str:
            return await asyncio.wait_for(start_service(self.paths), START_SECONDS)

        try:
            if start:
                notice = await (after_update(self.paths, starting, say=wait_update) if wait_update is not None
                                else starting())
                if notice:
                    self.notices.append(notice)
            client = Client(self.paths)
            # A copy of the sources on a computer where Kira is installed uses the installed service.
            self.hello = await asyncio.wait_for(
                client.connect(same_installation=not installed_unit_applies()), 15)
        except KiraError as exc:
            if exc.code == UPDATING:
                raise ServiceProblem(str(exc)) from exc
            if exc.code == "VERSION_MISMATCH":
                found = await _reachable(self.paths) or {}
                if found.get("app_version") == __version__ and other_installation(found):
                    raise ServiceProblem(installation_text()) from exc
                raise ServiceProblem(version_text(found.get("app_version"))) from exc
            raise ServiceProblem(service_error_text({"code": exc.code, "message": str(exc)},
                                                    unreachable_text(self.paths))) from exc
        except (OSError, ConnectionError, TimeoutError, ValueError) as exc:
            raise ServiceProblem(unreachable_text(self.paths)) from exc
        self.client = client
        with contextlib.suppress(KiraError):
            await client.request("client.identify", {"kind": "terminal"})
        await self.request("settings.get")
        return self.hello

    @property
    def alive(self) -> bool:
        task = self.client._reader_task if self.client is not None else None
        return task is not None and not task.done()

    @property
    def events(self) -> asyncio.Queue[Json]:
        assert self.client is not None
        return self.client.events

    def enabled(self) -> set[str]:
        return {name for name, flag in PROVIDER_SWITCHES.items() if self.settings.get(flag) is True}

    async def request(self, method: str, params: Json | None = None, *, timeout: float = 45) -> Any:
        if self.client is None or not self.alive:
            raise ConnectionError("Not connected to Kira service")
        params = params or {}
        if not provider_request_allowed(method, params, self.enabled()):
            raise KiraError("PROVIDER_DISABLED", "This provider is off")
        result = await self.client.request(method, params, timeout=timeout)
        if method in {"settings.get", "settings.update"} and isinstance(result, dict):
            self.settings = dict(result.get("settings", result))
        return result

    async def close(self) -> None:
        if self.client is not None:
            with contextlib.suppress(Exception):
                await self.client.close()
        self.client = None


def error_text(error: BaseException, fallback: str) -> str:
    """A failure as the window says it: a known code explained, else the service's words."""
    if isinstance(error, ServiceProblem):
        return str(error)
    if isinstance(error, KiraError):
        if error.code == "PROVIDER_DISABLED":
            return tr("Questo provider è spento: accendilo con /provider.")
        if error.code == DESKTOP_ONLY_CODE:
            from kira.terminal.desktop_only import service_refusal_text

            return service_refusal_text()
        return service_error_text({"code": error.code, "message": str(error)}, fallback)
    if isinstance(error, (ConnectionError, OSError)):
        return tr("Connessione al servizio persa: Kira Terminal si ricollega…")
    if isinstance(error, TimeoutError):
        return tr("Il servizio di Kira non ha risposto in tempo. Riprova.")
    return fallback
