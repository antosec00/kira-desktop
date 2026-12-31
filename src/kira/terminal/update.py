"""Updates from the terminal: a short notice at the start, /aggiorna, and ``kira update``.

Kira Terminal alone has no window, so this is how it learns about a new version; Kira
Desktop's terminal does the same. The release, the file for this system and edition, its
download and the check of its signature are the window's own (:mod:`kira.ui.releases`).

- The automatic check follows the window's setting («Controlla gli aggiornamenti»,
  ``check_updates``), runs at most once a day and never delays the start: what it found
  is kept in ``update-check.json`` in Kira's state folder.
- ``kira update`` downloads and verifies the package before requesting confirmation.
  On Linux its administrative helper checks the staged copy and starts APT. The terminal
  can also print the verified installation command. Windows starts the verified installer.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kira import __version__
from kira.domain.edition import DESKTOP, edition
from kira.domain import deb_install, updating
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
    """The window's setting; never with KIRA_NETWORK=local (the tests)."""
    if _releases().local_network_only() or _releases().macos_package():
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


def _channel(paths: Paths) -> str:
    return "beta" if read_preferences(paths.config).get("update_channel") == "beta" else "stable"


def latest(fetch: Callable[[], Json] | None = None, *, channel: str = "stable",
           skipped_beta: str = "", quick: bool = False) -> Json:
    """The latest release, from GitHub (or KIRA_UPDATE_RELEASE_URL)."""
    if fetch is not None:
        return fetch()
    releases = _releases()
    with releases.http_client(timeout=NOTICE_SECONDS if quick else None) as client:
        return dict(releases.channel_release(client, channel, edition(), releases.ubuntu_version(), skipped_beta))


def has_own_file(release: Json) -> bool:
    """Whether ``release`` has this edition's file for this system."""
    releases = _releases()
    return bool(releases.release_asset(release, releases.ubuntu_version(), edition()))


def check(paths: Paths, *, force: bool = False, now: float | None = None,
          fetch: Callable[[], Json] | None = None, quick: bool = False) -> Json:
    """``{"version", "url"}`` of a newer release, or {}; without ``force`` at most once a day.

    A version the person chose to skip in the window is not announced by the automatic check.
    """
    if _releases().macos_package():
        # A profile copied from another system may still have a cached notice.
        return {}
    now = time.time() if now is None else now
    channel = _channel(paths)
    state = read_state(paths)
    checked = state.get("checked_at") if state.get("channel", "stable") == channel else None
    if not force and isinstance(checked, (int, float)) and 0 <= now - checked < CHECK_SECONDS:
        found: Json = {"version": str(state.get("version") or ""), "url": str(state.get("url") or "")}
        if state.get("prerelease") is True:
            found["prerelease"] = True
    else:
        skipped = "" if force else str(read_preferences(paths.config).get("skipped_beta_version") or "")
        release = (_quick_release() if quick and channel == "stable" else
                   latest(fetch, channel=channel, skipped_beta=skipped, quick=quick))
        found = {"version": str(release.get("version") or ""), "url": str(release.get("url") or "")}
        if release.get("prerelease") is True:
            found["prerelease"] = True
        if not has_own_file(release):
            # A release without this edition's file for this system (its build failed, say):
            # nothing to install, so nothing to announce.
            found = {"version": "", "url": ""}
        _write_state(paths, {"checked_at": now, "channel": channel, **found})
    if _channel(paths) != channel or (found.get("prerelease") and channel != "beta"):
        return {}
    if not newer(found["version"]):
        return {}
    if not force:
        with contextlib.suppress(OSError, ValueError):
            key = "skipped_beta_version" if found.get("prerelease") else "skipped_update_version"
            if read_preferences(paths.config).get(key) == found["version"]:
                return {}
    return found


def notice_text(found: Json) -> str:
    if found.get("prerelease"):
        return tr("È disponibile la beta {version} di {product}. Per installarla esci e scrivi «kira update».",
                  product=product(), version=str(found["version"]))
    return tr("È disponibile {product} {version}: per aggiornare esci e scrivi «kira update».",
              product=product(), version=str(found.get("version") or "?"))


def _quick_release() -> Json:
    """The latest release for the start's notice: every phase of the request is short."""
    return latest(quick=True)


def _in_daemon_thread(work: Callable[[], Any]) -> asyncio.Future[Any]:
    """``work`` in a thread of its own that never delays the exit (unlike asyncio.to_thread,
    whose executor ``asyncio.run`` waits for when it closes)."""
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Any] = loop.create_future()

    def deliver(outcome: tuple[bool, Any]) -> None:
        if not future.done():
            if outcome[0]:
                future.set_result(outcome[1])
            else:
                future.set_exception(outcome[1])

    def body() -> None:
        try:
            outcome: tuple[bool, Any] = (True, work())
        except Exception as error:  # noqa: BLE001 - handed to the waiting coroutine
            outcome = (False, error)
        with contextlib.suppress(RuntimeError):  # the loop has closed: nobody waits any more
            loop.call_soon_threadsafe(deliver, outcome)

    threading.Thread(target=body, name="kira-update-notice", daemon=True).start()
    return future


async def startup_notice(paths: Paths) -> str:
    """The notice for the start of Kira Terminal, or "" (checks off, nothing new, no network).

    The check never delays the start nor the exit: a network that does not answer leaves
    it behind after NOTICE_SECONDS.
    """
    if not automatic_checks(paths):
        return ""
    try:
        found = await asyncio.wait_for(_in_daemon_thread(lambda: check(paths, quick=True)),
                                       NOTICE_SECONDS)
    except Exception:
        return ""  # a check that fails says nothing at the start; /aggiorna says why
    return notice_text(found) if found else ""


def command_text(paths: Paths, argument: str) -> tuple[str, str]:
    """/aggiorna: (text, level). «acceso»/«spento» turn the automatic check on or off."""
    from kira.terminal.settings import OFF_WORDS, ON_WORDS

    words = argument.strip().casefold().split()
    if words and words[0] in {"history", "cronologia"}:
        from kira.ui.update_receipts import history_text
        if len(words) == 1:
            return history_text(paths), "info"
        if len(words) != 2 or words[1] not in ON_WORDS | OFF_WORDS:
            return tr("Usa /aggiorna cronologia on oppure off."), "error"
        enabled = words[1] in ON_WORDS
        try:
            preferences = read_preferences(paths.config)
            preferences["update_history"] = enabled
            write_preferences(paths.config, preferences)
        except (OSError, ValueError):
            return tr("Impostazione non salvata."), "error"
        return (tr("Cronologia aggiornamenti attivata.") if enabled
                else tr("Cronologia aggiornamenti disattivata.")), "info"
    if _releases().macos_package():
        return tr("Non c'è un pacchetto di Kira per questo sistema."), "info"
    if words and words[0] in {"canale", "channel"}:
        if _releases().install_kind()[0] != "package":
            return tr("La scelta del canale richiede un pacchetto di Kira."), "info"
        if len(words) > 1:
            if len(words) != 2 or words[1] not in {"stable", "stabile", "beta"}:
                return tr("Usa /aggiorna canale stabile oppure /aggiorna canale beta."), "error"
            if updating.active(paths):
                return updating.message(), "error"
            try:
                preferences = read_preferences(paths.config)
                preferences["update_channel"] = "beta" if words[1] == "beta" else "stable"
                write_preferences(paths.config, preferences)
            except (OSError, ValueError):
                return tr("Impostazione non salvata."), "error"
        if _channel(paths) == "beta":
            return tr("Canale beta. Include anche le versioni stabili. Le beta richiedono conferma."), "info"
        return tr("Canale stabile. Kira propone solo versioni stabili più recenti di quella installata."), "info"
    word = argument.strip().casefold()
    if word.startswith("delta ") and word[6:].strip() in ON_WORDS | OFF_WORDS:
        if sys.platform != "win32" or _releases().install_kind()[0] != "package":
            return tr("Aggiornamenti differenziali disponibili solo per i pacchetti Windows."), "info"
        enabled = word[6:].strip() in ON_WORDS
        try:
            preferences = read_preferences(paths.config)
            preferences["delta_updates"] = enabled
            write_preferences(paths.config, preferences)
        except (OSError, ValueError):
            return tr("Impostazione non salvata."), "error"
        return (tr("Aggiornamenti differenziali attivati.") if enabled
                else tr("Aggiornamenti differenziali disattivati.")), "info"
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


def as_root() -> bool:
    """Running as root (often in a container, where sudo may not exist)."""
    return hasattr(os, "geteuid") and os.geteuid() == 0


def apt_command(package: Path, digest: str, *, root: bool = False) -> list[str]:
    return deb_install.command(package, digest, "terminal", elevate="" if root else "/usr/bin/sudo")


def window_open_text() -> str:
    # Kira started with the computer shows only its icon by the clock: that process counts as a window.
    return tr("Kira Desktop è aperta (finestra o icona vicino all'orologio): aggiornala dalla finestra "
              "(Impostazioni → Dati locali → Aggiornamenti), oppure chiudila e riprova.")


async def _windows_connected(paths: Paths) -> int:
    """How many windows of Kira Desktop use the running service (0 if none answers)."""
    from kira.client import Client
    from kira.domain.contracts import KiraError

    client = Client(paths)
    try:
        await asyncio.wait_for(client.connect(same_version=False), 10)
        counts = (await client.request("service.clients", {}, timeout=10)).get("clients", {})
    except (OSError, ConnectionError, TimeoutError, KiraError, AttributeError):
        return 0  # nothing running, or a service from before the count: the stop decides
    finally:
        await client.close()
    windows = counts.get("window") if isinstance(counts, dict) else 0
    return windows if type(windows) is int and windows > 0 else 0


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
            await client.request("database.backup", {"kind": "update"}, timeout=300)
        # A service of another version may not know the field that names who asked. With it,
        # the service refuses while a window of Kira Desktop is connected (WINDOW_OPEN).
        await client.request("service.shutdown", {"origin": "update"} if same else {}, timeout=30)
    except KiraError as error:
        if error.code == "BUSY":
            return tr("Kira sta lavorando: aggiorna quando ha finito. Non ho cambiato nulla.")
        if error.code == "WINDOW_OPEN":
            return window_open_text()
        return tr("Il servizio di Kira non si è fermato ({reason}): non ho cambiato nulla.", reason=str(error))
    except (OSError, ConnectionError, TimeoutError):
        pass
    finally:
        await client.close()
    return ""


def main(*, ask: Callable[[str], str] | None = None, paths: Paths | None = None,
         fetch: Callable[[], Json] | None = None,
         prepare: Callable[[Json, str, Path, str], tuple[Path, str]] | None = None,
         run: Callable[[list[str]], int] | None = None,
         start_installer: Callable[[Path], int | None] | None = None,
         stop: Callable[[Paths], str] | None = None,
         windows: Callable[[Paths], int] | None = None) -> int:
    """``kira update``: check, download and verify, then install after a confirmation.

    In Kira Desktop with a window connected nothing is installed: the window updates itself.
    From the stop of the service to the end of apt or of the installer the profile is marked
    as updating (:mod:`kira.domain.updating`): no window and no other ``kira`` starts the
    service again meanwhile.
    """
    releases = _releases()
    paths = paths or Paths.from_env()
    if updating.active(paths):
        # One update at a time: another «kira update», or the window, is updating Kira now.
        _say(updating.message(), error=True)
        return 1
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
    if edition() == DESKTOP and (windows or _windows_open)(paths):
        # The window updates Kira Desktop itself, and would start the service again meanwhile.
        _say(window_open_text(), error=True)
        return 1
    _say(tr("Controllo gli aggiornamenti di {product}…", product=product()))
    channel = _channel(paths)
    try:
        release = latest(fetch, channel=channel)
    except Exception as error:
        _say(_failure(error), error=True)
        return 1
    with contextlib.suppress(OSError):
        _write_state(paths, {"checked_at": time.time(), "channel": channel,
                             "prerelease": bool(release.get("prerelease")), "version": str(release.get("version") or ""),
                             "url": str(release.get("url") or "")})
    if channel != _channel(paths) or (release.get("prerelease") and channel != "beta"):
        _say(tr("Canale cambiato. Cerca aggiornamenti per vedere le versioni disponibili."), error=True)
        return 1
    if not newer(release.get("version")):
        _say(tr("{product} è aggiornata: versione {version}.", product=product(), version=__version__))
        return 0
    _say(tr("È disponibile {product} {version} (ora hai la {current}).", product=product(),
            version=str(release["version"]), current=__version__))
    if release.get("prerelease"):
        _say(tr("Versione beta in prova. Potrebbe contenere errori."))
    _say(tr("Scarico il pacchetto e ne verifico la firma…"))
    cache = paths.data / "updates"
    try:
        # The file, and the checksum the signature vouches for: what apt or the installer
        # gets is checked against that one right before it runs.
        if prepare is not None:
            package, digest = prepare(release, version_id, cache, edition())
        else:
            with releases.http_client() as client:
                delta_root = None
                if version_id == "windows":
                    with contextlib.suppress(OSError, ValueError):
                        if read_preferences(paths.config).get("delta_updates") is True:
                            delta_root = root
                package, digest = releases.prepare_package(client, release, version_id, cache, edition(),
                                                           delta_root=delta_root)
    except Exception as error:
        _say(_failure(error) if isinstance(error, releases.UpdateError)
             else tr("Download non riuscito: non installo nulla."), error=True)
        return 1
    if _channel(paths) != channel:
        _say(tr("Canale cambiato. Cerca aggiornamenti per vedere le versioni disponibili."), error=True)
        return 1
    _say(tr("Firma e impronta verificate: {path}", path=str(package)))
    def record() -> None:
        from kira.ui.update_receipts import record as receipt
        receipt(paths, release, digest)

    if sys.platform == "win32":
        return _windows(package, digest, ask, paths, start_installer, stop, record, channel)
    return _linux(package, digest, ask, paths, run, stop, record, channel)


def _windows_open(paths: Paths) -> int:
    return asyncio.run(_windows_connected(paths))


def _stop(paths: Paths, stop: Callable[[Paths], str] | None) -> str:
    """Mark the profile as updating, then stop the service; the mark goes if the stop is refused."""
    if updating.active(paths):
        return updating.message()  # another update started meanwhile: it keeps its mark
    updating.begin(paths)
    try:
        refused = stop(paths) if stop is not None else asyncio.run(_stop_service(paths))
    except BaseException:
        updating.end(paths)
        raise
    if refused:
        updating.end(paths)
    return refused


def _unchanged(package: Path, digest: str) -> str:
    """"" when the verified file is still the one verified, else why nothing is installed."""
    releases = _releases()
    try:
        releases.still_verified(package, digest)
    except releases.UpdateError as error:
        return str(error)
    return ""


def _linux(package: Path, digest: str, ask: Callable[[str], str] | None, paths: Paths,
           run: Callable[[list[str]], int] | None, stop: Callable[[Paths], str] | None,
           record: Callable[[], None], channel: str) -> int:
    root = as_root()
    command = apt_command(package, digest, root=root)
    shown = deb_install.displayed(command, package)
    if (ask is None and not interactive()) or (not root and shutil.which("/usr/bin/sudo") is None):
        _say(tr("Per installarlo esegui:"))
        _say(f"  kira stop-service\n  {shown}")
        return 0
    _say(tr("Installo con questo comando:") if root
         else tr("Installo con questo comando (ti chiede la password del tuo utente):"))
    _say(f"  {shown}")
    if not _confirm(tr("Procedo?"), ask):
        _say(tr("Aggiornamento annullato: non ho cambiato nulla. Il file verificato resta in {path}.",
                path=str(package)))
        return 0
    if _channel(paths) != channel:
        _say(tr("Canale cambiato. Cerca aggiornamenti per vedere le versioni disponibili."), error=True)
        return 1
    refused = _stop(paths, stop)
    if refused:
        _say(refused, error=True)
        return 1
    changed = _unchanged(package, digest)
    if changed:
        updating.end(paths)
        _say(changed, error=True)
        return 1
    try:
        with deb_install.package_input(package) as source:
            code = run(command) if run is not None else subprocess.run(command, stdin=source, check=False).returncode
    except OSError:
        _say(tr("Download non riuscito: non installo nulla."), error=True)
        return 1
    finally:
        updating.end(paths)  # apt has finished, well or not: the service may start again
    if code != 0:
        _say(tr("L'installazione non è riuscita (codice {code}). Kira è rimasta com'era.", code=code), error=True)
        return 1
    record()
    _say(tr("Fatto: {product} è aggiornata. Riapri Kira Terminal con «kira».", product=product()))
    return 0


def _windows(package: Path, digest: str, ask: Callable[[str], str] | None, paths: Paths,
             start_installer: Callable[[Path], None] | None, stop: Callable[[Paths], str] | None,
             record: Callable[[], None], channel: str) -> int:
    if ask is None and not interactive():
        _say(tr("Per installarlo avvia il programma di installazione verificato:"))
        _say(f"  {package}")
        return 0
    if not _confirm(tr("Avvio il programma di installazione? {product} si chiude e si aggiorna.",
                       product=product()), ask):
        _say(tr("Aggiornamento annullato: non ho cambiato nulla. Il file verificato resta in {path}.",
                path=str(package)))
        return 0
    if _channel(paths) != channel:
        _say(tr("Canale cambiato. Cerca aggiornamenti per vedere le versioni disponibili."), error=True)
        return 1
    refused = _stop(paths, stop)
    if refused:
        _say(refused, error=True)
        return 1
    changed = _unchanged(package, digest)
    if changed:
        updating.end(paths)
        _say(changed, error=True)
        return 1
    try:
        installer = (start_installer or _releases().start_windows_installer)(package)
    except OSError as error:
        updating.end(paths)
        _say(tr("L'installazione non è riuscita: {error}", error=type(error).__name__), error=True)
        return 1
    record()
    # The installer holds the mark from now on: it ends when the installer has finished.
    if isinstance(installer, int) and installer > 0:
        updating.begin(paths, installer)
    else:
        updating.end(paths)
    _say(tr("Il programma di installazione aggiorna {product}: quando ha finito, riapri Kira Terminal.",
            product=product()))
    return 0
