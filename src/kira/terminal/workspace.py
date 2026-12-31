"""Kira Terminal's state: the project, its chat, the model, and what the person asks for.

Everything that matters is kept by the service, as for the window: projects, chats,
turns, permissions, accounts. Here there is only what this terminal shows and the
requests it sends, with the window's rules (tools by provider, guidance during a turn,
the queue, approvals, quota notices).
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.console import RenderableType

from kira.backends.kira_cloud import ECO_MODEL, QUOTA_ERRORS
from kira.backends.openai_media import media_kind
from kira.domain.cloud_catalog import status_url
from kira.domain.contracts import TERMINAL_STATES, KiraError
from kira.domain.edition import window_available
from kira.domain.mentions import extract_inline_mentions, format_prompt_with_mentions
from kira.domain.provider_choice import SETUP_KEY, SETUP_NEW, setup_state
from kira.domain.providers import PROVIDERS
from kira.domain.surfaces import SURFACE_TERMINAL
from kira.terminal import render as rd
from kira.terminal.chat import Turn
from kira.terminal.connection import Connection, error_text
from kira.terminal.texts import TOOL_BACKENDS, backend_label, qt_args
from kira.ui.preferences import read_preferences
from kira.ui.text import current_language, tr
from kira.ui.run_errors import run_error_presentation

Json = dict[str, Any]
#: Providers whose turns accept guidance while they work (the window's steeringAvailable).
STEERING_BACKENDS = frozenset({"openai_chatgpt", "openai_api", "ollama", "deepseek_account", "google_cloud", "openrouter",
                               "kira_cloud", "openai_compatible", "claude_api", "kira_local"})
#: Turns of a chat shown again when it is opened; older ones stay in the service.
REPLAY_TURNS = 10
ACTIVE = frozenset({"queued", "running", "awaiting_input", "cancelling"})


@dataclass(frozen=True)
class CloudRefusal:
    """A definitive preflight refusal, before the service accepted the prompt."""

    code: str
    draft: str

    def message(self, *, script: bool = False) -> str:
        if self.code == "PROVIDER_UNAVAILABLE":
            return (tr("Impossibile caricare il catalogo di Kira Cloud. Riprova tra poco.") + "\n" +
                    tr("Stato di Kira Cloud · {url}", url=status_url(current_language())))
        if script:
            return tr("Il modello Kira Cloud non è disponibile. Scegline un altro con --modello.")
        return tr("Il modello Kira Cloud non è disponibile. Scegline un altro con /modello "
                  "per ritrovare il messaggio nel campo di scrittura.")


def project_for(projects: list[Json], folder: Path) -> tuple[Json | None, bool]:
    """The project of ``folder``: its own, else the closest project that contains it.

    Returns the project and whether it was found through a parent folder. A project on the
    home folder or on the root of a drive counts only for that very folder: opening Kira in
    a folder below it must not silently work in the whole home.
    """
    try:
        here = folder.resolve()
    except OSError:
        here = folder.absolute()
    best: tuple[int, Json] | None = None
    for project in projects:
        try:
            root = Path(str(project.get("root") or "")).resolve()
        except OSError:
            continue
        if here == root:
            return project, False
        if sensitive_folder(root):
            continue
        if here.is_relative_to(root) and (best is None or len(root.parts) > best[0]):
            best = (len(root.parts), project)
    return (best[1], True) if best else (None, False)


def sensitive_folder(folder: Path) -> bool:
    """The home folder or the root of a drive: a project there reaches everything below."""
    try:
        here = folder.resolve()
    except OSError:
        return True
    return here == Path.home().resolve() or here == Path(here.anchor)


class Workspace:
    """The open project and chat; the service decides, this keeps what the terminal shows."""

    def __init__(self, connection: Connection, renderer: rd.Renderer, *,
                 commit: Callable[[RenderableType], None], changed: Callable[[], None]):
        self.connection = connection
        self.renderer = renderer
        self.commit = commit
        self.changed = changed
        self.preferences: Json = read_preferences(connection.paths.config)
        self.projects: list[Json] = []
        self.project: Json = {}
        self.from_parent = False
        self.sessions: list[Json] = []
        self.session: Json = {}
        self.backend = ""
        self.model = ""
        self.effort = ""
        self.pending_web_search = "disabled"
        self.pending_voice: Json = {}
        self.models: dict[str, list[Json]] = {}
        #: What each provider's discovery said about its account (Codex: signed in or not).
        self.accounts: dict[str, Json] = {}
        self.turns: dict[str, Turn] = {}
        self.order: list[str] = []
        self.queue_items: set[str] = set()
        self.kira_cloud: Json = {}
        self.cloud_catalog_updated_at = 0
        self.cloud_catalog_stale = False
        # A refused turn never started. Keep its original composer text for this chat only.
        self.cloud_refusal: CloudRefusal | None = None
        self._cloud_discovery: asyncio.Task[list[Json]] | None = None
        self._cloud_generation = 0
        self.problem = ""
        self.sending = False
        self._pump: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self.started_at = 0.0
        self.quota_warned = False
        #: Told when a turn seen live here ends, with its closing line («Fatto in N s») when it completed.
        self.turn_end: Callable[[Turn, RenderableType | None], None] | None = None

    # -- service --------------------------------------------------------------------------
    @property
    def enabled(self) -> list[str]:
        on = self.connection.enabled()
        return [name for name in PROVIDERS if name in on]

    @property
    def first_start(self) -> bool:
        """A new profile with no provider on yet: the choice opens, as in the window."""
        return setup_state(self.connection.settings.get(SETUP_KEY)) == SETUP_NEW and not self.enabled

    async def request(self, method: str, params: Json | None = None, **options: Any) -> Any:
        return await self.connection.request(method, params, **options)

    def start_pump(self) -> None:
        self._pump = asyncio.create_task(self._events())

    async def _events(self) -> None:
        while True:
            event = await self.connection.events.get()
            turn = self.turns.get(str(event.get("run_id", "")))
            if turn is None:
                continue
            if not turn.receive(event):
                # An event is missing (sent before the subscription): fetch the rest in order.
                self.spawn(self._catch_up(turn))
            if turn.ended:
                self._turn_ended(turn)
            self.changed()

    def spawn(self, work: Any) -> asyncio.Task:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self.say(error_text(task.exception(), tr("Operazione non riuscita.")), "error")  # type: ignore[arg-type]

    async def close(self) -> None:
        for task in [self._pump, *self._tasks]:
            if task is not None:
                task.cancel()
        for task in [self._pump, *self._tasks]:
            if task is not None:
                with contextlib.suppress(BaseException):
                    await task

    def say(self, text: str, level: str = "info") -> None:
        """A notice in the conversation (errors, confirmations)."""
        self.commit(self.renderer.notice(text, level))
        self.changed()

    # -- projects -------------------------------------------------------------------------
    async def load_projects(self) -> list[Json]:
        self.projects = list((await self.request("project.list")).get("projects", []))
        return self.projects

    async def create_project(self, folder: Path, name: str) -> Json:
        # Always read only, whatever the window's default: more access is a choice made with
        # /permessi, which asks for confirmation (the window shows it while creating).
        permission = "read_only"
        result = await self.request("project.create", {"name": name, "root": str(folder),
                                                       "instructions": "", "permission": permission})
        project = result["project"]
        self.projects.insert(0, project)
        return project

    def parent_notice(self) -> str:
        """Said when the project was found through a parent folder: where Kira works, and how."""
        if not self.from_parent or not self.project:
            return ""
        from kira.terminal.texts import permission_label

        return tr("Kira usa il progetto «{name}» della cartella superiore {root}: lavora su tutta quella cartella, "
                  "con il permesso «{permission}».", name=self.project.get("name"), root=self.project.get("root"),
                  permission=permission_label(str(self.project.get("permission") or "")))

    async def open_project(self, project: Json, *, from_parent: bool = False) -> None:
        self.project = dict(project)
        self.pending_web_search = "disabled"
        self.pending_voice = {}
        self.from_parent = from_parent
        self.cloud_refusal = None
        self.session = {}
        self.turns.clear()
        self.order.clear()
        await self.load_sessions()

    async def load_sessions(self) -> list[Json]:
        if not self.project:
            self.sessions = []
            return []
        result = await self.request("session.list", {"project_id": self.project["id"], "limit": 200})
        self.sessions = [row for row in result.get("sessions", []) if not row.get("team_id")]
        return self.sessions

    async def set_permission(self, permission: str) -> None:
        result = await self.request("project.update", {"project_id": self.project["id"],
                                                       "permission": permission})
        self.project = {**self.project, **result.get("project", {})}
        self.changed()

    # -- chats ----------------------------------------------------------------------------
    def last_session(self) -> Json:
        """The chat to continue: the one last chosen in the window, else the latest one."""
        selected = self.preferences.get("selected_sessions")
        wanted = selected.get(str(self.project.get("id", ""))) if isinstance(selected, dict) else None
        chosen = next((row for row in self.sessions if row.get("id") == wanted), None)
        if chosen is None and self.sessions:
            chosen = max(self.sessions, key=lambda row: str(row.get("updated_at") or row.get("created_at") or ""))
        return chosen or {}

    def default_model(self) -> None:
        """For a new chat: the provider and model of the project's latest chat, else none."""
        if self.backend and self.backend in self.enabled:
            return
        for row in sorted(self.sessions, key=lambda r: str(r.get("updated_at") or ""), reverse=True):
            if row.get("backend") in self.enabled:
                self.backend, self.model = str(row["backend"]), str(row.get("model") or "")
                self.effort = str((row.get("settings") or {}).get("reasoning_effort") or "")
                return
        self.backend = self.enabled[0] if self.enabled else ""
        self.model = ""

    def new_chat(self) -> None:
        self.pending_web_search = "disabled"
        self.pending_voice = {}
        self.cloud_refusal = None
        if self.session:
            self.backend = str(self.session.get("backend") or self.backend)
            self.model = str(self.session.get("model") or self.model)
        self.session = {}
        self.turns.clear()
        self.order.clear()
        self.changed()

    async def open_chat(self, session: Json) -> None:
        """Show a chat again: its latest turns, then live work if a turn is running."""
        result = await self.request("session.snapshot", {"project_id": self.project["id"],
                                                         "session_id": session["id"]})
        self.cloud_refusal = None
        self.pending_web_search = "disabled"
        self.pending_voice = {}
        self.session = dict(result.get("session", session))
        self.backend = str(self.session.get("backend") or "")
        self.model = str(self.session.get("model") or "")
        self.effort = str((self.session.get("settings") or {}).get("reasoning_effort") or "")
        self.turns.clear()
        self.order.clear()
        runs = [run for run in result.get("runs", []) if not run.get("team_id")]
        if len(runs) > REPLAY_TURNS:
            self.commit(rd.Renderer.dim(tr("… {count} turni precedenti: li trovi nella finestra di Kira.",
                                           count=len(runs) - REPLAY_TURNS) if window_available() else
                                        tr("… {count} turni precedenti non sono mostrati qui.",
                                           count=len(runs) - REPLAY_TURNS)))
            runs = runs[-REPLAY_TURNS:]
        for run in runs:
            # The turn is rebuilt from its events, from the start; its stored state comes last.
            turn = self._turn({**run, "state": "queued"}, replay=True)
            await self._catch_up(turn)
            if run.get("state") in TERMINAL_STATES:
                if not turn.ended:
                    turn.run.update(run)
                    turn.state = str(run["state"])
                    turn.end()
                self._turn_ended(turn)
            else:
                await self.request("run.subscribe", {"run_id": turn.id, "after_seq": turn.cursor})
        self.changed()

    def _turn(self, run: Json, *, own_prompt: str = "", replay: bool = False) -> Turn:
        turn = Turn(run, self.renderer, self.commit, own_prompt=own_prompt, replay=replay)
        turn.run.setdefault("model", self.model)
        turn.root = str(self.project.get("root") or "")
        self.turns[turn.id] = turn
        self.order.append(turn.id)
        return turn

    async def _catch_up(self, turn: Turn) -> None:
        while True:
            page = await self.request("run.events", {"run_id": turn.id, "after_seq": turn.cursor, "limit": 500})
            events = page.get("events", [])
            for event in events:
                turn.receive(event)
            if not page.get("has_more") or not events:
                break
        if turn.ended:
            self._turn_ended(turn)

    @property
    def active_turn(self) -> Turn | None:
        for run_id in reversed(self.order):
            turn = self.turns[run_id]
            if not turn.ended:
                return turn
        return None

    def last_turn(self) -> Turn | None:
        """The turn whose tools Ctrl+O shows: the latest one with tools or reasoning, else the latest."""
        turns = [self.turns[run_id] for run_id in reversed(self.order)]
        return next((turn for turn in turns if turn.steps or turn.reasoning.get("text")),
                    turns[0] if turns else None)

    @property
    def busy(self) -> bool:
        return self.sending or self.active_turn is not None

    @property
    def api_media(self) -> str:
        # Script mode and restored sessions can select a model without discovery.
        return media_kind(self.model) if self.backend == "openai_api" else ""

    def tools_for_new_chat(self) -> bool:
        if self.api_media:
            return False
        if self.backend in TOOL_BACKENDS:
            return True
        row = next((m for m in self.models.get(self.backend, []) if m.get("id") == self.model), {})
        caps = row.get("capabilities", {})
        return bool(isinstance(caps, dict) and (caps.get("tools") or row.get("tools_metadata")))

    async def _create_session(self) -> None:
        if self.backend not in TOOL_BACKENDS and self.backend not in self.models:
            # Local servers say per model whether they take tools: ask before the chat is made.
            with contextlib.suppress(KiraError, OSError, ConnectionError, TimeoutError):
                await asyncio.wait_for(self.discover(self.backend), 15)
        settings: Json = {"tools": self.tools_for_new_chat()}
        params: Json = {"project_id": self.project["id"], "backend": self.backend, "model": self.model,
                        "settings": settings}
        if self.api_media:
            if self.api_media == "audio" and self.pending_voice.get("model") == self.model:
                settings["voice"] = self.pending_voice
        else:
            params["handoff"] = "New session; use explicit project memory as portable context."
            if self.backend == "openai_api":
                settings["web_search"] = self.pending_web_search
            if self.effort:
                settings["reasoning_effort"] = self.effort
        result = await self.request("session.create", params)
        self.session = result["session"]
        self.pending_web_search = "disabled"
        self.pending_voice = {}
        self.sessions.insert(0, self.session)

    def expand_mentions(self, prompt: str) -> str:
        """@file, @folder, @git… become context blocks, with the window's rules."""
        _, mentions = extract_inline_mentions(prompt)
        if not mentions:
            return prompt
        root = Path(str(self.project.get("root") or "")) if self.project else None
        enriched, _effects = format_prompt_with_mentions(prompt, [], root)
        return enriched

    async def send(self, prompt: str, *, mode: str = "execute", attachments: list[str] | None = None,
                   draft: str | None = None) -> bool:
        """Send a message: a new turn, guidance to the running turn, or a queued request."""
        if not self.project:
            self.say(tr("Apri un progetto e scegli esplicitamente un modello."), "warning")
            return False
        if not self.backend or not self.model:
            self.say(tr("Scegli un modello con /modello prima di scrivere."), "warning")
            return False
        if self.backend not in self.enabled:
            self.say(tr("Il provider {provider} è spento: accendilo con /provider.",
                        provider=backend_label(self.backend)), "warning")
            return False
        media = self.api_media if self.backend == "openai_api" else ""
        if media:
            if self.busy or mode != "execute":
                self.say(tr("Invia una richiesta alla volta in modalità Esegui."), "warning")
                return False
            if media == "audio" and (attachments or len(prompt) > 4096):
                self.say(tr("Per la voce usa solo testo, fino a 4.096 caratteri."), "warning")
                return False
        active = self.active_turn
        if active is not None:
            if (self.backend in STEERING_BACKENDS and active.state in {"running", "awaiting_input"}
                    and not attachments):
                return await self._steer(active, prompt)
            return await self._enqueue(prompt, mode, attachments or [])
        self.sending = True
        self.cloud_refusal = None
        self.changed()
        try:
            if not self.session:
                await self._create_session()
            # Media requests take a literal brief or speech text. Never append
            # local file contents, project history or agent instructions.
            effective = prompt if media else self.expand_mentions(prompt)
            params: Json = {"session_id": self.session["id"], "prompt": effective, "mode": mode,
                            "request_id": str(uuid.uuid4()), "surface": SURFACE_TERMINAL}
            if attachments:
                params["attachments"] = attachments
            # Only the service can confirm a missing model. The picker may still show an older list.
            generation = self._cloud_generation if self.backend == "kira_cloud" else None
            try:
                result = await self.request("run.start", params)
            except KiraError as exc:
                if generation is None or exc.code not in {"MODEL_UNAVAILABLE", "PROVIDER_UNAVAILABLE"}:
                    raise
                if generation != self._cloud_generation or self.session.get("id") != params["session_id"]:
                    return False
                self.cloud_refusal = CloudRefusal(exc.code, prompt if draft is None else draft)
                self.say(self.cloud_refusal.message(), "warning")
                return False
            run = result["run"]
            turn = self._turn(run, own_prompt=prompt)
            self.started_at = time.monotonic()
            replay = await self.request("run.subscribe", {"run_id": turn.id, "after_seq": 0})
            for event in replay.get("events", []):
                turn.receive(event)
            if replay.get("has_more"):
                await self._catch_up(turn)
            return True
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            self.say(error_text(exc, tr("Avvio non riuscito")), "error")
            return False
        finally:
            self.sending = False
            self.changed()

    async def _steer(self, turn: Turn, prompt: str) -> bool:
        try:
            result = await self.request("run.steer", {"run_id": turn.id, "prompt": prompt,
                                                      "request_id": str(uuid.uuid4())})
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            self.say(error_text(exc, tr("Indicazioni non consegnate")), "error")
            return False
        state = str(result.get("delivery_state") or ("provider_accepted" if result.get("accepted") else "unknown"))
        label = {"queued": tr("Indicazioni in attesa del prossimo passaggio"),
                 "submitted": tr("Indicazioni inviate al provider"),
                 "provider_accepted": tr("Indicazioni ricevute dal provider"),
                 "not_delivered": tr("Indicazioni non consegnate")}.get(state, tr("Consegna delle indicazioni da verificare"))
        self.say(label, "warning" if state == "not_delivered" else "info")
        return state != "not_delivered"

    async def _enqueue(self, prompt: str, mode: str, attachments: list[str]) -> bool:
        if not self.session:
            self.say(tr("Un’altra chat sta lavorando. Puoi accodare una richiesta separata per questa chat."), "warning")
            return False
        params: Json = {"session_id": self.session["id"], "prompt": self.expand_mentions(prompt), "mode": mode,
                        "request_id": str(uuid.uuid4()), "surface": SURFACE_TERMINAL}
        if attachments:
            params["attachments"] = attachments
        try:
            result = await self.request("queue.add", params)
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            self.say(error_text(exc, tr("Richiesta non accodata")), "error")
            return False
        item = result.get("item") or {}
        self.queue_items.add(str(item.get("item_id") or item.get("id") or ""))
        self.say(tr("In coda: parte quando Kira finisce il turno in corso."))
        return True

    async def watch_queue(self) -> None:
        """Follow requests queued from here: each one becomes a turn once the service starts it."""
        while self.queue_items and self.project:
            await asyncio.sleep(1)
            if self.active_turn is not None:
                continue
            try:
                listing = await self.request("queue.list", {"project_id": self.project["id"]})
            except (KiraError, OSError, ConnectionError, TimeoutError):
                continue
            for item in listing.get("items", []):
                identity = str(item.get("item_id") or item.get("id") or "")
                run_id = str(item.get("run_id") or "")
                if identity in self.queue_items and run_id:
                    self.queue_items.discard(identity)
                    if run_id not in self.turns:
                        turn = self._turn({"id": run_id, "state": "running", "session_id": item.get("session_id")},
                                          own_prompt=str(item.get("prompt") or ""))
                        await self.request("run.subscribe", {"run_id": run_id, "after_seq": 0})
                        await self._catch_up(turn)
                elif identity in self.queue_items and item.get("status") in {"removed", "failed", "cancelled"}:
                    self.queue_items.discard(identity)
            self.changed()

    async def cancel(self) -> bool:
        turn = self.active_turn
        if turn is None:
            return False
        try:
            await self.request("run.cancel", {"run_id": turn.id})
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            self.say(error_text(exc, tr("Arresto non riuscito")), "error")
            return False
        return True

    async def approve(self, decision: str) -> None:
        turn = self.active_turn
        if turn is None or not turn.approval:
            return
        approval = turn.approval
        try:
            await self.request("run.approve", {"run_id": turn.id, "approval_id": approval["approval_id"],
                                               "decision": decision})
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            self.say(error_text(exc, tr("Impossibile inviare la decisione. Riprova.")), "error")
            return
        if turn.approval is approval:
            turn.approval = {}
        self.changed()

    async def answer(self, text: str) -> None:
        turn = self.active_turn
        if turn is None or not turn.question:
            return
        question = turn.question
        answers = {}
        for entry in question.get("questions", []):
            options = [str(option.get("label")) for option in entry.get("options") or [] if isinstance(option, dict)]
            value = text.strip()
            if value.isdigit() and 1 <= int(value) <= len(options):
                value = options[int(value) - 1]
            answers[str(entry.get("id"))] = {"answers": [value]}
        try:
            await self.request("input.answer", {"run_id": turn.id, "request_id": question["request_id"],
                                                "answers": answers})
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            self.say(error_text(exc, tr("Risposta non inviata")), "error")
            return
        turn.question = {}
        self.changed()

    def _turn_ended(self, turn: Turn) -> None:
        if getattr(turn, "_closed_here", False):
            return
        turn._closed_here = True  # type: ignore[attr-defined]
        self._show_error(turn)
        if self.backend == "kira_cloud" and not turn.replay:
            outcome = turn.run.get("outcome")
            code = outcome.get("error_code") if isinstance(outcome, dict) else None
            if code == "payment_required" and self.kira_cloud.get("connected") is True:
                self.kira_cloud.update(payment_required=True, plan_active=False, quota=None, eco_overflow_until="")
            if code == "payment_required" or (isinstance(code, str) and code in QUOTA_ERRORS):
                self.spawn(self.refresh_kira_cloud())
            usage = turn.usage
            quota = self.quota()
            if quota:
                for field, part in (("quota_month_used_pct", "month"), ("quota_eco_used_pct", "eco")):
                    value = usage.get(field)
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100:
                        quota.setdefault(part, {})["used_pct"] = round(float(value), 1)
                self._quota_warning(quota)
        if self.queue_items:
            self.spawn(self.watch_queue())
        if not turn.replay and self.turn_end is not None:
            finale = None
            if turn.state == "completed":
                seconds = max(0, round((turn.finished or time.monotonic()) - turn.started))
                month_used = self.month_used() if self.backend == "kira_cloud" else None
                usage_line = turn.api_usage_line(float(self.preferences.get("openai_api_eur_per_usd") or 0))
                finale = rd.Renderer.finale(seconds, len(turn.steps), month_used, usage_line)
            self.turn_end(turn, finale)

    def _quota_warning(self, quota: Json) -> None:
        """The window's notice when the month's quota passes its warning level (once here)."""
        month = quota.get("month") if isinstance(quota.get("month"), dict) else None
        used = month.get("used_pct") if isinstance(month, dict) else None
        warn_at = quota.get("warn_at_pct", 80)
        if (self.quota_warned or self.model == ECO_MODEL or not isinstance(used, (int, float))
                or not isinstance(warn_at, (int, float)) or used < warn_at or used >= 100):
            return
        self.quota_warned = True
        title = (tr("Hai usato l'80% della quota del mese") if round(warn_at) == 80
                 else qt_args(tr("Hai usato il %1% della quota del mese"), round(warn_at)))
        self.say(title + ". " + tr("Testi lunghi, file, immagini e agente consumano di più.") + " " +
                 tr("Per le richieste semplici puoi passare a Kira Eco: ha un uso libero ogni giorno che non tocca la quota del mese."),
                 "warning")

    def _show_error(self, turn: Turn) -> None:
        if getattr(turn, "_error_shown", False):
            return
        presentation = run_error_presentation(turn.run, "", fallback_backend=str(self.session.get("backend") or ""),
                                              fallback_model=self.model, report=False, terminal=True)
        turn._error_shown = True  # type: ignore[attr-defined]
        if not presentation.get("visible"):
            if turn.state == "cancelled" and not turn.replay:
                self.commit(rd.Renderer.dim(tr("Annullato")))
            return
        lines = [str(presentation.get("title") or "")]
        for key in ("summary", "errorPreview"):
            value = str(presentation.get(key) or "")
            if value and value not in lines:
                lines.append(value)
        self.commit(self.renderer.notice("\n".join(lines), "error"))

    # -- models and accounts ---------------------------------------------------------------
    def clear_cloud(self) -> None:
        """Invalidate a pending response when signing out or switching the provider off."""
        self._cloud_generation += 1
        self.cloud_refusal = None
        self._cloud_discovery = None
        self.kira_cloud = {}
        self.models.pop("kira_cloud", None)
        self.accounts.pop("kira_cloud", None)
        self.cloud_catalog_updated_at = 0
        self.cloud_catalog_stale = False

    async def _cloud_models(self, force: bool, generation: int) -> list[Json]:
        if generation != self._cloud_generation:
            return []
        params = {"backend": "kira_cloud", "language": current_language(), "force": force}
        try:
            result = await self.request("backend.discover", params, timeout=60)
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            if generation != self._cloud_generation:
                return []
            if isinstance(exc, KiraError) and exc.code in {"AUTH_REQUIRED", "PROVIDER_DISABLED"}:
                self.clear_cloud()
                return []
            self.cloud_catalog_stale = True
            return self.models.get("kira_cloud", [])
        if generation != self._cloud_generation or "kira_cloud" not in self.enabled:
            return []
        account = result.get("account")
        if (result.get("error_code") in {"AUTH_REQUIRED", "PROVIDER_DISABLED"}
                or (isinstance(account, dict) and account.get("connected") is False)):
            self.clear_cloud()
            return []
        if isinstance(account, dict):
            self.accounts["kira_cloud"] = account
            if account.get("connected") is True and not self.kira_cloud.get("connected"):
                self.kira_cloud = dict(account)
        if result.get("available") is False:
            self.cloud_catalog_stale = True
            return self.models.get("kira_cloud", [])
        models = [row for row in result.get("models", []) if isinstance(row, dict)]
        self.models["kira_cloud"] = models
        self.cloud_catalog_stale = result.get("catalog_stale") is True
        stamp = result.get("catalog_updated_at")
        if type(stamp) is int and stamp > 0:
            self.cloud_catalog_updated_at = stamp
        return models

    async def discover(self, backend: str, *, force: bool = False) -> list[Json]:
        if backend == "kira_cloud":
            if self._cloud_discovery is not None:
                return await asyncio.shield(self._cloud_discovery)
            task = asyncio.create_task(self._cloud_models(force, self._cloud_generation))
            self._cloud_discovery = task
            try:
                return await task
            finally:
                if self._cloud_discovery is task:
                    self._cloud_discovery = None
        result = await self.request("backend.discover", {"backend": backend}, timeout=60)
        models = [row for row in result.get("models", []) if isinstance(row, dict)]
        self.models[backend] = models
        if isinstance(result.get("account"), dict):
            self.accounts[backend] = result["account"]
        return models

    def account_notice(self) -> str:
        """Warn before sending when the selected provider lacks its credentials.

        Only what Codex knows without asking OpenAI: a sign-in that expired still counts as
        signed in here, and the first request explains it.
        """
        if self.backend == "openai_api" and self.accounts.get(self.backend, {}).get("configured") is False:
            return tr("Manca la chiave API OpenAI. Apri /provider, scegli OpenAI API e premi Ctrl+A.")
        account = self.accounts.get(self.backend) if self.backend == "codex" else None
        if not account or account.get("connected") is not False or account.get("requires_openai_auth") is False:
            return ""
        return tr("Codex non è collegato a un account ChatGPT: per accedere scrivi /provider, scegli Codex e "
                  "premi Ctrl+A.")

    def model_row(self) -> Json:
        return next((row for row in self.models.get(self.backend, []) if row.get("id") == self.model), {})

    def model_label(self) -> str:
        if self.backend == "kira_cloud" and self.model == ECO_MODEL:
            return "Kira Eco"
        row = self.model_row()
        return str(row.get("name") or self.model or tr("nessun modello"))

    async def choose_model(self, backend: str, model: str, effort: str = "") -> str:
        """Use ``model`` from now on: in this chat when the provider is the same, else in a new chat."""
        target_media = media_kind(model) if backend == "openai_api" else ""
        media_switch = bool(self.api_media or target_media)
        if media_switch and self.busy:
            return tr("Kira sta lavorando: cambia il modello quando ha finito.")
        if target_media:
            effort = ""
        if self.session and backend == self.session.get("backend") and not media_switch:
            if self.busy:
                return tr("Kira sta lavorando: cambia il modello quando ha finito.")
            params: Json = {"project_id": self.project["id"], "session_id": self.session["id"], "model": model}
            if effort or self.effort:
                params["reasoning_effort"] = effort
            result = await self.request("session.configure", params)
            self.session = result.get("session", self.session)
            self.backend, self.model, self.effort = backend, model, effort
            return ""
        if media_switch and (backend, model) == (self.backend, self.model):
            return ""
        # new_chat restores the outgoing session's selection. Apply the new
        # route afterwards so a provider switch cannot use the old account.
        switched = bool(self.session)
        if switched:
            self.new_chat()
        if backend != self.backend or media_switch:
            self.pending_web_search = "disabled"
            self.pending_voice = {}
        self.backend, self.model, self.effort = backend, model, effort
        if switched and media_switch:
            return tr("Nuova chat con {model}. Non trasferisco la cronologia della chat precedente.",
                      model=self.model_label())
        if switched:
            return tr("Il provider cambia: la conversazione continua in una chat nuova con {model}.",
                      model=self.model_label())
        return ""

    async def refresh_kira_cloud(self) -> Json:
        if "kira_cloud" not in self.enabled:
            self.clear_cloud()
            return {}
        try:
            generation = self._cloud_generation
            status = await self.request("backend.account", {"backend": "kira_cloud", "action": "refresh"})
            if generation != self._cloud_generation or "kira_cloud" not in self.enabled:
                return {}
            if status.get("connected") is False or (self.kira_cloud.get("email")
                                                    and status.get("email") != self.kira_cloud["email"]):
                self.clear_cloud()
            self.kira_cloud = dict(status)
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            if generation != self._cloud_generation:
                return {}
            # A temporary outage must not disable scheduled catalog checks.
            if isinstance(exc, KiraError) and exc.code in {"AUTH_REQUIRED", "PROVIDER_DISABLED"}:
                self.clear_cloud()
        self.changed()
        return self.kira_cloud

    def quota(self) -> Json:
        quota = self.kira_cloud.get("quota")
        if self.kira_cloud.get("payment_required") is True:
            return {}
        return quota if isinstance(quota, dict) and self.kira_cloud.get("connected") is True else {}

    def month_used(self) -> float | None:
        part = self.quota().get("month")
        value = part.get("used_pct") if isinstance(part, dict) else None
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
