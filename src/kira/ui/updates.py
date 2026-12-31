"""Kira updates itself on request: release checks, verified downloads and a clean restart.

The release functions, without Qt, are in :mod:`kira.ui.releases`; this module is the
window's side of them.

A package install follows the public releases: the package for this Ubuntu
version is downloaded, the signature of SHA256SUMS is checked with the key built
into Kira, and the package is installed with the system password prompt or with
a command the user runs. A source checkout follows its own branch with git and
uv. Nothing changes while work runs: Kira makes a consistent backup and the
service must stop cleanly before anything is replaced.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from kira import __version__
from kira.domain import deb_install, updating
from kira.domain.edition import edition
from kira.ui.preferences import read_preferences
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property
# The release functions, without Qt, are always called through their module: a test that
# replaces one replaces the only name the window uses (no copy of it lives here).
from kira.ui import releases, update_receipts
from kira.ui.releases import REPOSITORY, UpdateError, parse_version

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]
FIRST_CHECK_DELAY_MS = 8000
CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000
STEPS = ("prepare", "backup", "stop", "install", "restart")


class Updates(QObject):
    """Update checks and the guided update; exposed to QML as 'updates'."""

    changed = Signal()
    _finished = Signal(object)

    def __init__(self, workspace: Workspace, parent: QObject | None = None, *,
                 kind: tuple[str, Path | None] | None = None) -> None:
        super().__init__(parent)
        self._workspace = workspace
        self._kind, self._root = kind or releases.install_kind()
        self._manual_only = releases.macos_package(self._kind)
        self._channel = "beta" if self.betaEnabled else "stable"
        self._state = "idle"
        self._latest: Json = {}
        self._message = ""
        self._manual_command = ""
        self._steps: dict[str, str] = {}
        self._last_checked = ""
        self._package: Path | None = None
        self._package_digest = ""
        self._generation = 0
        self._downloading = False
        self._ready_version = ""
        self._last_exit = str(workspace.uiPreferences.get("last_exit_install", ""))
        self._deferred = ""
        self._continue_quit: Callable[[], None] | None = None
        self._exit_timer = QTimer(self)
        self._exit_timer.setSingleShot(True)
        self._exit_timer.timeout.connect(self._exit_timeout)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_INTERVAL_MS)
        self._timer.timeout.connect(self._automatic_check)
        self._finished.connect(self._deliver)
        # A slot, so the connection ends with this object when its engine is recreated.
        workspace.preferencesChanged.connect(self._preferences_changed)

    @Slot()
    def _preferences_changed(self) -> None:
        channel = "beta" if self.betaEnabled else "stable"
        if channel != self._channel and self._state not in {"updating", "manual"}:
            self._channel = channel
            self._generation += 1
            self._latest = {}
            self._steps = {}
            self._last_checked = self._ready_version = self._deferred = ""
            self._set(state="idle", message=tr("Canale cambiato. Cerca aggiornamenti per vedere le versioni disponibili."))
            return
        self.changed.emit()

    @qt_property(bool, notify=changed)
    def betaEnabled(self) -> bool:
        return self.kind == "package" and self._workspace.uiPreferences.get("update_channel") == "beta"

    @qt_property(bool, notify=changed)
    def betaOffer(self) -> bool:
        return self._latest.get("prerelease") is True

    @Slot(bool)
    def setBetaEnabled(self, enabled: bool) -> None:
        if self.kind == "package" and self._state not in {"updating", "manual"}:
            self._workspace.setUiPreference("update_channel", "beta" if enabled else "stable")

    def _channel_current(self) -> bool:
        """A separate Terminal may have changed the profile since this window opened."""
        if self.kind != "package":
            return True
        channel = read_preferences(self._workspace.paths.config)["update_channel"]
        if channel == self._channel:
            return True
        if self._state not in {"updating", "manual"}:
            self._workspace.refresh_update_channel(str(channel))
            if self._channel != channel:
                self._preferences_changed()
        return False

    def _skip_key(self) -> str:
        return "skipped_beta_version" if self.betaOffer else "skipped_update_version"

    # Background work and its delivery on the GUI thread.

    def _run(self, kind: str, work: Callable[[], Any]) -> None:
        generation = self._generation

        def body() -> None:
            try:
                outcome: tuple[bool, Any] = (True, work())
            except Exception as error:  # reported to the user, never raised in a thread
                outcome = (False, error)
            try:
                self._finished.emit((kind, generation, outcome))
            except RuntimeError:
                pass

        threading.Thread(target=body, name=f"kira-update-{kind}", daemon=True).start()

    @Slot(object)
    def _deliver(self, message: tuple[str, int, tuple[bool, Any]]) -> None:
        kind, generation, (ok, value) = message
        if kind in {"auto", "check", "prefetch"}:
            self._channel_current()
        if generation != self._generation:
            if kind == "prefetch":
                # Skip invalidates the offer, but its transfer may still be finishing.
                self._downloading = False
                self.changed.emit()
            return
        if kind in {"check", "auto"}:
            self._checked(ok, value, automatic=kind == "auto")
        elif kind == "prefetch":
            self._downloading = False
            if ok:
                self._ready_version = self.latestVersion
                self._set(message=tr("Download verificato. Scegli quando installare."))
            else:
                self._set(message=tr("Download in background non riuscito. Riprova con Aggiorna ora."))
        elif kind == "prepare":
            self._prepared(ok, value)
        elif kind == "install":
            self._installed(ok, value)

    # Properties read by QML.

    @qt_property(str, notify=changed)
    def state(self) -> str:
        return self._state

    @qt_property(str, notify=changed)
    def kind(self) -> str:
        # Use the existing manual-update hint in Settings for a preview bundle.
        return "other" if self._manual_only else self._kind

    @qt_property(bool, notify=changed)
    def enabled(self) -> bool:
        return not self._manual_only and bool(self._workspace.uiPreferences.get("check_updates", True))

    @qt_property(bool, notify=changed)
    def telemetryEnabled(self) -> bool:
        return bool(self._workspace.uiPreferences.get("anonymous_telemetry", True))

    @qt_property(str, notify=changed)
    def currentVersion(self) -> str:
        return __version__

    @qt_property(str, notify=changed)
    def latestVersion(self) -> str:
        return str(self._latest.get("version", ""))

    @qt_property(str, notify=changed)
    def notes(self) -> str:
        return str(self._latest.get("notes", ""))

    @qt_property(str, notify=changed)
    def notesUrl(self) -> str:
        return str(self._latest.get("url", f"https://github.com/{REPOSITORY}/releases"))

    @qt_property(str, notify=changed)
    def message(self) -> str:
        return self._message

    @qt_property(str, notify=changed)
    def manualCommand(self) -> str:
        return self._manual_command

    @qt_property(str, notify=changed)
    def lastChecked(self) -> str:
        return self._last_checked

    @qt_property(bool, notify=changed)
    def available(self) -> bool:
        return self._state in {"available", "failed", "manual"} and bool(self._latest)

    @qt_property(bool, notify=changed)
    def canInstall(self) -> bool:
        return not self._downloading and self.kind in {"package", "source"} and self._state in {"available", "failed"}

    @qt_property(bool, notify=changed)
    def downloading(self) -> bool:
        return self._downloading

    @qt_property(bool, notify=changed)
    def prefetchEnabled(self) -> bool:
        return (self.kind == "package" and self.enabled
                and self._workspace.uiPreferences.get("prefetch_updates") is True)

    @Slot(bool)
    def setPrefetchEnabled(self, enabled: bool) -> None:
        if self.kind == "package":
            if not enabled and self.installOnExit:
                self.setInstallOnExit(False)
            self._workspace.setUiPreference("prefetch_updates", enabled)
            if enabled and self._state == "available":
                self._prefetch()

    @qt_property(bool, notify=changed)
    def supportsExitInstall(self) -> bool:
        return self.kind == "package" and sys.platform == "win32"

    @qt_property(bool, notify=changed)
    def deltaEnabled(self) -> bool:
        return self.supportsExitInstall and self._workspace.uiPreferences.get("delta_updates") is True

    @Slot(result=str)
    def historyText(self) -> str:
        return update_receipts.history_text(self._workspace.paths)

    @Slot(bool)
    def setDeltaEnabled(self, enabled: bool) -> None:
        if self.supportsExitInstall:
            self._workspace.setUiPreference("delta_updates", enabled)

    @qt_property(bool, notify=changed)
    def installOnExit(self) -> bool:
        return (self.supportsExitInstall and self.prefetchEnabled
                and self._workspace.uiPreferences.get("install_on_exit") is True)

    @qt_property(str, notify=changed)
    def lastExitResult(self) -> str:
        if not self.supportsExitInstall or not self._last_exit:
            return ""
        if self._last_exit == __version__:
            return tr("Aggiornamento all’uscita riuscito. Versione {version} in uso.", version=self._last_exit)
        target, current = parse_version(self._last_exit), parse_version(__version__)
        if target and current and target > current:
            return tr("La versione {version} non è stata installata all’uscita. Riprova con Aggiorna ora.",
                      version=self._last_exit)
        return ""

    @qt_property(bool, notify=changed)
    def readyOnExit(self) -> bool:
        return (self.installOnExit and not self.betaOffer and self._state == "available" and not self._downloading
                and bool(self._ready_version) and self._ready_version == self.latestVersion
                and self.latestVersion not in {self._deferred, self._last_exit} and not self._latest.get("blocked")
                and self.latestVersion != self._workspace.uiPreferences.get("skipped_update_version"))

    @Slot(bool)
    def setInstallOnExit(self, enabled: bool) -> None:
        if self.supportsExitInstall and (not enabled or self.prefetchEnabled):
            self._workspace.setUiPreference("install_on_exit", enabled)
            if enabled:
                self._deferred = ""
            self.changed.emit()

    @Slot()
    def defer(self) -> None:
        if self._state == "available":
            self._deferred = self.latestVersion
            self.changed.emit()

    def before_quit(self, resume: Callable[[], None]) -> bool:
        """Only an already verified download may delay a user-requested exit."""
        if (not self.readyOnExit or not self._channel_current()
                or updating.active(self._workspace.paths) or not self._workspace.connected):
            return False
        self._continue_quit = resume
        self._exit_timer.start(8000)
        self.install()
        return True

    def _exit_timeout(self) -> None:
        if self._continue_quit is not None:
            self._generation += 1
            step = next((name for name, state in self._steps.items() if state == "running"), "prepare")
            self._fail(step, tr("Aggiornamento rimandato."), resume_service=step == "stop")

    def _prefetch(self) -> None:
        if (not self.prefetchEnabled or self._downloading or not self._latest
                or self.latestVersion == self._workspace.uiPreferences.get(self._skip_key())
                or self._latest.get("blocked") or updating.active(self._workspace.paths)):
            return
        release = dict(self._latest)
        version_id = releases.ubuntu_version()
        paths = self._workspace.paths
        cache = paths.data / "updates"
        delta_root = self._root if self.deltaEnabled else None
        self._downloading = True
        self._set(message=tr("Scarico e verifico l’aggiornamento. Puoi continuare a lavorare."))

        def work() -> releases.Prepared:
            with releases.http_client() as client:
                prepared = releases.prepare_package(client, release, version_id, cache, edition(),
                                                    background=True, delta_root=delta_root)
            updating.prune_prefetch(paths, prepared.path)
            return prepared

        self._run("prefetch", work)

    @qt_property("QVariantList", notify=changed)
    def steps(self) -> list[Json]:
        labels = {"backup": tr("Backup del database"),
                  "prepare": tr("Download e verifica della firma") if self._kind == "package"
                  else tr("Controllo dei sorgenti"),
                  "stop": tr("Arresto del servizio quando è inattivo"),
                  "install": tr("Installazione"), "restart": tr("Riavvio di Kira")}
        return [{"key": key, "label": labels[key], "status": self._steps.get(key, "pending")} for key in STEPS]

    # Checking.

    def startAutomaticChecks(self) -> None:
        """Called by the application launch only; tests never reach the network."""
        if self._manual_only:
            return
        QTimer.singleShot(FIRST_CHECK_DELAY_MS, self._automatic_check)
        self._timer.start()

    @Slot()
    def _automatic_check(self) -> None:
        if self.enabled and not self._downloading and self._state in {"idle", "current", "error", "available"}:
            self._check(automatic=True)

    @Slot()
    def check(self) -> None:
        if not self._downloading and self._state not in {"updating", "checking", "manual"}:
            self._check(automatic=False)

    def _check(self, *, automatic: bool) -> None:
        if self._manual_only:
            self._set(state="error", message=tr("Non c'è un pacchetto di Kira per questo sistema."))
            return
        self._channel_current()
        channel = self._channel
        skipped = str(self._workspace.uiPreferences.get("skipped_beta_version") or "") if automatic else ""
        self._generation += 1
        self._set(state="checking", message="")
        # KIRA_NETWORK=local (the tests): no ping and no request beyond this computer.
        ping_enabled = self.telemetryEnabled and not releases.local_network_only()
        data_dir = self._workspace.paths.data
        kind = self._kind
        if self._kind == "source" and self._root is not None:
            root = self._root

            def source_work() -> Json:
                if ping_enabled:
                    releases.ping_telemetry(data_dir, kind)
                return releases.source_status(root)

            self._run("auto" if automatic else "check", source_work)
        else:
            def work() -> Json:
                if ping_enabled:
                    releases.ping_telemetry(data_dir, kind)
                with releases.http_client() as client:
                    return releases.channel_release(client, channel, edition(), releases.ubuntu_version(), skipped)
            self._run("auto" if automatic else "check", work)

    def _checked(self, ok: bool, value: Any, *, automatic: bool) -> None:
        self._ready_version = ""
        self._last_checked = time.strftime("%Y-%m-%d %H:%M")
        if not ok:
            if self._latest and self.kind == "package" and not self.betaOffer:
                self._set(state="available", message=tr("Controllo non riuscito. Mostro l’ultima versione rilevata."))
                return
            self._latest = {}
            message = str(value) if isinstance(value, UpdateError) else tr("Controllo degli aggiornamenti non riuscito.")
            self._set(state="error", message=message)
            return
        if self._kind == "source":
            newer = value["behind"] > 0
            release = {"version": value["version"], "notes": value["notes"], "url": "",
                       "upstream": value["upstream"], "behind": value["behind"]}
            if newer and value["dirty"]:
                release["blocked"] = tr("Ci sono modifiche non salvate nella cartella dei sorgenti.")
        else:
            current, latest = parse_version(__version__), parse_version(value["version"])
            newer = bool(current and latest and latest > current)
            release = value
        beta = release.get("prerelease") is True
        if beta and not self.betaEnabled:
            self._latest = {}
            self._set(state="error", message=tr("Il canale stabile non accetta versioni beta."))
            return
        skipped = self._workspace.uiPreferences.get("skipped_beta_version" if beta else "skipped_update_version", "")
        if not newer or (automatic and self._kind != "source" and release["version"] == skipped):
            self._latest = {}
            self._set(state="current", message=tr("Kira è aggiornata."))
            return
        self._latest = release
        self._set(state="available", message=str(release.get("blocked", "")))
        if automatic:
            self._prefetch()

    @Slot()
    def skip(self) -> None:
        if self._state != "available":
            return
        self._generation += 1
        if self._latest and self._kind != "source":
            self._workspace.setUiPreference(self._skip_key(), self.latestVersion)
        self._latest = {}
        self._set(state="idle", message="")

    @Slot(bool)
    def setEnabled(self, enabled: bool) -> None:
        if self._manual_only:
            self.changed.emit()
            return
        if not enabled and self.installOnExit:
            self.setInstallOnExit(False)
        self._workspace.setUiPreference("check_updates", bool(enabled))

    @Slot(bool)
    def setTelemetryEnabled(self, enabled: bool) -> None:
        self._workspace.setUiPreference("anonymous_telemetry", bool(enabled))

    @Slot()
    def copyCommand(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None and self._manual_command:
            clipboard.setText(self._manual_command)

    # The guided update: prepare, backup, stop when idle, install, restart. The backup comes
    # after the download and its signature: only the automatic backups of updates that really
    # start count among the last three that Kira keeps, so failed downloads never push out a
    # good one.

    @Slot()
    def install(self) -> None:
        if not self.canInstall or self._latest.get("blocked") or not self._channel_current():
            return
        if not self._workspace.connected:
            self._set(state="failed", message=tr("Attendi che il servizio sia collegato, poi riprova."))
            return
        if updating.active(self._workspace.paths):
            # One update at a time: a «kira update» (or another window) is updating Kira now.
            self._fail("prepare", updating.message())
            return
        self._generation += 1
        self._steps = {"prepare": "running"}
        self._set(state="updating", message="")
        if self._kind == "package":
            release = dict(self._latest)
            version_id = releases.ubuntu_version()
            cache = self._workspace.paths.data / "updates"

            delta_root = self._root if self.deltaEnabled else None
            on_exit = self._continue_quit is not None

            def work() -> tuple[Path, str]:
                if release.get("prerelease"):
                    if on_exit:
                        raise UpdateError(tr("Aggiornamento rimandato."))
                    # Never use an old preview listing once a beta has been withdrawn.
                    with releases.http_client() as client:
                        current = releases.channel_release(client, "beta", edition(), version_id)
                        if current["version"] != release["version"] or not current.get("prerelease"):
                            raise UpdateError(tr("La beta è cambiata. Cerca di nuovo gli aggiornamenti."))
                        return releases.prepare_package(client, current, version_id, cache, edition(), delta_root=delta_root)
                if on_exit:
                    with releases.http_client(timeout=2.0) as client:
                        current = releases.latest_release(client)
                        if current["version"] != release["version"]:
                            raise UpdateError(tr("Aggiornamento rimandato."))
                        return releases.prepare_package(client, current, version_id, cache, edition(),
                                                        background=True, cached_only=True, delta_root=delta_root)
                # The file and its signed checksum: checked again right before it is installed.
                with releases.http_client() as client:
                    if delta_root is not None:
                        return releases.prepare_package(client, release, version_id, cache, edition(), delta_root=delta_root)
                    package, digest = releases.prepare_package(client, release, version_id, cache, edition())
                return package, digest
            self._run("prepare", work)
        else:
            root = self._root
            assert root is not None

            def check() -> Json:
                status = releases.source_status(root)
                if status["dirty"]:
                    raise UpdateError(tr("Ci sono modifiche non salvate nella cartella dei sorgenti: non aggiorno."))
                if not status["fast_forward"]:
                    raise UpdateError(tr("Il ramo locale si è separato da quello remoto: aggiornalo con git."))
                return status
            self._run("prepare", check)

    def _prepared(self, ok: bool, value: Any) -> None:
        if not ok:
            self._fail("prepare", str(value) if isinstance(value, UpdateError) else tr("Preparazione non riuscita."))
            return
        if not self._channel_current():
            self._fail("prepare", tr("Aggiornamento rimandato."))
            return
        if isinstance(value, tuple):
            self._package, self._package_digest = value
        if updating.active(self._workspace.paths):
            # Another update started while this one was being prepared: it goes first.
            self._fail("prepare", updating.message())
            return
        if self._continue_quit is not None and not self.installOnExit:
            self._fail("prepare", tr("Aggiornamento rimandato."))
            return
        self._steps.update(prepare="done", backup="running")
        self.changed.emit()
        self._workspace.flushDrafts()
        generation = self._generation
        self._workspace.client.request(
            "database.backup", {"kind": "update"},
            lambda result: self._backed_up(result) if generation == self._generation else None,
            lambda error: self._backup_failed(error) if generation == self._generation else None)

    def _backup_failed(self, error: Json) -> None:
        self._fail("backup", tr("Backup non riuscito: {error}", error=str(error.get("message", ""))))

    def _backed_up(self, result: Json) -> None:
        if not self._channel_current() or (
                self._continue_quit is not None and (not self.installOnExit or self._workspace.desktop.working)):
            self._fail("backup", tr("Aggiornamento rimandato."))
            return
        if updating.active(self._workspace.paths):
            # Another update started during the backup: it goes first.
            self._fail("backup", updating.message())
            return
        self._steps.update(backup="done", stop="running")
        self._set(message=tr("Backup coerente creato: {path}", path=str(result.get("path", ""))))
        # From here the service is meant to stop: it must not be restarted meanwhile, by this
        # window or by any other client of the profile (another window, a «kira»).
        self._workspace.holdService(True)
        marked = self._mark_updating(True)
        if self._continue_quit is not None and not marked:
            self._workspace.holdService(False)
            self._fail("stop", tr("Aggiornamento rimandato."))
            return
        generation = self._generation
        self._workspace.client.request(
            "service.shutdown", {},
            lambda result: self._stopped(result) if generation == self._generation else None,
            lambda error: self._stop_refused(error) if generation == self._generation else None)

    def _mark_updating(self, on: bool, pid: int | None = None) -> bool:
        try:
            if on:
                updating.begin(self._workspace.paths, pid)
            else:
                updating.end(self._workspace.paths)
        except OSError:
            return False  # the window holds its own service, but another client could restart it
        return True

    def _stop_refused(self, error: Json) -> None:
        self._mark_updating(False)
        self._workspace.holdService(False)
        reason = str(error.get("message", ""))
        self._fail("stop", tr("Il servizio ha lavoro in corso e non si è fermato, quindi non ho cambiato nulla. "
                              "Riprova quando ha finito. ({reason})", reason=reason))

    def _stopped(self, _result: Json) -> None:
        self._exit_timer.stop()
        if not self._channel_current() or (self._continue_quit is not None and not self.installOnExit):
            self._fail("stop", tr("Aggiornamento rimandato."), resume_service=True)
            return
        self._steps.update(stop="done", install="running")
        self.changed.emit()
        if self._kind == "package":
            on_exit = self._continue_quit is not None
            package, digest = self._package, self._package_digest
            assert package is not None

            def work() -> str:
                releases.still_verified(package, digest)
                if sys.platform == "win32":
                    # The running Kira holds its own files open: the installer replaces them
                    # after this Kira has closed. Only a manual update relaunches it.
                    try:
                        # The installer holds «updating» until it has finished.
                        pid = (releases.start_windows_installer(package, on_exit=True) if on_exit
                               else releases.start_windows_installer(package))
                        self._mark_updating(True, pid)
                    except OSError as error:
                        raise UpdateError(tr("L'installazione non è riuscita: {error}",
                                             error=type(error).__name__)) from error
                    return "handoff"
                if shutil.which("/usr/bin/pkexec") is None:
                    return "manual"
                argv = deb_install.command(package, digest, "gui", elevate="/usr/bin/pkexec")
                with deb_install.package_input(package) as source:
                    completed = subprocess.run(argv, stdin=source, capture_output=True, text=True,
                                               timeout=1800, check=False)
                # 126/127: the prompt was dismissed or no agent can show it.
                if completed.returncode in {126, 127}:
                    return "manual"
                if completed.returncode != 0:
                    detail = (completed.stderr or completed.stdout).strip().splitlines()[-1:] or [""]
                    raise UpdateError(tr("L'installazione non è riuscita: {error}", error=detail[0][:200]))
                return "installed"
            self._run("install", work)
        else:
            root = self._root
            assert root is not None
            extras = releases.source_extras()

            def apply() -> str:
                releases.apply_source(root, extras)
                return "installed"
            self._run("install", apply)

    def _installed(self, ok: bool, value: Any) -> None:
        if not ok:
            # The previous version stays installed: its service starts again.
            self._fail("install", str(value) if isinstance(value, UpdateError) else tr("Installazione non riuscita."),
                       resume_service=True)
            return
        if self._kind == "package" and value in ("handoff", "installed"):
            update_receipts.record(self._workspace.paths, self._latest, self._package_digest)
        if value == "handoff":
            if self._continue_quit is not None:
                self._continue_quit = None
                # The next launch confirms the version. Never loop on a failed silent install.
                self._workspace.setUiPreference("last_exit_install", self.latestVersion)
                QCoreApplication.exit(0)
                return
            self._steps.update(install="done", restart="running")
            self._set(message=tr("Kira si chiude: il programma di installazione aggiorna i file e la riapre."))
            QCoreApplication.exit(0)
            return
        if value == "manual":
            self._steps.update(install="manual")
            assert self._package is not None
            argv = deb_install.command(self._package, self._package_digest, "terminal", elevate="/usr/bin/sudo")
            self._manual_command = deb_install.displayed(argv, self._package)
            self._set(state="manual", message=tr("Kira non può chiedere la password da qui. Esegui il comando "
                                                 "nel terminale, poi premi «Riavvia Kira»."))
            return
        self._steps.update(install="done", restart="running")
        self.changed.emit()
        self.restart()

    def _fail(self, step: str, message: str, *, resume_service: bool = False) -> None:
        self._steps[step] = "failed"
        if resume_service:
            self._mark_updating(False)
            self._workspace.holdService(False)
        self._exit_timer.stop()
        resume, self._continue_quit = self._continue_quit, None
        self._set(state="failed", message=message)
        if resume is not None:
            resume()

    @Slot()
    def resume(self) -> None:
        """Leave the manual install for later: the installed service starts again."""
        if self._state != "manual":
            return
        self._manual_command = ""
        self._steps = {}
        self._mark_updating(False)
        self._workspace.holdService(False)
        self._set(state="available", message="")

    @Slot()
    def restart(self) -> None:
        """Start the installed Kira again and leave; the new interface starts the service."""
        if self._manual_only:
            return
        self._mark_updating(False)
        if self._kind == "source" and self._root is not None:
            program, arguments, directory = sys.executable, ["-I", "-m", "kira"], str(self._root)
        elif sys.platform == "win32":
            if getattr(sys, "frozen", False):
                program, arguments, directory = sys.executable, [], str(Path.home())
            else:
                win_root = self._root or Path(sys.executable).resolve().parents[2]
                launcher = win_root / "launch_kira.pyw"
                if launcher.is_file():
                    program, arguments, directory = sys.executable, ["-I", str(launcher)], str(win_root)
                else:
                    program, arguments, directory = sys.executable, ["-I", "-m", "kira"], str(Path.home())
        else:
            program = "/usr/bin/kira-desktop"
            arguments, directory = [], str(Path.home())
        started, _pid = QProcess.startDetached(program, arguments, directory)
        if not started:
            self._workspace.holdService(False)
            self._set(state="failed", message=tr("Non sono riuscito a riavviare Kira: aprila di nuovo dal menu."))
            return
        QCoreApplication.exit(0)

    def _set(self, *, state: str | None = None, message: str | None = None) -> None:
        if state is not None:
            self._state = state
        if message is not None:
            self._message = message
        self.changed.emit()
