"""Settings → Connections: the Kira Local (preview) switch, its idle time, its engine and Kira Tune.

The service sends Kira Tune's plan as stable codes with numbers (``LoadPlan.to_dict()``);
the sentences, in the interface language, are written here: the KIRA LOCAL (PREVIEW) row of a chat
(start, warnings, «do not start» with the alternatives) and the Settings panel.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from kira.backends.kira_local import BACKEND, DEFAULT_IDLE_MINUTES
from kira.ui.metrics import decimal
from kira.ui.presentation import join_ui, tr
from kira.ui.qt_properties import qt_property
from kira.ui.service_errors import local_engine_error_summary, service_error_text

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

Json = dict[str, Any]
GIB = 1024 ** 3
TUNE_POLL_MS = 1000


def megabytes(value: Any) -> str:
    return f"{value / 1_000_000:.0f}" if isinstance(value, int) and value >= 0 else "?"


def gigabytes(value: Any) -> str:
    """GB as Windows shows them (powers of 1024), one decimal."""
    return decimal(value / GIB, 1) if isinstance(value, int) and not isinstance(value, bool) else "?"


def speed(value: Any) -> str:
    return decimal(float(value), 1) if isinstance(value, (int, float)) and not isinstance(value, bool) else "?"


def plan_note_text(note: Any) -> str | None:
    """One warning of the load plan, or None for the purely technical ones."""
    if not isinstance(note, dict):
        return None
    code = note.get("code")
    if code == "context_reduced":
        return tr("Contesto ridotto da {requested} a {context} token: di più non entra nella memoria della GPU.",
                  requested=str(note.get("requested", "?")), context=str(note.get("context", "?")))
    if code == "context_capped_by_model":
        return tr("Contesto limitato a {context} token, il massimo del modello.", context=str(note.get("context", "?")))
    if code == "projector_in_ram":
        return tr("Il proiettore delle immagini ({size} GB) resta in RAM per lasciare la GPU al modello: le immagini "
                  "funzionano, più lentamente.", size=gigabytes(note.get("bytes")))
    if code == "partial_offload":
        return tr("Solo {gpu_layers} strati su {layers} entrano nella GPU: il resto gira sul processore, più lentamente.",
                  gpu_layers=str(note.get("gpu_layers", "?")), layers=str(note.get("layers", "?")))
    if code == "ram_tight":
        return tr("RAM al limite: oltre alla riserva per il sistema restano {size} GB liberi. Chiudi i programmi che "
                  "non usi.", size=gigabytes(note.get("headroom")))
    if code == "vram_in_use":
        return tr("Altri programmi usano {size} GB della GPU ({gpu}): Kira ha pianificato con la memoria rimasta.",
                  size=gigabytes(note.get("used")), gpu=str(note.get("gpu", "")))
    if code == "vram_free_unknown":
        return tr("Kira non sa quanta memoria della GPU ({gpu}) è libera: ha tenuto un margine più ampio.",
                  gpu=str(note.get("gpu", "")))
    if code == "ram_available_unknown":
        return tr("Kira non sa quanta RAM è libera: ha pianificato sulla RAM totale.")
    if code == "tuned_config":
        return tr("Usa la configurazione più veloce misurata da Kira Tune.")
    if code == "tuned_config_skipped":
        return tr("La configurazione misurata da Kira Tune oggi non entra nella memoria libera: Kira usa il piano "
                  "calcolato.")
    if code == "slow_disk":
        return tr("Il modello è su un disco meccanico: il caricamento sarà lento.")
    if code == "commit_page_file_grows":
        return tr("Kira Local riserva {needed} GB di memoria (con un margine per gli altri programmi), più dei {available} "
                  "GB che Windows ha ancora tra RAM e file di paging: Windows allargherà il file di paging, e l’avvio "
                  "può rallentare.", needed=gigabytes(note.get("needed")), available=gigabytes(note.get("available")))
    if code == "commit_over_limit":
        return tr("Kira Local riserva {needed} GB di memoria (con un margine per gli altri programmi), più dei {available} "
                  "GB che Windows ha ancora tra RAM e file di paging, e Kira non sa se Windows può allargare il file di "
                  "paging. Se l’avvio non riesce, chiudi altri programmi.", needed=gigabytes(note.get("needed")),
                  available=gigabytes(note.get("available")))
    if code == "prompt_cache_reduced":
        if note.get("cache_ram") == 0:
            return tr("Cache delle chat spenta: la memoria non basta. Quando torni a una chat lunga, Kira Local la "
                      "rilegge da capo.")
        return tr("Cache delle chat ridotta a {size} GB (di solito {default} GB): poca memoria libera. Quando torni a "
                  "una chat lunga, Kira Local può doverla rileggere.", size=gigabytes(note.get("cache_ram")),
                  default=gigabytes(note.get("default")))
    if code == "lookup_tables_from_disk":
        return tr("Le tabelle del modello ({size} GB) non stanno tutte in RAM insieme al resto: Windows rilegge dal "
                  "disco le righe che servono. Il PC non si blocca, ma la scrittura può rallentare: chiudere altri "
                  "programmi aiuta.", size=gigabytes(note.get("bytes")))
    return None


def plan_warnings_text(warnings: Iterable[Any] | None) -> list[str]:
    return [text for note in warnings or () if (text := plan_note_text(note))]


def _commit_refusal(model: str, plan: Json, blocker: Json) -> list[str]:
    commit = plan.get("commit")
    commit = commit if isinstance(commit, dict) else {}
    return [tr("Kira Local non ha avviato {model}: Windows non può riservargli abbastanza memoria. Servono {needed} GB "
               "tra RAM e file di paging (compreso un margine di {reserve} GB per gli altri programmi) e ne restano "
               "{available} GB; il file di paging non può crescere abbastanza.", model=model,
               needed=gigabytes(blocker.get("needed")), reserve=gigabytes(commit.get("reserve")),
               available=gigabytes(blocker.get("available"))),
            tr("Windows conta anche la memoria della GPU: il modello sulla scheda video ne riserva quasi altrettanta.")]


def refusal_text(model: str, plan: Any) -> str:
    """«Do not start», with the numbers and what the user can do instead."""
    plan = plan if isinstance(plan, dict) else {}
    ram = plan.get("ram") if isinstance(plan.get("ram"), dict) else {}
    vram = plan.get("vram") if isinstance(plan.get("vram"), dict) else {}
    blockers = [note for note in plan.get("blockers") or () if isinstance(note, dict)]
    if blockers and blockers[0].get("code") == "commit_insufficient":
        parts = _commit_refusal(model, plan, blockers[0])
    else:
        base = ram.get("resident") if isinstance(ram.get("resident"), int) else ram.get("needed")
        needed = base + ram["reserve"] if isinstance(base, int) and isinstance(ram.get("reserve"), int) else None
        parts = [tr("Kira Local non ha avviato {model} per non bloccare il PC: servono {needed} GB di RAM (compresa "
                    "una riserva di {reserve} GB per il sistema) e ne sono disponibili {available} GB.", model=model,
                    needed=gigabytes(needed), reserve=gigabytes(ram.get("reserve")),
                    available=gigabytes(ram.get("available")))]
        if isinstance(vram.get("budget"), int) and vram["budget"] > 0:
            parts.append(tr("Sulla GPU il piano usa {needed} GB dei {budget} GB utilizzabili.",
                            needed=gigabytes(vram.get("needed")), budget=gigabytes(vram.get("budget"))))
        parts.append(tr("Quando la RAM finisce, Windows sposta la memoria sul disco e il PC può bloccarsi."))
    options = []
    for note in plan.get("alternatives") or ():
        code = note.get("code") if isinstance(note, dict) else None
        if code == "reduce_context":
            options.append(tr("scegliere un contesto di {context} token in «Contesto richiesto» nel pannello di lavoro",
                              context=str(note.get("context", "?"))))
        elif code == "close_programs":
            options.append(tr("chiudere programmi per liberare almeno {size} GB di RAM", size=gigabytes(note.get("free"))))
        elif code == "page_file_larger":
            options.append(tr("lasciare a Windows la gestione del file di paging, o allargarlo di almeno {size} GB",
                              size=gigabytes(note.get("size"))))
        elif code == "free_commit":
            options.append(tr("chiudere programmi per liberare almeno {size} GB di memoria", size=gigabytes(note.get("free"))))
        elif code == "smaller_quantization":
            options.append(tr("usare una quantizzazione più piccola dello stesso modello, con pesi sotto {size} GB",
                              size=gigabytes(note.get("max_weights"))))
    if options:
        parts.append(tr("Puoi: {options}.", options=join_ui(options, "; ")))
    return join_ui(parts, " ")


def plan_summary_text(info: Any) -> str:
    """Settings: the last plan, in one paragraph."""
    if not isinstance(info, dict) or not isinstance(info.get("plan"), dict):
        return ""
    plan, model = info["plan"], str(info.get("model", ""))
    if info.get("refused"):
        return refusal_text(model, plan)
    ram = plan.get("ram") if isinstance(plan.get("ram"), dict) else {}
    vram = plan.get("vram") if isinstance(plan.get("vram"), dict) else {}
    parts = [tr("Ultimo piano per {model}: contesto {context} token; RAM {ram} GB su {available} GB disponibili.",
                model=model, context=str(plan.get("context", "?")), ram=gigabytes(ram.get("needed")),
                available=gigabytes(ram.get("available")))]
    if isinstance(vram.get("budget"), int) and vram["budget"] > 0:
        parts.append(tr("GPU {needed} GB su {budget} GB utilizzabili.", needed=gigabytes(vram.get("needed")),
                        budget=gigabytes(vram.get("budget"))))
        if plan.get("n_cpu_moe"):
            parts.append(tr("Esperti di {layers} strati in RAM.", layers=str(plan["n_cpu_moe"])))
    return join_ui(parts + plan_warnings_text(plan.get("warnings")), " ")


def tune_text(tune: Any) -> str:
    """Settings: the state of Kira Tune's trial, with the speeds before and after."""
    if not isinstance(tune, dict):
        return ""
    state, model = tune.get("state"), str(tune.get("model", ""))
    if state == "running":
        if not tune.get("total"):
            return tr("Kira Tune misura questo PC con {model}… Le chat di Kira Local aspettano la fine della prova.",
                      model=model)
        return tr("Kira Tune prova la configurazione {step} di {total} con {model}… Le chat di Kira Local aspettano la "
                  "fine della prova.", step=str(tune.get("step", 0)), total=str(tune.get("total", "?")), model=model)
    if state == "cancelled":
        return tr("Prova di Kira Tune annullata: Kira continua a usare il piano calcolato.")
    if state == "failed":
        plan = tune.get("plan")
        if tune.get("error_code") == "LOCAL_PLAN_REFUSED" and isinstance(plan, dict):
            return refusal_text(model, plan)
        summary = local_engine_error_summary(tune.get("error_code")) or tr("Operazione non riuscita.")
        return tr("Kira Tune non è riuscito: {summary}", summary=summary)
    if state != "done":
        return ""
    after = tune.get("after")
    if not isinstance(after, dict):
        after = {}
    before = tune.get("before")
    if not isinstance(before, dict):
        before = None
    parts = [tr("Kira Tune ha finito con {model}.", model=model)]
    if before:
        parts.append(tr("Prima: {generation} token/s scritti, {prompt} letti.", generation=speed(
            before.get("generation_tps")), prompt=speed(before.get("prompt_tps"))))
    parts.append(tr("Ora: {generation} token/s scritti, {prompt} letti.", generation=speed(after.get("generation_tps")),
                    prompt=speed(after.get("prompt_tps"))))
    if after.get("label") == "plan":
        parts.append(tr("La configurazione calcolata era già la più veloce."))
    parts.append(tr("Kira la usa a ogni avvio di questo modello con questo contesto ({context} token).",
                    context=str(tune.get("context", "?"))))
    if tune.get("stopped_early"):
        parts.append(tr("Per stare nei 2 minuti, Kira ha provato solo una parte delle configurazioni."))
    return join_ui(parts, " ")


def accelerator_label(value: Any) -> str:
    return {"cuda": tr("GPU NVIDIA (CUDA)"), "vulkan": tr("GPU (Vulkan)"),
            "cpu": tr("solo processore")}.get(str(value), str(value or ""))


def progress_text(payload: Json) -> str:
    """The text of a Kira Local progress notice, in the interface language."""
    phase = payload.get("phase")
    done, total = payload.get("done"), payload.get("total")
    if phase == "download":
        return tr("Kira Local: scarico il motore llama.cpp da GitHub ({done} di {total} MB). "
                  "Premi Ferma per annullare.", done=megabytes(done), total=megabytes(total))
    if phase == "extract":
        return tr("Kira Local: estraggo il motore llama.cpp ({done} di {total} MB).",
                  done=megabytes(done), total=megabytes(total))
    if phase == "verify":
        return tr("Kira Local: controllo che i file del motore non siano stati modificati.")
    model = str(payload.get("model", ""))
    if phase == "start":
        return join_ui([tr("Kira Local: avvio llama-server con {model} (contesto {context} token).",
                           model=model, context=str(payload.get("context_window", "?")))]
                       + plan_warnings_text(payload.get("warnings")), " ")
    if phase == "ready":
        parts = [tr("Kira Local: {model} è pronto.", model=model)] + plan_warnings_text(payload.get("warnings"))
        if payload.get("tune_hint"):
            parts.append(tr("Suggerimento: in Impostazioni → Connessioni → Kira Local (anteprima), «Ottimizza per questo PC» prova "
                            "alcune configurazioni in circa 2 minuti e ricorda la più veloce."))
        return join_ui(parts, " ")
    if phase == "refused":
        return refusal_text(model, payload.get("plan"))
    if phase == "cancelled":
        return tr("Kira Local: interrotto. Se stava scaricando il motore, il download è stato annullato e "
                  "riprenderà dall’inizio al prossimo messaggio.")
    return str(payload.get("message", ""))


class KiraLocalController(QObject):
    changed = Signal()

    def __init__(self, workspace: Workspace) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self._busy = False
        self._status: Json = {}
        self._error = ""
        self._generation = 0
        self._polling = False
        workspace.client.disconnected.connect(self.close)

    @qt_property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @qt_property(bool, notify=changed)
    def enabled(self) -> bool:
        return self.workspace.settings.get("kira_local_enabled") is True

    @qt_property(int, notify=changed)
    def idleMinutes(self) -> int:
        value = self.workspace.settings.get("kira_local_idle_minutes", DEFAULT_IDLE_MINUTES)
        return value if type(value) is int and value > 0 else DEFAULT_IDLE_MINUTES

    @qt_property(bool, notify=changed)
    def running(self) -> bool:
        return bool(self._status.get("running"))

    @qt_property(bool, notify=changed)
    def engineInstalled(self) -> bool:
        return bool(self._status.get("engine"))

    @qt_property(str, notify=changed)
    def error(self) -> str:
        return self._error

    def _tune(self) -> Json:
        tune = self._status.get("tune")
        return tune if isinstance(tune, dict) else {}

    @qt_property(bool, notify=changed)
    def tuning(self) -> bool:
        return self._tune().get("state") == "running"

    @qt_property(str, notify=changed)
    def tuneModel(self) -> str:
        last = self._status.get("last_model")
        return str(last.get("model", "")) if isinstance(last, dict) else ""

    @qt_property(bool, notify=changed)
    def canTune(self) -> bool:
        running = self._status.get("running")
        in_use = isinstance(running, dict) and running.get("in_use") is True
        return self.enabled and bool(self.tuneModel) and not self.tuning and not in_use

    @qt_property(str, notify=changed)
    def tuneText(self) -> str:
        text = tune_text(self._tune())
        if text or not self._status or self.tuneModel:
            return text
        return tr("Per usare «Ottimizza per questo PC» avvia prima un modello di Kira Local in una chat.")

    @qt_property(str, notify=changed)
    def planText(self) -> str:
        return plan_summary_text(self._status.get("plan"))

    @qt_property(str, notify=changed)
    def downloadText(self) -> str:
        download = self._status.get("download")
        if not isinstance(download, dict):
            return ""
        return tr("Su questo computer il motore è la build {build} per {accelerator}: circa {size} MB da scaricare.",
                  build=str(download.get("build", "")), accelerator=accelerator_label(download.get("accelerator")),
                  size=megabytes(download.get("bytes")))

    @qt_property(str, notify=changed)
    def statusText(self) -> str:
        if self._error:
            return self._error
        if not self._status:
            return ""
        if self._status.get("supported") is False:
            return tr("Kira Local funziona solo su Windows e Linux con processore x86 a 64 bit.")
        engine = self._status.get("engine")
        running = self._status.get("running")
        parts = [tr("Motore installato: {build} ({variant}).", build=str(engine.get("build", "")),
                    variant=str(engine.get("variant", "")))
                 if isinstance(engine, dict) else tr("Motore non ancora scaricato.")]
        if isinstance(running, dict):
            parts.append(tr("In esecuzione: {model}, contesto {context} token.", model=str(running.get("model", "")),
                            context=str(running.get("context_window") or "?")))
        else:
            parts.append(tr("Spento."))
        parts.append(tr("File del motore: {engine}. Collegamenti ai modelli: {models}.",
                        engine=str(self._status.get("engine_dir", "")),
                        models=str(self._status.get("models_dir", ""))))
        return join_ui(parts, " ")

    def _apply(self, result: Json) -> None:
        self._status = result if isinstance(result, dict) else {}
        self.changed.emit()
        if self.tuning and not self._polling:
            self._polling = True
            QTimer.singleShot(TUNE_POLL_MS, self._poll)

    def _poll(self) -> None:
        """While Kira Tune runs, read its progress quietly (the panel stays usable)."""
        self._polling = False
        if not self.tuning or not self.workspace.connected:
            return
        generation = self._generation

        def succeeded(result: Json) -> None:
            if generation == self._generation:
                self._apply(result)

        def failed(_error: Json) -> None:
            if generation == self._generation and not self._polling:
                self._polling = True
                QTimer.singleShot(TUNE_POLL_MS * 3, self._poll)

        self.workspace.client.request("backend.account", {"backend": BACKEND, "action": "status"}, succeeded, failed)

    def _request(self, method: str, params: Json, done: Any) -> None:
        if self._busy or not self.workspace.connected:
            return
        self._busy = True
        self._error = ""
        generation = self._generation
        self.changed.emit()

        def succeeded(result: Json) -> None:
            if generation != self._generation:
                return
            self._busy = False
            done(result)

        def failed(error: Json) -> None:
            if generation != self._generation:
                return
            self._busy = False
            self._error = service_error_text(error, tr("Operazione non riuscita."))
            self.changed.emit()

        self.workspace.client.request(method, params, succeeded, failed)

    def _action(self, action: str) -> None:
        self._request("backend.account", {"backend": BACKEND, "action": action}, self._apply)

    @Slot()
    def refresh(self) -> None:
        self._action("status")

    @Slot()
    def stopNow(self) -> None:
        self._action("stop")

    @Slot()
    def reinstall(self) -> None:
        self._action("reinstall")

    @Slot()
    def tune(self) -> None:
        """«Optimize for this PC»: Kira Tune's trial of the last model started, in the background."""
        self._action("tune")

    @Slot()
    def cancelTune(self) -> None:
        self._action("tune_cancel")

    def _save(self, params: Json) -> None:
        def saved(result: Json) -> None:
            self.workspace._receive_settings(result)
            self.workspace._catalogs.pop(BACKEND, None)
            if self.enabled:
                self.workspace.discover(BACKEND)
            self.refresh()

        self._request("settings.update", params, saved)

    @Slot(bool)
    def setEnabled(self, enabled: bool) -> None:
        self._save({"kira_local_enabled": bool(enabled)})

    @Slot(int)
    def setIdleMinutes(self, minutes: int) -> None:
        self._save({"kira_local_idle_minutes": max(1, min(1440, int(minutes)))})

    @Slot()
    def close(self) -> None:
        self._generation += 1
        self._busy = False
        self._error = ""
        self.changed.emit()
