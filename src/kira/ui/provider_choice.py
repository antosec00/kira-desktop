"""The first start: what Kira found on this computer, three providers to start with, all the others.

The check is local and read-only. It reads the graphics card, the memory and Ollama's
models from the disk with the helpers Kira Local already uses (``nvidia-smi`` by absolute
path, with a time limit, no shell), and looks whether the Codex, Claude Code and Ollama
programs exist without running them. Nothing goes to the network, nothing is written,
nothing is logged or sent with the anonymous count. Turning providers on and off goes
through the same method as the Hub (``Workspace.setProviderEnabled``).
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from kira.domain.providers import PROVIDERS
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

GIB = 1024 ** 3
#: Without a graphics card Kira Local would use, local models need this much memory.
LOCAL_MODELS_RAM = 16 * GIB
#: The window never waits longer than this for the check.
PROBE_LIMIT_MS = 6000
OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"

#: Providers that ask for a sign-in, an account, a key or a project before the first chat.
NEEDS_SETUP = frozenset({"kira_cloud", "openai_chatgpt", "openai_api", "codex", "claude_code", "google_cloud",
                         "claude_api", "openrouter", "deepseek_account", "deepseek_web",
                         "openai_compatible"})
#: The order of the recommended cards.
CARD_ORDER = ("kira_local", "ollama", "kira_cloud", "codex", "claude_code", "openai_chatgpt")


@dataclass(frozen=True)
class Machine:
    """What the local check found; ``None`` when it could not be read."""

    gpu_name: str | None = None
    gpu_memory: int | None = None
    ram: int | None = None
    #: Kira Local's own choice of engine for this computer: "cuda", "vulkan", "cpu" or None.
    local_accelerator: str | None = None
    #: Download size of that engine, from the pinned build (bytes).
    local_download: int | None = None
    ollama_installed: bool = False
    ollama_models: int | None = None
    codex: bool = False
    claude_code: bool = False


def recommend(machine: Machine) -> list[dict[str, str]]:
    """Up to three providers to start with, in the order shown, each with its action.

    - Kira Local when its own hardware check picks a graphics-card engine and Ollama has a
      model on the disk;
    - Ollama when it is installed (``enable``), or ``download`` when it is not but the
      computer suits local models (a graphics-card engine or at least 16 GB of memory);
    - Kira Cloud always;
    - the places left: Codex when its program exists, then Claude Code when its program
      exists; when neither does, OpenAI · ChatGPT.
    """
    gpu_engine = machine.local_accelerator in {"cuda", "vulkan"}
    chosen: dict[str, str] = {}
    if gpu_engine and (machine.ollama_models or 0) > 0:
        chosen["kira_local"] = "enable"
    if machine.ollama_installed:
        chosen["ollama"] = "enable"
    elif gpu_engine or (machine.ram or 0) >= LOCAL_MODELS_RAM:
        chosen["ollama"] = "download"
    chosen["kira_cloud"] = "enable"
    extra = [name for name, found in (("codex", machine.codex), ("claude_code", machine.claude_code)) if found]
    for name in extra or ["openai_chatgpt"]:
        if len(chosen) >= 3:
            break
        chosen[name] = "enable"
    return [{"id": name, "action": chosen[name]} for name in CARD_ORDER if name in chosen]


# -- the local check ------------------------------------------------------------------------
def _program_folders() -> list[Path]:
    """Absolute PATH folders, never the current folder or a relative entry."""
    try:
        current = Path.cwd().resolve()
    except OSError:
        current = None
    folders = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry)
        if not entry or not folder.is_absolute():
            continue
        try:
            if current is not None and folder.resolve() == current:
                continue
        except OSError:
            continue
        folders.append(folder)
    return folders


def find_program(names: tuple[str, ...], extra: tuple[Path, ...] = ()) -> bool:
    """Whether one of these program files exists; nothing is run."""
    for folder in (*extra, *_program_folders()):
        for name in names:
            try:
                if (folder / name).is_file():
                    return True
            except OSError:
                continue
    return False


def _home_folders(*parts: str) -> tuple[Path, ...]:
    home = Path.home()
    return (home.joinpath(*parts),)


def _windows_folder(variable: str, *parts: str) -> tuple[Path, ...]:
    base = os.environ.get(variable)
    return (Path(base).joinpath(*parts),) if base and Path(base).is_absolute() else ()


def ollama_program() -> bool:
    if sys.platform == "win32":
        return find_program(("ollama.exe",), _windows_folder("LOCALAPPDATA", "Programs", "Ollama"))
    return find_program(("ollama",), (Path("/usr/local/bin"), Path("/usr/bin"), Path("/snap/bin")))


def codex_program() -> bool:
    if sys.platform == "win32":
        npm = _windows_folder("APPDATA", "npm")
        return find_program(("codex.cmd", "codex.exe"), npm + _windows_folder("LOCALAPPDATA", "OpenAI", "Codex", "bin"))
    return find_program(("codex",), _home_folders(".local", "bin") + _home_folders(".npm-global", "bin")
                        + (Path("/usr/local/bin"),))


def claude_code_program() -> bool:
    """Claude Code works in Kira only with its optional library; then its program must exist."""
    try:
        spec = importlib.util.find_spec("claude_agent_sdk")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return False
    names = ("claude.exe", "claude.cmd", "claude") if sys.platform == "win32" else ("claude",)
    bundled = tuple(Path(folder) / "_bundled" for folder in (spec.submodule_search_locations or ()))
    extra = bundled + _home_folders(".local", "bin")
    if sys.platform == "win32":
        extra += _windows_folder("APPDATA", "npm")
    return find_program(names, extra)


def probe_machine(timeout: float = 3.0) -> Machine:
    """The local, read-only check. Each part that fails is simply not known."""
    from kira.local_engine.hardware import choose_variant, probe_gpus
    from kira.local_engine.machine import probe_gpu_memory, probe_ram
    from kira.local_engine.ollama_models import list_models

    gpu_name = gpu_memory = ram = accelerator = download = models = None
    try:
        if sys.platform == "darwin":
            from kira.domain.macos_hardware import gpu_names
            gpu_name = next(iter(gpu_names(timeout)), None)
        else:
            gpus = sorted(probe_gpu_memory(timeout), key=lambda gpu: gpu.total_bytes, reverse=True)
            if gpus:
                gpu_name, gpu_memory = gpus[0].name, gpus[0].total_bytes
    except Exception:  # noqa: BLE001 - a part that cannot be read is "not detected"
        pass
    if sys.platform != "darwin":
        try:
            variant = choose_variant(probe_gpus(timeout))
            accelerator, download = variant.accelerator, variant.download_bytes
        except Exception:  # noqa: BLE001
            pass
    try:
        ram = probe_ram()[0] or None
    except Exception:  # noqa: BLE001
        pass
    try:
        models = len(list_models())
    except Exception:  # noqa: BLE001
        pass
    installed = False
    try:
        installed = ollama_program()
    except Exception:  # noqa: BLE001
        pass
    found = {}
    for name, check in (("codex", codex_program), ("claude_code", claude_code_program)):
        try:
            found[name] = check()
        except Exception:  # noqa: BLE001
            found[name] = False
    return Machine(gpu_name=gpu_name, gpu_memory=gpu_memory, ram=ram, local_accelerator=accelerator,
                   local_download=download, ollama_installed=installed or bool(models),
                   ollama_models=models, codex=found["codex"], claude_code=found["claude_code"])


def _size(value: int) -> str:
    return f"{value / 1_000_000_000:.1f} GB" if value >= 1_000_000_000 else f"{max(1, round(value / 1_000_000))} MB"


def _gib(value: int) -> str:
    return f"{round(value / GIB)} GB"


class ProviderChoice(QObject):
    """The first-start window's data: checked machine, recommended cards, every other provider."""

    changed = Signal()
    _probed = Signal(object, int)

    def __init__(self, workspace: Workspace, *, probe: Callable[[], Machine] = probe_machine,
                 limit_ms: int = PROBE_LIMIT_MS) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self._probe = probe
        self._machine: Machine | None = None
        self._checking = False
        self._timed_out = False
        self._generation = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(limit_ms)
        self._timer.timeout.connect(self._give_up)
        self._probed.connect(self._receive)
        workspace.providersChanged.connect(self.changed)

    @Slot()
    def check(self) -> None:
        """Start the local check off the interface thread; the window shows meanwhile."""
        if self._checking:
            return
        self._generation += 1
        generation = self._generation
        self._checking, self._timed_out = True, False
        self._timer.start()
        self.changed.emit()
        probe = self._probe

        def work() -> None:
            try:
                machine = probe()
            except Exception:  # noqa: BLE001 - nothing known
                machine = Machine()
            try:
                self._probed.emit(machine, generation)
            except RuntimeError:  # The window closed while the check ran: nobody is waiting.
                pass

        threading.Thread(target=work, name="kira-provider-choice", daemon=True).start()

    @Slot(object, int)
    def _receive(self, machine: Machine, generation: int) -> None:
        if generation != self._generation or self._timed_out:
            return
        self._timer.stop()
        self._machine, self._checking = machine, False
        self.changed.emit()

    @Slot()
    def _give_up(self) -> None:
        """Too slow: what was not read is "not detected", and the advice falls back."""
        if not self._checking:
            return
        self._checking, self._timed_out = False, True
        self._machine = Machine()
        self.changed.emit()

    @qt_property(bool, notify=changed)
    def checking(self) -> bool:
        return self._checking

    @qt_property("QVariantMap", notify=changed)
    def machine(self) -> dict[str, str]:
        machine = self._machine
        if machine is None:
            waiting = tr("Controllo il computer…")
            return {"gpu": waiting, "ram": waiting, "ollama": waiting}
        missing = tr("Non rilevata")
        gpu: str = missing
        if machine.gpu_name:
            gpu = machine.gpu_name + (f" · {_gib(machine.gpu_memory)}" if machine.gpu_memory else "")
        ram = tr("{size} di RAM", size=_gib(machine.ram)) if machine.ram else missing
        if machine.ollama_models:
            ollama = tr("Installato · {count} modelli sul disco", count=machine.ollama_models) \
                if machine.ollama_models != 1 else tr("Installato · 1 modello sul disco")
        elif machine.ollama_installed:
            ollama = tr("Installato · nessun modello sul disco")
        elif machine.ollama_models is None:
            ollama = missing
        else:
            ollama = tr("Non trovato")
        return {"gpu": gpu, "ram": ram, "ollama": ollama}

    def _card(self, name: str, action: str) -> dict[str, Any]:
        machine = self._machine or Machine()
        label = self.workspace._backend_label_for(name)
        badge: str = ""
        text: str
        if name == "kira_local":
            badge = tr("Anteprima")
            download: str = (tr(" Al primo uso scarica il motore di Kira Local ({size}); accenderlo non scarica niente.",
                           size=_size(machine.local_download)) if machine.local_download else "")
            text = tr("I modelli che hai in Ollama, avviati da Kira e adattati alla tua scheda video. "
                      "Gratis, sul tuo PC.") + download
        elif name == "ollama" and action == "download":
            text = tr("Modelli gratuiti sul tuo PC. Ollama non è installato: scaricalo dal sito "
                      "ufficiale, poi accendilo qui.")
        elif name == "ollama":
            count = machine.ollama_models or 0
            text = (tr("Usa Ollama come fai già: è installato e ha {count} modelli. Gratis, sul tuo PC.",
                       count=count) if count > 1 else
                    tr("Usa Ollama come fai già: è installato e ha un modello. Gratis, sul tuo PC.")
                    if count == 1 else
                    tr("Ollama è installato ma non ha ancora modelli: scaricane uno con Ollama. Gratis, sul tuo PC."))
        elif name == "kira_cloud":
            badge = tr("Piano Kira")
            text = tr("Modelli pronti e creazione di immagini, senza chiavi da gestire. Serve l’accesso a "
                      "Kira con il piano Kira.")
        elif name == "codex":
            text = tr("Codex è su questo PC: usalo con il tuo account OpenAI.")
        elif name == "claude_code":
            text = tr("Claude Code è su questo PC: uso personale, con il tuo account.")
        else:
            text = tr("I modelli di ChatGPT con il tuo account OpenAI.")
        return {"id": name, "name": label, "badge": badge, "text": text, "action": action,
                "on": self.workspace.isProviderEnabled(name)}

    @qt_property("QVariantList", notify=changed)
    def recommended(self) -> list[dict[str, Any]]:
        if self._machine is None:
            return []
        return [self._card(row["id"], row["action"]) for row in recommend(self._machine)]

    @qt_property("QVariantList", notify=changed)
    def others(self) -> list[dict[str, Any]]:
        shown = {row["id"] for row in recommend(self._machine)} if self._machine is not None else set()
        needs = {
            "ollama": tr("Il programma Ollama sul PC"),
            "kira_local": tr("Modelli di Ollama sul PC · anteprima"),
            "kira_cloud": tr("Accesso a Kira · piano Kira"),
            "codex": tr("Programma Codex · account OpenAI"),
            "openai_api": tr("Chiave API OpenAI"),
            "openai_chatgpt": tr("Account ChatGPT"),
            "claude_code": tr("Programma Claude Code · uso personale"),
            "google_cloud": tr("Progetto Google Cloud · Vertex AI"),
            "claude_api": tr("Chiave API di Anthropic"),
            "openrouter": tr("Chiave API OpenRouter"),
            "deepseek_account": tr("Chiave API DeepSeek"),
            "deepseek_web": tr("Sessione del sito DeepSeek"),
            "openai_compatible": tr("Un server tuo, con il suo indirizzo"),
        }
        order = ("openai_chatgpt", "openai_api", "codex", "claude_code", "google_cloud", "claude_api",
                 "deepseek_account", "deepseek_web", "openai_compatible", "kira_cloud", "ollama", "kira_local",
                 "openrouter")
        assert set(order) == set(PROVIDERS)
        return [{"id": name, "name": self.workspace._backend_label_for(name), "need": needs[name],
                 "on": self.workspace.isProviderEnabled(name)} for name in order if name not in shown]

    @Slot(str, result=bool)
    def needsSetup(self, backend: str) -> bool:
        return backend in NEEDS_SETUP

    @Slot(result=str)
    def setupTarget(self) -> str:
        """After «Inizia»: the first provider turned on that still asks for access, a key or a server."""
        enabled = self.workspace.enabledBackends
        # Reading the hardware recommendations must not change the destination of Start.
        for name in dict.fromkeys((*CARD_ORDER, *PROVIDERS)):
            if name not in enabled or name not in NEEDS_SETUP:
                continue
            if name == "kira_cloud":
                if self.workspace.kiraCloudAccount.connected:
                    continue
            else:
                catalog = self.workspace.provider_catalog(name) or {}
                if catalog.get("available") and catalog.get("models"):
                    continue
            return name
        return ""

    @Slot()
    def downloadOllama(self) -> None:
        """Only on a click, only Ollama's download page, with Kira's checked browser launch."""
        def opened(result: Any) -> None:
            if not getattr(result, "opened", False):
                self.workspace._problem(tr("Il browser non ha aperto la pagina. Visita {url} per scaricare Ollama.",
                                           url=OLLAMA_DOWNLOAD_URL))

        self.workspace.browser.open(OLLAMA_DOWNLOAD_URL, opened, allow_http=False)
