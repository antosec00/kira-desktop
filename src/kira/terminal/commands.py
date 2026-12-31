"""Slash commands and the panels they open.

Names follow the app's language in the suggestions (``/nuova`` in Italian, ``/new`` in
English); both spellings always work, like the window's Italian aliases, so habits and
notes keep working when the language changes.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import webbrowser
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from rich.console import Group, RenderableType
from rich.text import Text

from kira.backends.kira_cloud import ECO_MODEL
from kira.backends.openai_media import catalog_entry
from kira.domain.cloud_catalog import selection_missing, status_url
from kira.domain.contracts import KiraError
from kira.domain.edition import window_available
from kira.domain.mentions import parse_inline_slash_command
from kira.domain.providers import PROVIDER_SWITCHES, PROVIDERS
from kira.domain.voice import options_for
from kira.terminal import look, panels
from kira.terminal import render as rd
from kira.terminal.connection import error_text
from kira.terminal.desktop_only import desktop_only_text
from kira.terminal.texts import (HOST_PERMISSIONS, PERMISSIONS, backend_label, effort_label, permission_description,
                                 permission_label, provider_need, qt_args)
from kira.ui import model_catalog
from kira.ui.preferences import read_preferences, write_preferences
from kira.ui.text import tr
from kira.ui.text import current_language

if TYPE_CHECKING:
    from kira.terminal.app import TerminalUI

Json = dict[str, Any]

#: (action, Italian names, English names, what it does).
COMMANDS: tuple[tuple[str, tuple[str, ...], tuple[str, ...], Callable[[], str]], ...] = (
    ("chat", ("/chat",), ("/chat",), lambda: tr("Chat del progetto: cerca, apri, rinomina")),
    ("new", ("/nuova",), ("/new", "/clear", "/reset"), lambda: tr("Nuova chat")),
    ("projects", ("/progetti",), ("/projects",), lambda: tr("Progetti")),
    ("model", ("/modello",), ("/model",), lambda: tr("Provider e modello")),
    ("quota", ("/quota",), ("/usage",), lambda: tr("Quota di Kira Cloud")),
    ("permissions", ("/permessi",), ("/permissions",), lambda: tr("Permessi del progetto")),
    ("provider", ("/provider", "/account"), ("/providers",), lambda: tr("Provider e account")),
    ("attach", ("/allega",), ("/attach",), lambda: tr("Allega un’immagine dal suo percorso")),
    ("sound", ("/suono",), ("/sound",), lambda: tr("Suono a fine lavoro: acceso o spento")),
    ("animations", ("/animazioni",), ("/animations",), lambda: tr("Animazioni: accese o spente")),
    ("mouse", ("/mouse",), ("/mouse",), lambda: tr("Mouse nel campo di testo: acceso o spento")),
    ("update", ("/aggiorna",), ("/update",), lambda: tr("Aggiornamenti: controlla ora, oppure acceso o spento")),
    ("help", ("/aiuto",), ("/help", "/?"), lambda: tr("Comandi e tasti")),
    ("exit", ("/esci",), ("/exit", "/quit"), lambda: tr("Esci da Kira Terminal")),
)
#: The window's own commands that work here too (kira.domain.mentions).
WINDOW_COMMANDS = {"/plan", "/review", "/execute", "/recap", "/research", "/clear"}
#: The window's commands that belong to later rounds of Kira Terminal.
LATER = {"/compact", "/goal", "/editor", "/diff", "/checkpoint", "/spotlight"}
#: Of those, the ones that open a part of the window: only Kira Desktop has them.
WINDOW_ONLY = {"/editor", "/diff", "/spotlight"}


def _names(entry: tuple[str, tuple[str, ...], tuple[str, ...], Callable[[], str]]) -> tuple[str, ...]:
    _action, italian, english, _description = entry
    names = (italian + english) if current_language() == "it" else (english + italian)
    return tuple(dict.fromkeys(names))


def matching(query: str) -> list[tuple[str, str]]:
    """Suggestions for ``/query``: the name in the app's language and what it does."""
    query = query.casefold()
    out: list[tuple[str, str]] = []
    for entry in COMMANDS:
        names = _names(entry)
        hit = next((name for name in names if name[1:].startswith(query)), None)
        if hit is not None or (query and query in entry[3]().casefold()):
            out.append((hit if hit is not None and hit != names[0] and query else names[0], entry[3]()))
    for name, description in (("/plan", tr("Modalità Pianifica")), ("/review", tr("Modalità Revisione")),
                              ("/research", tr("Indagine e verifica fonti"))):
        if name[1:].startswith(query):
            out.append((name, description))
    return out


def parse(text: str) -> tuple[str, str] | None:
    """(action, argument) for a command line, or None for a message to Kira."""
    stripped = text.strip()
    if not stripped.startswith("/") or stripped.startswith("//"):
        return None
    head, _, rest = stripped.partition(" ")
    head = head.casefold()
    for entry in COMMANDS:
        if head in entry[1] + entry[2]:
            return entry[0], rest.strip()
    window = parse_inline_slash_command(stripped)
    if window is not None:
        command, argument = window
        if command == "/clear":
            return "new", ""
        if command in WINDOW_COMMANDS:
            return command, argument
        return "later", command
    return "unknown", head


async def run(ui: TerminalUI, name: str, argument: str, raw: str) -> None:
    """A command typed in the composer."""
    workspace = ui.workspace
    if name in {"/plan", "/review", "/recap", "/research"} and workspace.backend == "openai_api" and workspace.api_media:
        workspace.say(tr("Invia una richiesta alla volta in modalità Esegui."), "warning")
        return
    if name == "exit":
        ui.leave()
    elif name == "new":
        workspace.new_chat()
        workspace.say(tr("Nuova chat: il prossimo messaggio la crea."))
    elif name in {"/plan", "/review", "/execute", "/recap"}:
        if not argument:
            workspace.say(tr("Scrivi la richiesta dopo il comando, per esempio: {example}",
                             example=f"{name} …"), "warning")
            return
        if workspace.backend == "openai_api" and workspace.api_media:
            if await workspace.send(argument, attachments=[str(item["id"]) for item in ui.attachments]):
                ui.attachments = []
        else:
            await workspace.send(argument, mode=name[1:], draft=raw)
    elif name == "/research":
        if not argument:
            workspace.say(tr("Scrivi il tema dopo il comando, per esempio: {example}", example="/research …"),
                          "warning")
            return
        await workspace.send(tr("[Direttiva /research · Indagine strutturata e verifica delle fonti]\n"
                                "Analizza in profondità il seguente tema, verifica i fatti e cita le fonti rilevanti:\n\n{topic}",
                                topic=argument), draft=raw)
    elif name == "attach":
        await attach(ui, argument)
    elif name in {"sound", "animations", "mouse"}:
        switch_setting(ui, name, argument)
    elif name == "update":
        await check_updates(ui, argument)
    elif name == "later" and not window_available():
        workspace.say(desktop_only_text(label=argument) if argument in WINDOW_ONLY else
                      tr("{command} c’è solo in Kira Desktop.", command=argument), "warning")
    elif name == "later":
        workspace.say(tr("{command} non c’è in Kira Terminal: c’è nella finestra di Kira Desktop.",
                         command=argument), "warning")
    elif name == "unknown":
        workspace.say(tr("Comando sconosciuto: {command}. Scrivi /aiuto per l’elenco.", command=argument), "warning")
    else:
        ui.open_panel(name, argument)


async def check_updates(ui: TerminalUI, argument: str) -> None:
    """/aggiorna: whether a new version is out (now, not once a day); «acceso»/«spento» for the automatic check."""
    from kira.terminal import update

    workspace = ui.workspace
    if not argument.strip():
        workspace.say(tr("Controllo gli aggiornamenti…"))
    text, level = await asyncio.to_thread(update.command_text, workspace.connection.paths, argument)
    workspace.say(text, level)


def switch_setting(ui: TerminalUI, name: str, argument: str) -> None:
    """/suono, /animazioni and /mouse: on, off, or the opposite of now; saved for the next starts."""
    from kira.terminal.settings import ALERT_SECONDS, ENV_ANIMATIONS, switch

    workspace = ui.workspace
    settings = ui.settings
    key = {"sound": "alert", "animations": "animations", "mouse": "mouse"}[name]
    value = switch(argument, settings.values[key])
    if value is None:
        command = _names(next(entry for entry in COMMANDS if entry[0] == name))[0]
        workspace.say(tr("Scrivi {command} sì oppure {command} no.", command=command), "warning")
        return
    saved = settings.set(key, value)
    if key == "alert":
        text = (tr("Suono a fine lavoro acceso: quando un lavoro di Kira dura più di {seconds} secondi, alla fine "
                   "il terminale suona.", seconds=round(ALERT_SECONDS)) if value
                else tr("Suono a fine lavoro spento."))
    elif key == "mouse":
        text = (tr("Mouse acceso: clic, trascinamento e doppio clic nel campo di testo. La rotellina o un clic "
                   "sulla conversazione lo lasciano al terminale fino al prossimo tasto.") if value
                else tr("Mouse spento: resta al terminale. Nel campo selezioni con Maiusc e le frecce."))
        if value and not ui.mouse_possible:
            text = tr("Mouse acceso, ma questo terminale non lo passa a Kira: resta al terminale.")
        ui.mouse_released = False
        ui.changed()
    else:
        text = tr("Animazioni accese.") if value else tr("Animazioni spente: le righe restano ferme.")
        if value and settings.env_stills():
            text = tr("Animazioni accese, ma la variabile {name} le tiene spente in questa sessione.",
                      name=ENV_ANIMATIONS)
        elif value and settings.window_stills():
            text = tr("Animazioni accese, ma nella finestra è attivo «Riduci le animazioni»: restano spente.")
    if not saved:
        text += " " + tr("Non riesco a salvare la scelta: vale fino alla chiusura di Kira Terminal.")
    workspace.say(text)


async def attach(ui: TerminalUI, argument: str) -> None:
    """An image from its path, imported by the service like the window's attachments."""
    from kira.ui.service_errors import attachment_error_text

    workspace = ui.workspace
    if argument.strip() == "--clear":
        ui.attachments.clear()
        workspace.say(tr("Allegati rimossi dal prossimo messaggio."))
        return
    if workspace.backend == "openai_api" and workspace.api_media == "audio":
        workspace.say(tr("Per la voce usa solo testo, fino a 4.096 caratteri."), "warning")
        return
    path = argument.strip().strip("\"'")
    if not path:
        workspace.say(tr("Scrivi il percorso dell’immagine, per esempio: {example}", example="/allega ~/foto.png"),
                      "warning")
        return
    if len(ui.attachments) >= 4:
        workspace.say(tr("Al massimo 4 immagini per messaggio."), "warning")
        return
    resolved = Path(path).expanduser()
    if not resolved.is_absolute() and workspace.project.get("root"):
        resolved = Path(str(workspace.project["root"])) / resolved
    budget = max(512 * 1024, min(8 * 1024 * 1024, (14 * 1024 * 1024) // (len(ui.attachments) + 1)))
    try:
        result = await workspace.request("attachment.import", {"path": str(resolved), "max_bytes": budget},
                                         timeout=120)
    except KiraError as exc:
        workspace.say(attachment_error_text({"code": exc.code, "message": str(exc)}), "error")
        return
    except (OSError, ConnectionError, TimeoutError) as exc:
        workspace.say(error_text(exc, tr("Immagine non allegata")), "error")
        return
    attachment = result.get("attachment") or {}
    if attachment.get("id"):
        ui.attachments.append(attachment)
        workspace.say(tr("Immagine allegata: {name}. Parte con il prossimo messaggio.", name=resolved.name))


# -- panels ---------------------------------------------------------------------------------
async def panel(ui: TerminalUI, name: str, argument: str) -> None:
    if name == "decision":
        await decision_details(ui)
        return
    if name == "tools":
        await tool_details(ui)
        return
    handler = {"chat": chats, "projects": projects, "model": model, "quota": quota,
               "permissions": permissions, "provider": providers, "help": help_panel}.get(name)
    if handler is not None:
        await handler(ui)


async def decision_details(ui: TerminalUI) -> None:
    """All the details of the decision on screen, as the window's dialog shows them."""
    from kira.terminal.app import approval_description

    turn = ui.workspace.active_turn
    if turn is None or not turn.approval:
        return
    await panels.show(tr("Decisione richiesta"), approval_description(turn.approval)[0],
                      hint=tr("↑↓ scorri · Esc torna alla decisione"))


async def tool_details(ui: TerminalUI) -> None:
    """Ctrl+O outside a decision: the reasoning and the tools of the last turn, in full."""
    turn = ui.workspace.last_turn()
    if turn is None:
        ui.workspace.say(tr("Nessun turno in questa chat: Ctrl+O mostra gli strumenti dell’ultimo turno."))
        return
    await panels.show(tr("Strumenti dell’ultimo turno"), rd_ansi(ui, turn.details()),
                      hint=tr("↑↓ scorri · Esc torna alla conversazione"))


def _when(value: Any) -> str:
    text = str(value or "")
    return text[:16].replace("T", " ") if text else ""


async def chats(ui: TerminalUI) -> None:
    workspace = ui.workspace
    if not workspace.project:
        workspace.say(tr("Apri un progetto prima delle sue chat: /progetti."), "warning")
        return
    selected = str(workspace.session.get("id") or "")
    while True:
        sessions = await workspace.load_sessions()
        items = [panels.Item("__new__", tr("Nuova chat"), style="class:section")]
        for row in sessions:
            current = " ●" if row.get("id") == workspace.session.get("id") else ""
            items.append(panels.Item(str(row["id"]), str(row.get("title") or tr("Nuova chat")) + current,
                                     detail=f"{_when(row.get('updated_at'))} · {backend_label(str(row.get('backend')))}"
                                            f" · {row.get('model')}", data=row,
                                     words=str(row.get("model") or "")))
        choice = await panels.choose(tr("Chat di «{project}»", project=workspace.project.get("name")), items,
                                     hint=tr("↑↓ scegli · Invio apri · Ctrl+R rinomina · Esc torna"),
                                     keys={"c-r": "rename"}, selected=selected)
        if choice is None:
            return
        action, item = choice
        selected = item.key
        if item.key == "__new__":
            workspace.new_chat()
            workspace.say(tr("Nuova chat: il prossimo messaggio la crea."))
            return
        if action == "rename":
            title = await panels.ask(tr("Rinomina la chat"), tr("Nuovo nome"), default=item.label.rstrip(" ●"))
            if title and title.strip():
                await workspace.request("session.rename", {"project_id": workspace.project["id"],
                                                           "session_id": item.key, "title": title.strip()})
                if workspace.session.get("id") == item.key:
                    workspace.session["title"] = title.strip()
            continue
        if workspace.busy:
            workspace.say(tr("Kira sta lavorando in questa chat: aspetta che finisca o premi Esc."), "warning")
            return
        ui.commit(rd.Renderer.dim("─" * 3 + " " + str(item.data.get("title") or "")))
        await workspace.open_chat(item.data)
        ui.commit(header_for(ui))
        return


def header_for(ui: TerminalUI) -> RenderableType:
    from kira.terminal.app import header

    return header(ui.workspace)


async def projects(ui: TerminalUI) -> None:
    workspace = ui.workspace
    rows = await workspace.load_projects()
    items = [panels.Item(str(row["id"]), str(row.get("name") or ""), detail=str(row.get("root") or ""),
                         description=permission_label(str(row.get("permission") or "")), data=row)
             for row in rows]
    choice = await panels.choose(tr("Progetti"), items, selected=str(workspace.project.get("id") or ""),
                                 info=rd_ansi(ui, rd.Renderer.dim(
                                     tr("Kira Terminal lavora nella cartella del progetto scelto. Per un progetto "
                                        "nuovo apri Kira Terminal nella sua cartella."))))
    if choice is None or choice[1].key == workspace.project.get("id"):
        return
    if workspace.busy:
        workspace.say(tr("Kira sta lavorando in questa chat: aspetta che finisca o premi Esc."), "warning")
        return
    await workspace.open_project(choice[1].data)
    workspace.default_model()
    chosen = workspace.last_session()
    if chosen:
        await workspace.open_chat(chosen)
    ui.commit(header_for(ui))


def rd_ansi(ui: TerminalUI, renderable: RenderableType) -> str:
    from kira.terminal.app import tidy

    ui.renderer.width = ui.width() - 2
    return tidy(ui.renderer.ansi(renderable))


def model_detail(workspace: Any, backend: str, row: Json) -> tuple[str, str]:
    """The labels the window shows next to a model: data retention, usage dots, reasoning."""
    words: list[str] = []
    retention = model_catalog.retention(row)
    if retention:
        language = current_language()
        labels = retention.get("labels") if isinstance(retention.get("labels"), dict) else {}
        own = labels.get(language) if isinstance(labels, dict) else None
        label = str(own or retention.get("label") or "").strip()
        if label:
            words.append((look.sign("done") + " " if retention.get("mode") == "zero" else "! " if retention.get("mode") == "retained"
                          else "? ") + label)
    usage = row.get("usage_estimate") if isinstance(row.get("usage_estimate"), dict) else None
    eco = backend == "kira_cloud" and (row.get("id") == ECO_MODEL or bool(usage and usage.get("eco_daily_new_chat")))
    lines: list[str] = []
    if eco:
        lines.append(tr("Kira Eco ha un uso libero ogni giorno, che riparte a mezzanotte, ora italiana."))
    elif backend == "kira_cloud" and usage and workspace.quota() and model_catalog.kind(row) == "text":
        dots = usage.get("dots")
        if isinstance(dots, (int, float)) and dots >= 1:
            count = min(4, round(dots))
            words.append("●" * count + "○" * (4 - count))
    efforts = [str(value.get("reasoningEffort", value.get("reasoning_effort", "")))
               if isinstance(value, dict) else str(value) for value in row.get("supported_reasoning_efforts", [])]
    efforts = [effort for effort in efforts if effort]
    if efforts:
        lines.append(tr("Ragionamento") + ": " + ", ".join(effort_label(effort) for effort in efforts))
    if backend == "openai_api" and model_catalog.kind(row) == "audio":
        lines.append(tr("Voce generata con IA. Imposta voce e velocità con /provider e Ctrl+A."))
    elif backend == "openai_api" and model_catalog.kind(row) == "image":
        lines.append(tr("Descrivi l’immagine o usa /allega per modificarne una."))
    elif backend == "openai_api":
        pricing = row.get("pricing")
        if isinstance(pricing, dict):
            rates = [pricing.get(k) for k in ("input_per_1m_usd", "cached_input_per_1m_usd", "output_per_1m_usd")]
            if all(isinstance(rate, (float, int)) and not isinstance(rate, bool) and rate >= 0 for rate in rates):
                lines.append(tr("USD per milione di token · ingresso {price_in} · cache {cache} · uscita {price_out}",
                                price_in=rates[0], cache=rates[1], price_out=rates[2]))
    return "  ".join(words), "\n".join(lines)


def _catalog_time(stamp: int) -> str:
    from datetime import datetime

    try:
        local = datetime.fromtimestamp(stamp)
    except (ValueError, OverflowError, OSError):
        return ""
    moment = local.strftime("%d/%m/%Y %H:%M" if current_language() == "it" else "%Y-%m-%d %H:%M")
    return tr("Kira Cloud · Ultimo aggiornamento del catalogo {time}", time=moment)


async def model(ui: TerminalUI) -> None:
    workspace = ui.workspace
    if not workspace.enabled:
        workspace.say(tr("Nessun provider acceso: scegline uno con /provider."), "warning")
        return
    items: list[panels.Item] = []
    failures: list[str] = []
    for backend in workspace.enabled:
        try:
            if backend == "kira_cloud":
                rows = await workspace.discover(backend, force=True)
            else:
                rows = await workspace.discover(backend)
                if backend == "openai_api" and not rows:
                    failures.append(tr("Nessun modello OpenAI API. Controlla la chiave con /provider e Ctrl+A."))
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            failures.append(f"{backend_label(backend)}: {error_text(exc, tr('Modelli non disponibili'))}")
            continue
        section = backend_label(backend)
        for row in model_catalog.organize(rows) if backend == "kira_cloud" else rows:
            if not isinstance(row, dict) or not row.get("id") or str(row.get("id")).startswith("__"):
                continue
            kind = model_catalog.kind(row)
            detail, description = model_detail(workspace, backend, row)
            name = "Kira Eco" if backend == "kira_cloud" and row.get("id") == ECO_MODEL else str(row.get("name") or row["id"])
            if kind != "text":
                detail = (tr("immagini") if kind == "image" else tr("voce")) + ("  " + detail if detail else "")
            # Not a dot: dots measure a model's use of the quota (and Kira Eco has none).
            current = "  " + tr("(in uso)") if backend == workspace.backend and row.get("id") == workspace.model else ""
            items.append(panels.Item(f"{backend}\0{row['id']}", name + current, detail=detail,
                                     description=description, section=section, data=(backend, row),
                                     words=f"{row['id']} {section}"))
    notes = []
    if "kira_cloud" in workspace.enabled:
        cloud_rows = workspace.models.get("kira_cloud", [])
        if workspace.cloud_catalog_updated_at:
            notes.append(_catalog_time(workspace.cloud_catalog_updated_at))
        if workspace.cloud_catalog_stale:
            notes.append(tr("Impossibile aggiornare il catalogo. Sono visibili gli ultimi modelli disponibili.")
                         if cloud_rows else tr("Impossibile caricare il catalogo di Kira Cloud."))
            notes.append(tr("Premi Esc e riprova con /modello."))
            notes.append(tr("Stato di Kira Cloud · {url}", url=status_url(current_language())))
        elif not cloud_rows and not workspace.kira_cloud.get("connected"):
            notes.append(tr("Per usare Kira Cloud, apri /provider e controlla che sia attivo e collegato."))
        elif workspace.backend == "kira_cloud" and selection_missing(workspace.model, cloud_rows, stale=False):
            notes.append(tr("Il modello scelto non è nel catalogo di Kira Cloud. Scegline un altro per continuare."))
    info = "\n".join([*notes, *failures])
    choice = await panels.choose(tr("Modello"), items, info=info,
                                 selected=f"{workspace.backend}\0{workspace.model}")
    if choice is None:
        return
    backend, row = choice[1].data
    effort = ""
    efforts = [str(value.get("reasoningEffort", value.get("reasoning_effort", "")))
               if isinstance(value, dict) else str(value) for value in row.get("supported_reasoning_efforts", [])]
    efforts = [value for value in efforts if value]
    if len(efforts) > 1:
        picked = await panels.choose(tr("Ragionamento"), [panels.Item(value, effort_label(value)) for value in efforts],
                                     search=False, selected=workspace.effort or str(row.get("default_reasoning_effort") or ""))
        if picked is None:
            return
        effort = picked[1].key
    message = await workspace.choose_model(backend, str(row["id"]), effort)
    if message:
        workspace.say(message)
    refusal = workspace.cloud_refusal
    if refusal is not None and refusal.code == "MODEL_UNAVAILABLE" and not workspace.busy:
        workspace.cloud_refusal = None
        if not ui.buffer.text:
            ui.buffer.insert_text(refusal.draft)
    ui.commit(header_for(ui))


async def quota(ui: TerminalUI) -> None:
    workspace = ui.workspace
    if "kira_cloud" not in workspace.enabled:
        workspace.say(tr("La quota è di Kira Cloud, che è spento: accendilo con /provider."), "warning")
        return
    while True:
        status = await workspace.refresh_kira_cloud()
        page = quota_page(workspace, status)
        actions = {"c": "console"}
        quota_info = workspace.quota()
        eco = quota_info.get("eco")
        if isinstance(eco, dict) and eco.get("exhausted") is True:
            actions["o"] = "overflow"
        hint = tr("C apre la Console · Esc torna alla conversazione")
        if "o" in actions:
            hint = tr("O continua Kira Eco con la quota del mese · ") + hint
        action = await panels.show(tr("Quota"), rd_ansi(ui, page), hint=hint, actions=actions)
        if action == "console":
            await open_console(workspace)
        elif action == "overflow":
            await workspace.request("backend.account", {"backend": "kira_cloud", "action": "eco_overflow"})
            continue
        return


def _cloud_plan(status: Json) -> str:
    if status.get("payment_required") is True:
        return tr("Piano sospeso") + "\n" + tr("Kira Cloud è sospeso. Controlla lo stato del rinnovo nella Console.")
    return str(status.get("plan_label") or "").strip() if status.get("plan_active") is True else tr("Nessun piano attivo")


def quota_page(workspace: Any, status: Json) -> RenderableType:
    if status.get("connected") is not True:
        return Text(tr("Kira Cloud: non collegato") + "\n" + tr("Accedi con /provider."))
    quota_info = workspace.quota()
    plan = _cloud_plan(status)
    if not quota_info or status.get("payment_required") is True:
        return Text(tr("Account Kira Cloud") + f"\n{plan}")
    month = quota_info.get("month") if isinstance(quota_info.get("month"), dict) else {}
    eco = quota_info.get("eco") if isinstance(quota_info.get("eco"), dict) else {}
    protection = quota_info.get("protection") if isinstance(quota_info.get("protection"), dict) else {}
    month_used = round(float(month.get("used_pct") or 0))
    eco_used = round(float(eco.get("used_pct") or 0))
    renews = _day(str(month.get("renews_at") or ""))
    rows: list[RenderableType] = [Text(qt_args(tr("Quota di %1"), plan), style=f"bold {rd.ACCENT}"), Text("")]
    rows.append(Text(tr("Quota del mese"), style="bold"))
    rows.append(_bar(month_used))
    if month.get("exhausted") is True or month_used >= 100:
        rows.append(Text(qt_args(tr("Finita: gli altri modelli di Kira Cloud riprendono il %1"), renews) if renews
                         else tr("Finita: gli altri modelli di Kira Cloud riprendono con la quota nuova")))
    else:
        rows.append(Text(qt_args(tr("Hai usato il %1% · si rinnova il %2"), month_used, renews) if renews
                         else qt_args(tr("Hai usato il %1%"), month_used)))
    rows.append(Text(tr("Vale per tutti i modelli di Kira Cloud. Ogni modello consuma in modo diverso: lo vedi nella scelta del modello."),
                     style=rd.MUTED))
    rows.append(Text(""))
    rows.append(Text(tr("Kira Eco oggi"), style="bold"))
    rows.append(_bar(eco_used))
    if eco.get("exhausted") is True:
        rows.append(Text(tr("Finito per oggi · riparte domani")))
    else:
        rows.append(Text(qt_args(tr("Hai usato il %1% · riparte domani"), eco_used)))
    rows.append(Text(tr("Uso libero ogni giorno, fino a un limite. Finito quello di oggi, Kira ti chiede se continuare con la quota del mese."),
                     style=rd.MUTED))
    rows.append(Text(""))
    rows.append(Text(tr("Testi lunghi, file, immagini e agente consumano di più."), style=rd.MUTED))
    if protection:
        pct = round(float(protection.get("daily_max_pct") or 0))
        if protection.get("enabled") is not True:
            rows.append(Text(tr("Protezione della quota disattivata: si riattiva dalla Console.")))
        elif protection.get("triggered") is True:
            rows.append(Text(qt_args(tr("Protezione della quota: oggi hai usato il %1% della quota del mese, il massimo per un giorno. Gli altri modelli di Kira Cloud riprendono domani. Si disattiva dalla Console."), pct)))
        else:
            rows.append(Text(qt_args(tr("Protezione della quota: al massimo il %1% della quota del mese in un giorno. Si disattiva dalla Console."), pct)))
    return Group(*rows)


def _bar(percent: int, width: int = 30) -> Text:
    filled = max(0, min(width, round(width * percent / 100)))
    color = rd.ERROR if percent >= 100 else rd.WARNING if percent >= 80 else rd.ACCENT
    return Text.assemble(("█" * filled, color), ("░" * (width - filled), rd.MUTED), f"  {percent}%")


def _day(moment: str) -> str:
    """A day as the window writes it: "20 gennaio", in this computer's time zone."""
    from datetime import datetime, timezone

    try:
        parsed = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    local = parsed.astimezone()
    if current_language() == "it":
        months = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
                  "settembre", "ottobre", "novembre", "dicembre")
        return f"{local.day} {months[local.month - 1]}"
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
              "October", "November", "December")
    return f"{local.day} {months[local.month - 1]}"


async def open_console(workspace: Any) -> None:
    try:
        result = await workspace.request("backend.account", {"backend": "kira_cloud", "action": "console_link"})
    except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
        workspace.say(error_text(exc, tr("Operazione non riuscita.")), "error")
        return
    url = str(result.get("url") or "")
    if url:
        opened = await asyncio.to_thread(_open_browser, url)
        workspace.say(tr("Console aperta nel browser.") if opened
                      else tr("Apri questo indirizzo in un browser (vale una volta, per poco): {url}", url=url))


def _open_browser(url: str) -> bool:
    """Only where a browser can open on this computer (not over SSH without a desktop)."""
    import os
    import sys

    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    try:
        return bool(webbrowser.open(url))
    except webbrowser.Error:
        return False


async def permissions(ui: TerminalUI) -> None:
    workspace = ui.workspace
    if not workspace.project:
        return
    current = str(workspace.project.get("permission") or "read_only")
    items = [panels.Item(value, permission_label(value) + (" ●" if value == current else ""),
                         description=permission_description(value),
                         style="class:warning" if value in HOST_PERMISSIONS else "") for value in PERMISSIONS]
    choice = await panels.choose(tr("Permessi del progetto"), items, search=False, selected=current,
                                 info=rd_ansi(ui, rd.Renderer.dim(str(workspace.project.get("root") or ""))))
    if choice is None or choice[1].key == current:
        return
    chosen = choice[1].key
    if chosen in HOST_PERMISSIONS:
        confirmed = await panels.confirm(permission_label(chosen),
                                         rd_ansi(ui, Text(permission_description(chosen), style=rd.WARNING)),
                                         yes=tr("Salva"), no=tr("Annulla"), warning=True)
        if not confirmed:
            return
    if workspace.busy:
        workspace.say(tr("Kira sta lavorando in questa chat: aspetta che finisca o premi Esc."), "warning")
        return
    await workspace.set_permission(chosen)
    workspace.say(tr("Permessi del progetto: {permission}", permission=permission_label(chosen)))


async def providers(ui: TerminalUI) -> None:
    workspace = ui.workspace
    selected = ""
    while True:
        on = set(workspace.enabled)
        items = []
        order = ("kira_cloud", "kira_local", "ollama", "openai_compatible", "claude_api",
                 "deepseek_account", "openai_chatgpt", "openai_api", "codex", "claude_code", "google_cloud", "deepseek_web",
                 "openrouter")
        assert set(order) == set(PROVIDERS)
        for name in order:
            state = tr("acceso") if name in on else tr("spento")
            items.append(panels.Item(name, backend_label(name), detail=state, description=provider_need(name),
                                     style="class:on" if name in on else ""))
        info = ""
        if workspace.first_start:
            info = rd_ansi(ui, Text(tr("Scegli con quali provider lavorare. Kira non contatta un provider finché "
                                       "non lo accendi."), style=rd.ACCENT))
        choice = await panels.choose(tr("Provider e account"), items, info=info,
                                     hint=tr("↑↓ scegli · Invio accendi o spegni · Ctrl+A account · Esc torna"),
                                     keys={"c-a": "account"}, selected=selected)
        if choice is None:
            return
        action, item = choice
        selected = item.key
        if action == "account":
            await account(ui, item.key)
            continue
        wanted = item.key not in on
        if not wanted and workspace.busy and workspace.backend == item.key:
            workspace.say(tr("Non puoi disattivare il provider mentre un'esecuzione è in corso."), "warning")
            continue
        try:
            await workspace.request("settings.update", {PROVIDER_SWITCHES[item.key]: wanted})
        except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
            workspace.say(error_text(exc, tr("Operazione non riuscita.")), "error")
            continue
        if not wanted and item.key == "kira_cloud":
            workspace.clear_cloud()
        if wanted and item.key in ACCOUNT_PROVIDERS:
            await account(ui, item.key)
        if not workspace.backend or workspace.backend not in workspace.enabled:
            workspace.backend, workspace.model = "", ""
            workspace.default_model()


ACCOUNT_PROVIDERS = frozenset({"kira_cloud", "openai_api", "openai_compatible", "claude_api", "openrouter"})


async def account(ui: TerminalUI, backend: str) -> None:
    """Sign in or save a key where the terminal can do it; else say where it is done."""
    workspace = ui.workspace
    if backend not in workspace.enabled:
        workspace.say(tr("Accendi prima il provider, poi apri il suo account."), "warning")
        return
    if backend == "kira_cloud":
        await kira_cloud_account(ui)
    elif backend == "codex":
        await codex_account(ui)
    elif backend == "openai_compatible":
        status = await workspace.request("backend.account", {"backend": backend, "action": "status"})
        url = await panels.ask(backend_label(backend), tr("Indirizzo del server"),
                               default=str(status.get("base_url") or status.get("url") or "http://127.0.0.1:8080/v1"))
        if url is None:
            return
        key = await panels.ask(backend_label(backend), tr("Chiave (lascia vuoto per non cambiarla)"), secret=True)
        if key is None:
            return
        await workspace.request("backend.account", {"backend": backend, "action": "configure", "url": url,
                                                    "api_key": key})
        workspace.say(tr("Endpoint salvato."))
    elif backend == "openai_api":
        await openai_api_account(ui)
    elif backend in {"claude_api", "openrouter"}:
        key = await panels.ask(backend_label(backend), tr("Chiave (resta nascosta mentre la scrivi)"), secret=True)
        if not key or not key.strip():
            return
        try:
            await workspace.request("backend.account", {"backend": backend, "action": "configure",
                                                        "api_key": key.strip()})
        except KiraError as exc:
            workspace.say(error_text(exc, tr("Chiave non salvata")), "error")
            return
        workspace.say(tr("Chiave salvata per {provider}.", provider=backend_label(backend)))
    elif backend == "claude_code":
        # The one provider here with a program of its own to sign in with.
        workspace.say(tr("L’accesso a Claude Code si fa con il suo programma: scrivi «claude» nel terminale e "
                         "accedi. Poi torna qui.") if not window_available() else
                      tr("L’accesso a Claude Code si fa con il suo programma (scrivi «claude» nel terminale) "
                         "oppure dalla finestra di Kira (kira-desktop)."), "warning")
    elif not window_available():
        workspace.say(tr("L’accesso a {provider} si fa in Kira Desktop: questa è Kira Terminal da sola, senza "
                         "finestra.", provider=backend_label(backend)), "warning")
    else:
        workspace.say(tr("L’accesso a {provider} si fa dalla finestra di Kira (kira-desktop).",
                         provider=backend_label(backend)), "warning")


async def openai_api_account(ui: TerminalUI) -> None:
    """Keep credentials out of the composer, shell arguments and command history."""
    workspace = ui.workspace

    async def request(action: str, **fields: str) -> Json:
        reply = await workspace.request("backend.account", {"backend": "openai_api", "action": action, **fields})
        account = reply.get("account", reply) if isinstance(reply, dict) else None
        if not isinstance(account, dict):
            raise KiraError("OPENAI_API_ERROR", "Missing account status")
        # Keep only public status, even if a future version adds account fields.
        public = {key: account[key] for key in ("configured", "source", "checked", "model_count") if key in account}
        workspace.accounts["openai_api"] = public
        return public

    try:
        status = await request("status")
        source = status.get("source")
        state = (tr("Chiave salvata in Kira") if source == "saved" else
                 tr("Chiave da OPENAI_API_KEY") if source == "environment" else tr("Nessuna chiave configurata"))
        entries = [panels.Item("configure", tr("Sostituisci chiave") if source == "saved" else
                              tr("Inserisci chiave API OpenAI"), description=state)]
        if status.get("configured"):
            entries.append(panels.Item("check", tr("Verifica connessione"),
                                       description=tr("Legge il catalogo senza inviare messaggi.")))
        if source == "saved":
            entries.append(panels.Item("logout", tr("Rimuovi chiave salvata")))
        if workspace.api_media == "audio":
            entries.append(panels.Item("voice", tr("Voce")))
        if not workspace.api_media:
            entries.append(panels.Item("currency", tr("Euro per 1 USD"),
                                       description=tr("Cambio manuale per le stime. I budget restano in USD.")))
        if workspace.backend == "openai_api" and workspace.model and not workspace.api_media:
            entries.append(panels.Item("search", tr("Ricerca web di questa chat"),
                                       description=tr("La ricerca di OpenAI può avere un costo aggiuntivo.")))
        choice = await panels.choose("OpenAI API", entries, search=False,
                                     info=tr("OpenAI fattura l’uso delle API separatamente da ChatGPT."))
        if choice is None:
            return
        action = choice[1].key
        if action == "voice":
            await openai_api_voice(ui)
            return
        if action == "currency":
            await openai_api_currency(ui)
            return
        if action == "search":
            await openai_api_search(ui)
            return
        if action == "check":
            checked = await request("check")
            count = checked.get("model_count")
            if checked.get("checked") is True and type(count) is int and count >= 0:
                workspace.say(tr("Connessione a OpenAI riuscita. Modelli nel catalogo: {count}.",
                                 count=count))
            else:
                workspace.say(tr("Connessione a OpenAI non verificata."), "warning")
            return
        if action == "configure":
            key = await panels.ask("OpenAI API", tr("Chiave API OpenAI"), secret=True)
            if not key or not key.strip():
                return
            saved = await request("configure", api_key=key.strip())
            if not saved.get("configured"):
                workspace.say(tr("Chiave non salvata"), "error")
                return
            workspace.say(tr("Chiave salvata. Scegli un modello OpenAI API con /modello."))
        elif action == "logout":
            remaining = await request("logout")
            workspace.say(tr("Chiave rimossa. Kira usa OPENAI_API_KEY.") if remaining.get("source") == "environment"
                          else tr("Chiave rimossa."))
        workspace.models.pop("openai_api", None)
    except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
        # Never echo credential errors: an upstream service might quote the key.
        if isinstance(exc, KiraError) and exc.code in {"INVALID_ARGUMENT", "AUTH_REQUIRED"}:
            workspace.say(tr("Controlla la chiave API OpenAI e i permessi del progetto OpenAI."), "error")
        else:
            workspace.say(tr("Operazione OpenAI API non riuscita. Controlla la connessione e riprova."), "error")


async def openai_api_voice(ui: TerminalUI) -> None:
    """Collect only declared Speech controls. Cancel leaves all choices intact."""
    workspace = ui.workspace
    model = workspace.model
    if workspace.busy:
        workspace.say(tr("Kira sta lavorando. Riprova quando ha finito."), "warning")
        return
    row = workspace.model_row() or catalog_entry(model)
    spec = row.get("audio")
    if not isinstance(spec, dict):
        return
    session = workspace.session
    saved = session.get("settings", {}).get("voice") if session else workspace.pending_voice
    current = options_for(model, saved)
    options: Json = {"model": model}
    if spec.get("show_voice"):
        voices = [panels.Item("", tr("Voce predefinita"))]
        voices.extend(panels.Item(voice["id"], voice["name"]) for voice in spec["voices"])
        choice = await panels.choose(tr("Voce"), voices, selected=current.get("voice", ""))
        if choice is None:
            return
        if choice[1].key:
            options["voice"] = choice[1].key
    speed = spec.get("speed")
    if speed:
        value = await panels.ask(tr("Velocità del parlato"),
                                 tr("Velocità da {low} a {high}", low=speed["min"], high=speed["max"]),
                                 default=str(current.get("speed", 1)))
        if value is None:
            return
        try:
            number = float(value.strip().replace(",", "."))
        except ValueError:
            number = 0.0
        if not speed["min"] <= number <= speed["max"]:
            workspace.say(tr("Velocità del parlato non valida."), "warning")
            return
        options["speed"] = number
    if spec.get("instructions"):
        note = await panels.ask(tr("Voce"), tr("Istruzioni di stile facoltative"),
                                default=current.get("instructions", ""))
        if note is None:
            return
        if len(note.strip()) > spec["instructions"]:
            workspace.say(tr("Limite di {count} caratteri.", count=spec["instructions"]), "warning")
            return
        if note.strip():
            options["instructions"] = note.strip()
    if session:
        result = await workspace.request("session.configure", {"project_id": workspace.project["id"],
                                                               "session_id": session["id"], "model": model,
                                                               "voice": options})
        workspace.session = result["session"]
    else:
        workspace.pending_voice = options
    workspace.say(tr("Voce configurata per questa chat."))


async def openai_api_currency(ui: TerminalUI) -> None:
    workspace = ui.workspace
    key = "openai_api_eur_per_usd"
    current = workspace.preferences.get(key) or ""
    entry = await panels.ask("OpenAI API", tr("Euro per 1 USD (vuoto per usare solo USD)"), default=str(current))
    if entry is None:
        return
    value = entry.strip().replace(",", ".")
    if value and not re.fullmatch(r"[0-9]{1,2}(?:[.][0-9]{0,4})?", value):
        workspace.say(tr("Inserisci un cambio valido con al massimo quattro decimali."), "warning")
        return
    try:
        config = workspace.connection.paths.config
        preferences = read_preferences(config)
        preferences[key] = float(value or "0")
        write_preferences(config, preferences)
    except (OSError, ValueError):
        workspace.say(tr("Impostazione non salvata."), "error")
        return
    workspace.preferences[key] = preferences[key]
    workspace.say(tr("Cambio per le stime aggiornato."))


async def openai_api_search(ui: TerminalUI) -> None:
    """Apply hosted search only to the selected chat, including before its first turn."""
    workspace = ui.workspace
    if workspace.busy:
        workspace.say(tr("Kira sta lavorando. Riprova quando ha finito."), "warning")
        return
    session = workspace.session
    current = (session.get("settings", {}).get("web_search", "disabled") if session else workspace.pending_web_search)
    options = [panels.Item("disabled", tr("Ricerca disattivata")), panels.Item("cached", tr("Contenuti indicizzati")),
               panels.Item("live", tr("Accesso live"))]
    choice = await panels.choose(tr("Ricerca web di questa chat"), options, search=False, selected=current,
                                 info=tr("La ricerca di OpenAI può avere un costo aggiuntivo."))
    if choice is None:
        return
    mode = choice[1].key
    if session:
        await workspace.request("session.web.update", {"project_id": workspace.project["id"],
                                                       "session_id": session["id"], "web_search": mode})
        session.setdefault("settings", {})["web_search"] = mode
    else:
        workspace.pending_web_search = mode
    workspace.say(tr("Ricerca web di questa chat") + " · " + choice[1].label)


async def kira_cloud_account(ui: TerminalUI) -> None:
    workspace = ui.workspace
    status = await workspace.refresh_kira_cloud()
    if status.get("connected") is True:
        plan = _cloud_plan(status)
        who = str(status.get("email") or "")
        choice = await panels.choose(tr("Kira Cloud"), [
            panels.Item("keep", tr("Resta collegato")), panels.Item("logout", tr("Esci dall’account"))],
            search=False, info=rd_ansi(ui, Text(f"{who}\n{plan}")))
        if choice and choice[1].key == "logout":
            if await panels.confirm(tr("Kira Cloud"), tr("Esci dall’account Kira Cloud su questo computer?"),
                                    yes=tr("Esci dall’account"), no=tr("Annulla")):
                await workspace.request("backend.account", {"backend": "kira_cloud", "action": "logout"})
                workspace.clear_cloud()
                workspace.say(tr("Kira Cloud: non collegato"))
        return
    choice = await panels.choose(tr("Accedi a Kira Cloud"), [
        panels.Item("browser", tr("Accedi dal browser"),
                    description=tr("Apri il link su questo computer o su un altro dispositivo, anche il telefono.")),
        panels.Item("token", tr("Usa un token della Console"),
                    description=tr("Il token resta nascosto mentre lo incolli."))], search=False)
    if choice is None:
        return
    if choice[1].key == "token":
        token = await panels.ask(tr("Kira Cloud"), tr("Token della Console"), secret=True)
        if token and token.strip():
            try:
                await workspace.request("backend.account", {"backend": "kira_cloud", "action": "connect_token",
                                                            "token": token.strip()})
            except KiraError as exc:
                workspace.say(error_text(exc, tr("Accesso non riuscito.")), "error")
                return
            await workspace.refresh_kira_cloud()
            workspace.say(tr("Kira Cloud collegato."))
        return
    started = await workspace.request("backend.account", {"backend": "kira_cloud", "action": "start_browser_login"})
    code, url = str(started.get("code") or ""), str(started.get("auth_url") or "")
    if not code or not url:
        workspace.say(tr("Accesso non riuscito."), "error")
        return
    opened = await asyncio.to_thread(_open_browser, url)
    waiting = asyncio.ensure_future(_poll_login(workspace, code))
    text = Group(Text(tr("Apri questo indirizzo e accedi con il tuo account Kira:"), style="bold"), Text(""),
                 Text(url, style=rd.ACCENT), Text(""),
                 Text(tr("Si è aperto nel browser di questo computer.") if opened else
                      tr("Puoi aprirlo su qualsiasi dispositivo: il collegamento vale solo per questo accesso, per pochi minuti."),
                      style=rd.MUTED),
                 Text(tr("Kira Terminal aspetta la conferma; quando arriva, questa pagina si chiude."), style=rd.MUTED))
    result = await _wait_on_page(ui, tr("Accedi a Kira Cloud"), text, waiting)
    if result is None:
        return
    workspace.say(tr("Kira Cloud collegato.") if result == "approved" else tr("Accesso dal browser scaduto. Riprova."),
                  "info" if result == "approved" else "error")
    await workspace.refresh_kira_cloud()


async def _wait_on_page(ui: TerminalUI, title: str, text: RenderableType, waiting: asyncio.Future) -> Any:
    """Show ``text`` until ``waiting`` ends (its result) or Esc (None: the wait is given up)."""
    viewer = asyncio.ensure_future(panels.show(title, rd_ansi(ui, text), hint=tr("Esc annulla l’attesa")))
    done, _ = await asyncio.wait({waiting, viewer}, return_when=asyncio.FIRST_COMPLETED)
    if waiting not in done:
        waiting.cancel()
        return None
    from prompt_toolkit.application import get_app_or_none

    app = get_app_or_none()
    if app is not None and app.is_running:
        app.exit(result=None)
    else:
        viewer.cancel()  # the page has not started yet: nothing to close
    with contextlib.suppress(BaseException):
        await viewer
    try:
        return waiting.result()
    except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
        return exc


async def codex_account(ui: TerminalUI) -> None:
    """Sign in to Codex with ChatGPT, as the window does; Codex keeps the credentials, Kira never sees them."""
    workspace = ui.workspace
    choice = await panels.choose(tr("Accedi a Codex"), [
        panels.Item("browser", tr("Accedi dal browser"),
                    description=tr("Il browser deve poter tornare a questo computer: va bene qui o in WSL, "
                                   "non da un altro dispositivo né via SSH.")),
        panels.Item("device_code", tr("Accedi con un codice"),
                    description=tr("Apri l’indirizzo su qualsiasi dispositivo, anche il telefono, e scrivi il "
                                   "codice: va bene anche via SSH."))], search=False)
    if choice is None:
        return
    device = choice[1].key == "device_code"
    try:
        started = await workspace.request("backend.login", {"backend": "codex",
                                                            **({"flow": "device_code"} if device else {})})
    except (KiraError, OSError, ConnectionError, TimeoutError) as exc:
        workspace.say(error_text(exc, tr("Accesso a Codex non avviato.")), "error")
        if device:
            workspace.say(tr("In alternativa, in un terminale: codex login --device-auth"))
        return
    url = str((started.get("verificationUrl") if device else started.get("authUrl")) or "")
    code = str(started.get("userCode") or "")
    login_id = str(started.get("loginId") or "")
    if not url or (device and not code):
        workspace.say(tr("Accesso a Codex non avviato."), "error")
        return
    # Short questions every 2 s, as for Kira Cloud: no request waits on the service for the sign-in.
    waiting = asyncio.ensure_future(_poll_codex_login(workspace, login_id))
    if device:
        text = Group(Text(tr("Apri questo indirizzo, accedi con il tuo account ChatGPT e scrivi il codice:"),
                          style="bold"), Text(""), Text(url, style=rd.ACCENT), Text(""),
                     Text(code, style=f"bold {rd.ACCENT}"), Text(""),
                     Text(tr("Il codice vale solo per questo accesso, per pochi minuti."), style=rd.MUTED),
                     Text(tr("Kira Terminal aspetta la conferma; quando arriva, questa pagina si chiude."),
                          style=rd.MUTED))
    else:
        opened = await asyncio.to_thread(_open_browser, url)
        text = Group(Text(tr("Apri questo indirizzo e accedi con il tuo account ChatGPT:"), style="bold"), Text(""),
                     Text(url, style=rd.ACCENT), Text(""),
                     Text(tr("Si è aperto nel browser di questo computer.") if opened else
                          tr("Aprilo nel browser di questo computer: alla fine il browser torna qui per completare "
                             "l’accesso. Da un altro dispositivo usa «Accedi con un codice»."), style=rd.MUTED),
                     Text(tr("Kira Terminal aspetta la conferma; quando arriva, questa pagina si chiude."),
                          style=rd.MUTED))
    result = await _wait_on_page(ui, tr("Accedi a Codex"), text, waiting)
    if result != "approved":
        # Esc, or no confirmation in time: Codex closes this sign-in, so it cannot end later on its own.
        with contextlib.suppress(KiraError, OSError, ConnectionError, TimeoutError):
            await workspace.request("backend.account", {"backend": "codex", "action": "cancel_login",
                                                        **({"login_id": login_id} if login_id else {})},
                                    timeout=10)
    if result is None:
        return
    if result == "approved":
        workspace.say(tr("Codex collegato."))
        with contextlib.suppress(KiraError, OSError, ConnectionError, TimeoutError):
            await workspace.discover("codex")
        return
    workspace.say(tr("Accesso a Codex non riuscito o scaduto. Riprova con /provider e Ctrl+A."), "error")


async def _poll_login(workspace: Any, code: str) -> str:
    for _ in range(450):
        await asyncio.sleep(2)
        try:
            result = await workspace.request("backend.account", {"backend": "kira_cloud",
                                                                 "action": "poll_browser_login", "code": code})
        except (KiraError, OSError, ConnectionError, TimeoutError):
            continue
        state = str(result.get("poll_status") or "")
        if state != "pending":
            return state
    return "expired"


async def _poll_codex_login(workspace: Any, login_id: str) -> str:
    params = {"backend": "codex", "action": "poll_login", **({"login_id": login_id} if login_id else {})}
    for _ in range(300):
        await asyncio.sleep(2)
        try:
            result = await workspace.request("backend.account", params, timeout=15)
        except (KiraError, OSError, ConnectionError, TimeoutError):
            continue
        state = str(result.get("poll_status") or "")
        if state != "pending":
            return state
    return "expired"


def _decision_letters() -> str:
    from kira.terminal.app import DECISION_LETTERS
    from kira.ui.text import current_language

    letters = DECISION_LETTERS.get(current_language(), DECISION_LETTERS["it"])
    return " · ".join(letters[key] for key in ("accept", "accept_always", "decline"))


async def help_panel(ui: TerminalUI) -> None:
    rows: list[RenderableType] = [Text(tr("Comandi"), style=f"bold {rd.ACCENT}")]
    for entry in COMMANDS:
        names = _names(entry)
        rows.append(Text.assemble((f"  {names[0]:<14}", "bold"), entry[3](),
                                  (("  " + " ".join(names[1:])) if len(names) > 1 else "", rd.MUTED)))
    rows.append(Text.assemble((f"  {'/plan …':<14}", "bold"), tr("Modalità Pianifica")))
    rows.append(Text.assemble((f"  {'/research …':<14}", "bold"), tr("Indagine e verifica fonti")))
    rows.append(Text(""))
    rows.append(Text(tr("Tasti"), style=f"bold {rd.ACCENT}"))
    for key, what in ((tr("Invio"), tr("invia il messaggio")),
                      (tr("Alt+Invio · Ctrl+J"), tr("va a capo")),
                      (tr("\\ e Invio"), tr("va a capo, in ogni terminale")),
                      ("Esc", tr("interrompe Kira e toglie la selezione; nei pannelli torna alla conversazione")),
                      ("↑ ↓", tr("messaggi già inviati")),
                      ("Tab", tr("completa comandi e @file")),
                      (tr("Maiusc+frecce"), tr("selezionano nel campo; con Ctrl per parole; Maiusc+Home/Fine fino "
                                               "al bordo")),
                      (tr("Mouse"), tr("clic sposta il cursore, trascinare seleziona, doppio clic: una parola")),
                      (tr("Con una selezione"), tr("scrivere o incollare la sostituisce, Canc la cancella")),
                      ("Ctrl+C", tr("con una selezione la copia, e la selezione resta; senza, svuota il campo "
                                    "(Ctrl+Z lo rimette); con il campo vuoto, mentre Kira lavora, la ferma; "
                                    "durante una decisione o una domanda la ferma come Esc e non tocca il "
                                    "campo; due volte esce")),
                      ("Ctrl+X", tr("taglia la selezione (Ctrl+Y la rimette)")),
                      ("Ctrl+Z", tr("annulla l’ultima modifica nel campo, anche più volte")),
                      ("Ctrl+D", tr("esce, con il campo vuoto")),
                      (_decision_letters(), tr("nelle decisioni: consenti una volta, sempre, rifiuta; poi Invio")),
                      ("Ctrl+O", tr("durante una decisione: i suoi dettagli; negli altri casi: gli strumenti "
                                    "dell’ultimo turno, con comandi interi, uscita e modifiche"))):
        rows.append(Text.assemble((f"  {key:<20}", "bold"), what))
    rows.append(Text(""))
    rows.append(Text(tr("Aspetto"), style=f"bold {rd.ACCENT}"))
    rows.append(Text(tr("  La scheda del terminale dice «Kira · lavora», «Kira · aspetta te» o «Kira · finito»; "
                        "in Windows Terminal gira anche il cerchio di avanzamento.")))
    rows.append(Text(tr("  /suono: un suono quando, dopo oltre 30 secondi di lavoro, Kira finisce o aspetta una tua "
                        "decisione; non se la fermi tu (acceso di serie).")))
    rows.append(Text(tr("  /animazioni: accende o spegne le animazioni; anche con {name}=0 all’avvio.",
                        name="KIRA_TERMINAL_ANIMATIONS")))
    rows.append(Text(tr("  All’avvio Kira pulisce lo schermo: quello che c’era sale nella cronologia del terminale.")))
    rows.append(Text(""))
    rows.append(Text(tr("Mouse"), style=f"bold {rd.ACCENT}"))
    rows.append(Text(tr("  La prima tacca della rotellina lascia il mouse al terminale e non scorre; le altre scorrono "
                        "la cronologia. Lo stesso fa un clic sulla conversazione; il primo tasto riporta il mouse al "
                        "campo.")))
    rows.append(Text(tr("  Anche il primo clic destro (che in Windows Terminal incolla) lascia il mouse al terminale: "
                        "ne serve un secondo, oppure Ctrl+V.")))
    rows.append(Text(tr("  Maiusc+trascina seleziona la conversazione, Maiusc+rotellina la scorre, sempre.")))
    rows.append(Text(tr("  /mouse no lascia il mouse sempre al terminale (acceso di serie). Utile anche via ssh su "
                        "una rete lenta, se un trascinamento arriva spezzato.")))
    rows.append(Text(tr("  Se Kira viene chiusa con la forza (kill -9) e il terminale resta con il mouse acceso, "
                        "il comando reset lo sistema.")))
    rows.append(Text(""))
    rows.append(Text(tr("Menzioni"), style=f"bold {rd.ACCENT}"))
    rows.append(Text(tr("  @file:percorso, @folder:percorso, @git, @git:log, @web: come nella finestra.")))
    rows.append(Text(""))
    rows.append(Text(tr("Mentre Kira lavora, quello che scrivi arriva come indicazione al turno in corso; "
                        "con i provider che non le accettano va in coda."), style=rd.MUTED))
    await panels.show(tr("Aiuto"), rd_ansi(ui, Group(*rows)))
