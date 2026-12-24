"""Interactive Kira Terminal: connect, find the project of this folder, then the conversation."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import signal
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import ANSI
from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.text import Text

from kira.domain.contracts import KiraError
from kira.terminal import commands, look
from kira.terminal import render as rd
from kira.terminal.app import TerminalUI, header, history_path, tidy
from kira.terminal.connection import Connection, ServiceProblem, error_text
from kira.terminal.texts import ago
from kira.terminal.workspace import Workspace, project_for, sensitive_folder
from kira.ui.text import tr

RECONNECT_SECONDS = 2.0
CLOUD_REFRESH_SECONDS = 15 * 60
CLOUD_CHECK_SECONDS = 5


async def _yes_no(question: str, *, default: bool) -> bool:
    hint = tr("[S/n]") if default else tr("[s/N]")
    # The question wraps at words; only the short hint stays on the prompt's line.
    width = max(30, shutil.get_terminal_size((80, 24)).columns - 1)
    print(tidy("\n".join(textwrap.wrap(rd.clean(question), width))), flush=True)  # the folder's name is in it
    try:
        answer: str = await PromptSession().prompt_async(ANSI(f"{hint} "))
    except (EOFError, KeyboardInterrupt):
        return False
    answer = answer.strip().casefold()
    if not answer:
        return default
    return answer[0] in {"s", "y"}


async def choose_project(ui: TerminalUI, folder: Path) -> bool:
    """The project of this folder: found, created after one question, or chosen from the list."""
    workspace = ui.workspace
    await workspace.load_projects()
    project, from_parent = project_for(workspace.projects, folder)
    if project is not None:
        await workspace.open_project(project, from_parent=from_parent)
        return True
    name = folder.resolve().name or str(folder.resolve())
    ui.screen_used = True  # a question under «Mi collego a Kira…»: it goes up with the rest
    if sensitive_folder(folder):
        ui.flush_now()
        print(tidy(ui.renderer.ansi(ui.renderer.notice(
            tr("Questa è la cartella {folder}: un progetto qui darebbe a Kira accesso a tutto quello che contiene.",
               folder=str(folder.resolve())), "warning"))))
        create = await _yes_no(tr("Vuoi davvero creare un progetto in questa cartella?"), default=False)
    else:
        create = await _yes_no(tr("Questa cartella non è ancora un progetto di Kira. Creo il progetto «{name}» "
                                  "in sola lettura?", name=name), default=True)
    if create:
        created = await workspace.create_project(folder.resolve(), name)
        await workspace.open_project(created)
        workspace.say(tr("Progetto «{name}» creato in sola lettura: Kira legge i file ma non li cambia e non "
                         "esegue comandi. Per darle di più usa /permessi.", name=name))
        return True
    if not workspace.projects:
        print(tr("Nessun progetto aperto. Apri Kira Terminal nella cartella di un progetto."))
        return False
    await commands.projects(ui)
    return bool(workspace.project)


async def keep_connected(ui: TerminalUI) -> None:
    """When the service goes away (restart, update), reconnect and follow the running turn again."""
    workspace = ui.workspace
    connection = workspace.connection
    while True:
        await asyncio.sleep(RECONNECT_SECONDS)
        if connection.alive:
            continue
        workspace.problem = tr("Connessione al servizio persa: Kira Terminal si ricollega…")
        ui.changed()
        if workspace._pump is not None:
            workspace._pump.cancel()
        await connection.close()
        try:
            await connection.open()
        except ServiceProblem as exc:
            workspace.problem = str(exc).splitlines()[0]
            ui.changed()
            continue
        workspace.problem = ""
        workspace.start_pump()
        turn = workspace.active_turn
        if turn is not None:
            with contextlib.suppress(KiraError, OSError, ConnectionError, TimeoutError):
                await workspace.request("run.subscribe", {"run_id": turn.id, "after_seq": turn.cursor})
                await workspace._catch_up(turn)
        workspace.say(tr("Di nuovo collegato al servizio di Kira."))
        # A service of another version, idle, may have been replaced while reconnecting: say so.
        for notice in connection.take_notices():
            workspace.say(notice, "warning")


async def refresh_cloud_catalog(workspace: Workspace) -> None:
    """Update the next model picker silently. An open picker keeps its snapshot and input."""
    due = time.monotonic() + CLOUD_REFRESH_SECONDS
    previous = time.time()
    while True:
        await asyncio.sleep(CLOUD_CHECK_SECONDS)
        # Monotonic time can stop during suspend. Notice a gap even for a short sleep.
        now = time.time()
        if now - previous >= 2 * CLOUD_CHECK_SECONDS:
            due = time.monotonic()  # stay due if the service has yet to reconnect
        previous = now
        if time.monotonic() < due:
            continue
        if (not workspace.connection.alive or "kira_cloud" not in workspace.enabled
                or workspace.kira_cloud.get("connected") is not True):
            continue
        with contextlib.suppress(KiraError, OSError, ConnectionError, TimeoutError):
            await workspace.discover("kira_cloud", force=True)
        previous = time.time()
        due = time.monotonic() + CLOUD_REFRESH_SECONDS


async def run_interactive(*, continue_last: bool) -> int:
    renderer = rd.Renderer(width=80)  # no colors with NO_COLOR or TERM=dumb
    connection = Connection()
    ui: TerminalUI | None = None
    holder: dict[str, TerminalUI] = {}

    def commit(block: object) -> None:
        holder["ui"].commit(block)  # type: ignore[arg-type]

    def changed() -> None:
        if "ui" in holder:
            holder["ui"].changed()

    connecting = tidy(renderer.ansi(rd.Renderer.dim(tr("Mi collego a Kira…"))))
    print(connecting, flush=True)
    try:
        await connection.open(wait_update=lambda text: print(
            tidy(renderer.ansi(renderer.notice(text, "warning"))), flush=True))
    except ServiceProblem as exc:
        print(tidy(renderer.ansi(renderer.notice(str(exc), "error"))), file=sys.stderr)
        return 1
    workspace = Workspace(connection, renderer, commit=commit, changed=changed)
    ui = holder["ui"] = TerminalUI(workspace, renderer, history_path(workspace))
    closing = close_on_signals(ui)
    watcher: asyncio.Task | None = None
    announcer: asyncio.Task | None = None
    ui.screen_used = False
    try:
        if workspace.first_start:
            ui.screen_used = True
            print(tidy(renderer.ansi(renderer.notice(
                tr("Benvenuto in Kira. Scegli con quali provider lavorare: Kira non contatta un provider finché non "
                   "lo accendi."), "info"))))
            await commands.providers(ui)
        if not await choose_project(ui, Path.cwd()):
            return 0
        workspace.default_model()
        workspace.start_pump()
        chosen = workspace.last_session() if continue_last else {}
        if chosen:
            # The header names the chat's own provider and model.
            workspace.backend = str(chosen.get("backend") or workspace.backend)
            workspace.model = str(chosen.get("model") or workspace.model)
        if workspace.backend in workspace.enabled:
            with contextlib.suppress(KiraError, OSError, ConnectionError, TimeoutError):
                await asyncio.wait_for(workspace.discover(workspace.backend), 10)
        if "kira_cloud" in workspace.enabled:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(workspace.refresh_kira_cloud(), 8)
        # A clean start: what was on screen goes up into the history and the header starts
        # from the first row («Mi collego a Kira…» goes away when nothing came after it).
        ui.begin(header(workspace), clean=look.sequences_allowed(),
                 erase_lines=0 if ui.screen_used else connecting.count("\n") + 1)
        for notice in connection.take_notices():
            workspace.say(notice, "warning")
        if workspace.parent_notice():
            host = str(workspace.project.get("permission")) in {"trusted_host", "full_access"}
            workspace.say(workspace.parent_notice(), "warning" if host else "info")
        if chosen:
            await workspace.open_chat(chosen)
        elif continue_last:
            workspace.say(tr("Nessuna chat da continuare in questo progetto: ne inizia una nuova."))
        elif workspace.sessions:
            ui.commit(welcome(workspace.last_session()))
        if not workspace.enabled:
            workspace.say(tr("Nessun provider acceso: scegline uno con /provider."), "warning")
        elif not workspace.model:
            workspace.say(tr("Scegli un modello con /modello prima di scrivere."), "warning")
        elif workspace.account_notice():
            workspace.say(workspace.account_notice(), "warning")
        workspace.spawn(refresh_cloud_catalog(workspace))
        watcher = asyncio.create_task(keep_connected(ui))
        announcer = asyncio.create_task(announce_update(ui))
        await ui.run()
        return 0
    except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
        ui.flush_now()
        print(tidy(renderer.ansi(renderer.notice(error_text(exc, tr("Operazione non riuscita.")), "error"))),
              file=sys.stderr)
        return 1
    finally:
        ui.holding = False
        with contextlib.suppress(Exception):
            ui.flush_now()  # what was said before leaving early (no project, an error)
        ui.give_mouse_back()
        ui.signals.restore()
        closing()
        for task in (watcher, announcer):
            if task is not None:
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
        await workspace.close()
        await connection.close()


async def announce_update(ui: TerminalUI) -> None:
    """A new version, said once in the conversation; the start never waits for it (kira.terminal.update)."""
    from kira.terminal import update

    text = await update.startup_notice(ui.workspace.connection.paths)
    if text:
        ui.workspace.say(text, "info")


def close_on_signals(ui: TerminalUI) -> Callable[[], None]:
    """Closed from outside (SIGTERM, SIGHUP: ``kill``, the window closed): the tab is given back first.

    The tab's title and Windows Terminal's progress ring are put back as on a normal exit; then
    the signal does what it always does. Returns what removes the handlers (POSIX only).
    """
    loop = asyncio.get_running_loop()
    handled: list[signal.Signals] = []

    def closed(number: signal.Signals) -> None:
        ui.give_mouse_back()
        ui.signals.restore()
        signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)

    for number in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGHUP", None)):
        if number is None:
            continue
        with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
            loop.add_signal_handler(number, closed, number)
            handled.append(number)

    def remove() -> None:
        for number in handled:
            with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
                loop.remove_signal_handler(number)

    return remove


def welcome(session: dict) -> RenderableType:
    """The project's last chat, when it was used, and how to go on with it."""
    title = rd.clean(session.get("title") or tr("Nuova chat"))
    line = Text.assemble((tr("Ultima chat") + ": ", rd.MUTED), (f"«{title}»", "bold"))
    when = ago(str(session.get("updated_at") or session.get("created_at") or ""))
    if when:
        line.append("  ·  " + when, style=rd.MUTED)
    hint = Text.assemble((tr("per continuarla:") + " ", rd.MUTED), ("kira -c", f"bold {rd.ACCENT}"))
    return Group(Welcome(line, hint), Text(""))


class Welcome:
    """The last chat, then «per continuarla: kira -c» on the same line when it fits, else on its own.

    The command is never split: a copied «kira» without its «-c» would open a new chat.
    """

    def __init__(self, line: Text, hint: Text):
        self.line, self.hint = line, hint

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        together = Text.assemble(self.line, ("  ·  ", rd.MUTED), self.hint)
        if together.cell_len <= options.max_width:
            yield together
            return
        yield self.line
        if self.hint.cell_len <= options.max_width:
            yield self.hint
        else:
            command = self.hint.plain.rsplit(" ", 2)
            yield Text(" ".join(command[:-2]), style=rd.MUTED)
            yield Text(" ".join(command[-2:]), style=f"bold {rd.ACCENT}", no_wrap=True)


def main(*, continue_last: bool = False) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.stderr.write(tr("Kira Terminal ha bisogno di un terminale. Da uno script usa: kira -p \"richiesta\" "
                            "(oppure: echo \"richiesta\" | kira -p).") + "\n")
        return 2
    from kira.terminal.desktop_only import forget_desktop_autostart

    forget_desktop_autostart()  # after switching from Kira Desktop: its entry would start nothing
    try:
        return asyncio.run(run_interactive(continue_last=continue_last))
    except KeyboardInterrupt:
        return 130
