"""Updates from the terminal: a short notice at the start, /aggiorna, and ``kira update``.

Kira Terminal alone has no window, so this is how it learns about a new version; Kira
Desktop's terminal does the same. The release, the file for this system and edition, its
download and the check of its signature are the window's own (:mod:`kira.ui.releases`).

- The automatic check follows the window's setting («Controlla gli aggiornamenti»,
  ``check_updates``), runs at most once a day and never delays the start: what it found
  is kept in ``update-check.json`` in Kira's state folder.
- ``kira update`` downloads and verifies, then installs only after a confirmation: on
  Linux by running ``sudo apt install`` with the verified file in this terminal (without a
  terminal or without sudo it only prints the commands); on Windows by starting the
  verified installer, which closes Kira Terminal and updates it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kira import __version__
from kira.domain.edition import DESKTOP, edition
from kira.domain.paths import Paths
from kira.ui.preferences import read_preferences, write_preferences
from kira.ui.text import tr

Json = dict[str, Any]
STATE_FILE = "update-check.json"
#: The automatic check runs at most once in this many seconds.
CHECK_SECONDS = 24 * 60 * 60
#: The start never waits for the check longer than this.
NOTICE_SECONDS = 8.0


def _releases() -> Any:
    from kira.ui import releases

    return releases


def product() -> str:
    return "Kira Desktop" if edition() == DESKTOP else "Kira Terminal"


# ------------------------------------------------------------------------------ the check
def automatic_checks(paths: Paths) -> bool:
    """The window's setting; the tests never reach the network unless they name a release server."""
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("KIRA_UPDATE_RELEASE_URL"):
        return False
    try:
        return read_preferences(paths.config).get("check_updates", True) is not False
    except (OSError, ValueError):
        return True


def set_automatic_checks(paths: Paths, enabled: bool) -> bool:
    """Turn the automatic check on or off, the same setting as the window's; False if not saved."""
    try:
        preferences = read_preferences(paths.config)
        preferences["check_updates"] = bool(enabled)
        write_preferences(paths.config, preferences)
    except (OSError, ValueError):
        return False
    return True


def _state_path(paths: Paths) -> Path:
    return paths.state / STATE_FILE


def read_state(paths: Paths) -> Json:
    path = _state_path(paths)
    try:
        if path.is_symlink() or path.stat().st_size > 4096:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_state(paths: Paths, state: Json) -> None:
    path = _state_path(paths)
    with contextlib.suppress(OSError):
        paths.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.is_symlink():
            return
        temporary = path.with_name(f".{STATE_FILE}.{os.getpid()}")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(state, stream)
        os.replace(temporary, path)


def newer(version: Any) -> bool:
    releases = _releases()
    current, latest = releases.parse_version(__version__), releases.parse_version(version)
    return bool(current and latest and latest > current)


def latest(fetch: Callable[[], Json] | None = None) -> Json:
    """The latest release, from GitHub (or KIRA_UPDATE_RELEASE_URL)."""
    if fetch is not None:
        return fetch()
    releases = _releases()
    with releases.http_client() as client:
        return dict(releases.latest_release(client))


def check(paths: Paths, *, force: bool = False, now: float | None = None,
          fetch: Callable[[], Json] | None = None) -> Json:
    """``{"version", "url"}`` of a newer release, or {}; without ``force`` at most once a day.

    A version the person chose to skip in the window is not announced by the automatic check.
    """
    now = time.time() if now is None else now
    state = read_state(paths)
    checked = state.get("checked_at")
    if not force and isinstance(checked, (int, float)) and 0 <= now - checked < CHECK_SECONDS:
        found = {"version": str(state.get("version") or ""), "url": str(state.get("url") or "")}
    else:
        release = latest(fetch)
        found = {"version": str(release.get("version") or ""), "url": str(release.get("url") or "")}
        _write_state(paths, {"checked_at": now, **found})
    if not newer(found["version"]):
        return {}
    if not force:
        with contextlib.suppress(OSError, ValueError):
            if read_preferences(paths.config).get("skipped_update_version") == found["version"]:
                return {}
    return found


def notice_text(found: Json) -> str:
    return tr("È disponibile {product} {version}: per aggiornare esci e scrivi «kira update».",
              product=product(), version=str(found.get("version") or "?"))


async def startup_notice(paths: Paths) -> str:
    """The notice for the start of Kira Terminal, or "" (checks off, nothing new, no network)."""
    if not automatic_checks(paths):
        return ""
    try:
        found = await asyncio.wait_for(asyncio.to_thread(check, paths), NOTICE_SECONDS)
    except Exception:
        return ""  # a check that fails says nothing at the start; /aggiorna says why
    return notice_text(found) if found else ""


def command_text(paths: Paths, argument: str) -> tuple[str, str]:
    """/aggiorna: (text, level). «acceso»/«spento» turn the automatic check on or off."""
    from kira.terminal.settings import OFF_WORDS, ON_WORDS

    word = argument.strip().casefold()
    if word in ON_WORDS | OFF_WORDS:
        enabled = word in ON_WORDS
        if not set_automatic_checks(paths, enabled):
            return tr("Impostazione non salvata."), "error"
        return (tr("Controllo automatico degli aggiornamenti acceso: al massimo una volta al giorno.") if enabled
                else tr("Controllo automatico degli aggiornamenti spento. Controlli quando vuoi con /aggiorna.")), "info"
    kind = _releases().install_kind()[0]
    if kind == "source":
        return tr("Questa è una copia dei sorgenti di Kira: aggiornala con git."), "info"
    try:
        found = check(paths, force=True)
    except Exception as error:
        return _failure(error), "error"
    if not found:
        return tr("{product} è aggiornata: versione {version}.", product=product(), version=__version__), "info"
    return notice_text(found), "warning"


def _failure(error: BaseException) -> str:
    releases = _releases()
    if isinstance(error, releases.UpdateError):
        return str(error)
    return tr("Controllo degli aggiornamenti non riuscito.")


# -------------------------------------------------------------------------- kira update
def _say(text: str, *, error: bool = False) -> None:
    print(text, file=sys.stderr if error else sys.stdout, flush=True)


def _confirm(question: str, ask: Callable[[str], str] | None) -> bool:
    prompt = question + " " + tr("[s/N]") + " "
    try:
        answer = (ask or input)(prompt)
    except (EOFError, KeyboardInterrupt):
        return False
    answer = answer.strip().casefold()
    return bool(answer) and answer[0] in {"s", "y"}


def interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def apt_command(package: Path) -> list[str]:
    """The exact command that installs the verified package (no other package is removed)."""
    return ["sudo", "apt", "install", "--no-remove", str(package)]


async def _stop_service(paths: Paths) -> str:
    """A consistent backup, then the service stops if it is idle: "" when done, else why not."""
    from kira.client import Client
    from kira.domain.contracts import KiraError

    client = Client(paths)
    try:
        await client.connect(same_version=False)
    except (OSError, ConnectionError, TimeoutError, KiraError):
        return ""  # nothing running: nothing to stop
    try:
        hello = await client.request("hello")
        same = hello.get("app_version") == __version__
        if same:
            await client.request("database.backup", {}, timeout=300)
        # A service of another version may not know the field that names who asked.
        await client.request("service.shutdown", {"origin": "update"} if same else {}, timeout=30)
    except KiraError as error:
        if error.code == "BUSY":
            return tr("Kira sta lavorando: aggiorna quando ha finito. Non ho cambiato nulla.")
        return tr("Il servizio di Kira non si è fermato ({reason}): non ho cambiato nulla.", reason=str(error))
    except (OSError, ConnectionError, TimeoutError):
        pass
    finally:
        await client.close()
    return ""


def main(*, ask: Callable[[str], str] | None = None, paths: Paths | None = None,
         fetch: Callable[[], Json] | None = None,
         prepare: Callable[[Json, str, Path, str], Path] | None = None,
         run: Callable[[list[str]], int] | None = None,
         start_installer: Callable[[Path], None] | None = None,
         stop: Callable[[Paths], str] | None = None) -> int:
    """``kira update``: check, download and verify, then install after a confirmation."""
    releases = _releases()
    paths = paths or Paths.from_env()
    kind, root = releases.install_kind()
    if kind == "source":
        _say(tr("Questa è una copia dei sorgenti di Kira ({folder}): aggiornala con git (git pull, poi uv sync).",
                folder=str(root)))
        return 0
    if kind != "package":
        _say(tr("Questa Kira non è installata da un pacchetto: «kira update» non sa aggiornarla."), error=True)
        return 1
    version_id = releases.ubuntu_version()
    if not releases.asset_names(version_id, edition(), "0.0.0"):
        _say(tr("Non c'è un pacchetto di Kira per questo sistema."), error=True)
        return 1
    _say(tr("Controllo gli aggiornamenti di {product}…", product=product()))
    try:
        release = latest(fetch)
    except Exception as error:
        _say(_failure(error), error=True)
        return 1
    with contextlib.suppress(OSError):
        _write_state(paths, {"checked_at": time.time(), "version": str(release.get("version") or ""),
                             "url": str(release.get("url") or "")})
    if not newer(release.get("version")):
        _say(tr("{product} è aggiornata: versione {version}.", product=product(), version=__version__))
        return 0
    _say(tr("È disponibile {product} {version} (ora hai la {current}).", product=product(),
            version=str(release["version"]), current=__version__))
    _say(tr("Scarico il pacchetto e ne verifico la firma…"))
    cache = paths.data / "updates"
    try:
        if prepare is not None:
            package = prepare(release, version_id, cache, edition())
        else:
            with releases.http_client() as client:
                package = releases.prepare_package(client, release, version_id, cache, edition())
    except Exception as error:
        _say(_failure(error) if isinstance(error, releases.UpdateError)
             else tr("Download non riuscito: non installo nulla."), error=True)
        return 1
    _say(tr("Firma e impronta verificate: {path}", path=str(package)))
    if sys.platform == "win32":
        return _windows(package, ask, paths, start_installer, stop)
    return _linux(package, ask, paths, run, stop)


def _stop(paths: Paths, stop: Callable[[Paths], str] | None) -> str:
    return stop(paths) if stop is not None else asyncio.run(_stop_service(paths))


def _linux(package: Path, ask: Callable[[str], str] | None, paths: Paths,
           run: Callable[[list[str]], int] | None, stop: Callable[[Paths], str] | None) -> int:
    command = apt_command(package)
    shown = shlex.join(command)
    if (ask is None and not interactive()) or shutil.which("sudo") is None:
        _say(tr("Per installarlo esegui:"))
        _say(f"  kira stop-service\n  {shown}")
        return 0
    _say(tr("Installo con questo comando (chiede la password di amministratore):"))
    _say(f"  {shown}")
    if not _confirm(tr("Procedo?"), ask):
        _say(tr("Aggiornamento annullato: non ho cambiato nulla. Il file verificato resta in {path}.",
                path=str(package)))
        return 0
    refused = _stop(paths, stop)
    if refused:
        _say(refused, error=True)
        return 1
    code = run(command) if run is not None else subprocess.run(command, check=False).returncode
    if code != 0:
        _say(tr("L'installazione non è riuscita (codice {code}). Kira è rimasta com'era.", code=code), error=True)
        return 1
    _say(tr("Fatto: {product} è aggiornata. Riapri Kira Terminal con «kira».", product=product()))
    return 0


def _windows(package: Path, ask: Callable[[str], str] | None, paths: Paths,
             start_installer: Callable[[Path], None] | None, stop: Callable[[Paths], str] | None) -> int:
    if ask is None and not interactive():
        _say(tr("Per installarlo avvia il programma di installazione verificato:"))
        _say(f"  {package}")
        return 0
    if not _confirm(tr("Avvio il programma di installazione? {product} si chiude e si aggiorna.",
                       product=product()), ask):
        _say(tr("Aggiornamento annullato: non ho cambiato nulla. Il file verificato resta in {path}.",
                path=str(package)))
        return 0
    refused = _stop(paths, stop)
    if refused:
        _say(refused, error=True)
        return 1
    try:
        (start_installer or _releases().start_windows_installer)(package)
    except OSError as error:
        _say(tr("L'installazione non è riuscita: {error}", error=type(error).__name__), error=True)
        return 1
    _say(tr("Il programma di installazione aggiorna {product}: quando ha finito, riapri Kira Terminal.",
            product=product()))
    return 0
