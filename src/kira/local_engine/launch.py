"""How Kira Local starts llama-server for a model: Kira Tune's load plan, then the remembered trial.

``launch_for`` turns a model and this computer's hardware profile into the
:class:`ModelLaunch` and the :class:`LoadPlan` that explains it:

* the context comes from the chat ("Requested context"), else from the Modelfile
  (``num_ctx``), else a default, never above what the model was trained for; the plan
  may lower it when the GPU cannot hold it;
* the plan (``plan.py``) splits the model between GPU and RAM from the GGUF header and
  the memory free *now*, so the caller measures the hardware with its own llama-server
  stopped; the plan may also say **do not start** (``plan.can_start``), with the numbers
  and the alternatives;
* the configuration Kira Tune remembered for this model, computer, engine build and
  context replaces the plan's split when it still passes the RAM check (``tune.py``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kira.local_engine import LocalEngineError
from kira.local_engine.builds import LLAMA_CPP_BUILD
from kira.local_engine.machine import GIB, HardwareProfile
from kira.local_engine.ollama_models import LinkedModel, OllamaModel
from kira.local_engine.plan import LoadPlan, ModelLayout, layout_from_headers, plan_launch
from kira.local_engine.supervisor import ModelLaunch
from kira.local_engine.tune import TuneRecord, TuneStore, apply_record, model_fingerprint

#: Without a Modelfile ``num_ctx`` or a chat choice: enough for Kira's instructions and tools.
DEFAULT_CONTEXT = 16_384
MIN_CONTEXT = 2_048
#: Where the context of a launch came from, as reported to "Context and memory".
REQUESTED_SOURCE = "ollama_requested_num_ctx"
MODELFILE_SOURCE = "ollama_modelfile"
DEFAULT_SOURCE = "kira_local_default"


def planned_context(model: OllamaModel, requested_ctx: int | None = None) -> tuple[int, str]:
    """The context llama-server is asked for, and where the value came from."""
    if isinstance(requested_ctx, int) and requested_ctx > 0:
        value, source = requested_ctx, REQUESTED_SOURCE
    elif model.num_ctx:
        value, source = model.num_ctx, MODELFILE_SOURCE
    else:
        value, source = DEFAULT_CONTEXT, DEFAULT_SOURCE
    trained = model.main.context_length
    if isinstance(trained, int) and trained > 0:
        value = min(value, trained)
    return max(MIN_CONTEXT, value), source


def model_key(model: OllamaModel) -> str:
    """The model's identity for Kira Tune: Ollama's blob digests."""
    return model_fingerprint([layer.header for layer in model.layers], digests=[layer.digest for layer in model.layers])


@dataclass(frozen=True)
class PlannedLaunch:
    """What ``launch_for`` decided: the options, the plan that explains them, and their inputs."""
    launch: ModelLaunch
    plan: LoadPlan
    layout: ModelLayout
    hardware: HardwareProfile
    """The profile of the GPUs the engine uses (``for_accelerator``), measured before the start."""
    model_key: str
    context_source: str
    record: TuneRecord | None = None
    """The remembered Kira Tune configuration that was applied, if any."""

    @property
    def can_start(self) -> bool:
        return self.plan.can_start


def launch_for(model: OllamaModel, linked: LinkedModel, hardware: HardwareProfile, requested_ctx: int | None = None,
               *, accelerator: str = "cpu", store: TuneStore | None = None,
               engine: str = LLAMA_CPP_BUILD) -> PlannedLaunch:
    """The llama-server launch for ``model`` (already linked) on an engine of ``accelerator``.

    ``hardware`` must be measured while Kira's own llama-server is stopped. Check
    ``can_start`` before starting: a plan that would exhaust the RAM is returned, not raised.
    """
    context, source = planned_context(model, requested_ctx)
    profile = hardware.for_accelerator(accelerator)
    layout = layout_from_headers([layer.header for layer in model.layers])
    plan = plan_launch(layout, linked.model, profile, context, projector=linked.projector, alias=model.name)
    key = model_key(model)
    record = None
    if store is not None and plan.can_start:
        record = store.get(key, profile.fingerprint(), engine, plan.context)
    tuned = apply_record(plan, layout, profile, record)
    applied = record if any(note.code == "tuned_config" for note in tuned.warnings) else None
    return PlannedLaunch(tuned.launch, tuned, layout, profile, key, source, applied)


# -- «do not start» ------------------------------------------------------------------------------
def _gb(value: Any) -> str:
    return f"{value / GIB:.1f}" if isinstance(value, int) else "?"


def refusal_message(model: str, plan: dict[str, Any]) -> str:
    """The service's English sentence for a refused start; the interface writes its own, translated."""
    ram = plan.get("ram") or {}
    vram = plan.get("vram") or {}
    blockers = plan.get("blockers") or []
    if blockers and blockers[0].get("code") == "commit_insufficient":
        blocker = blockers[0]
        text = (f"Kira Local did not start {model}: Windows cannot reserve enough memory for it. It needs "
                f"{_gb(blocker.get('needed'))} GB of RAM plus page file (including a margin for the other programs, "
                f"and its GPU memory, which Windows counts too) and {_gb(blocker.get('available'))} GB are left; "
                "the page file cannot grow enough.")
    else:
        needed = int(ram.get("needed") or 0) + int(ram.get("reserve") or 0)
        text = (f"Kira Local did not start {model} to keep this PC from freezing: it needs {_gb(needed)} GB of RAM "
                f"(including a {_gb(ram.get('reserve'))} GB reserve for the system) and "
                f"{_gb(ram.get('available'))} GB are available.")
        if vram.get("budget"):
            text += f" On the GPU the plan uses {_gb(vram.get('needed'))} of {_gb(vram.get('budget'))} usable GB."
    options = []
    for note in plan.get("alternatives") or []:
        code = note.get("code")
        if code == "reduce_context":
            options.append(f"choose a context of {note.get('context')} tokens (Requested context)")
        elif code == "close_programs":
            options.append(f"close programs to free at least {_gb(note.get('free'))} GB of RAM")
        elif code == "page_file_larger":
            options.append(f"let Windows manage the page file size, or enlarge it by at least {_gb(note.get('size'))} GB")
        elif code == "free_commit":
            options.append(f"close programs to free at least {_gb(note.get('free'))} GB of memory")
        elif code == "smaller_quantization":
            options.append(f"use a smaller quantization, with weights under {_gb(note.get('max_weights'))} GB")
    if options:
        text += " You can " + "; ".join(options) + "."
    return text


class LocalPlanRefused(LocalEngineError):
    """The load plan says «do not start»; ``plan`` is ``LoadPlan.to_dict()`` for the interface."""

    def __init__(self, model: str, plan: dict[str, Any]):
        super().__init__("LOCAL_PLAN_REFUSED", refusal_message(model, plan))
        self.model = model
        self.plan = plan
