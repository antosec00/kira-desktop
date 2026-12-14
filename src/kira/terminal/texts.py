"""Labels Kira Terminal shares with the window: the same words, from the same catalogs.

Every text goes through the app's translation system (``kira.ui.presentation.tr``), which
loads no Qt. Where the window already says something, the terminal uses the window's own
source text, so both read the same in Italian and in English.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from kira.ui.text import tr

#: Providers whose chats use Kira's tools by default, as in the window (Workspace.setBackend).
TOOL_BACKENDS = frozenset({"codex", "openai_chatgpt", "deepseek_account", "deepseek_web", "claude_code",
                           "google_cloud", "openrouter", "kira_cloud", "claude_api"})
PERMISSIONS = ("read_only", "project_write", "trusted_host", "full_access")
#: Permissions that let Kira's commands run as the user: the window shows them as a warning.
HOST_PERMISSIONS = frozenset({"trusted_host", "full_access"})


def qt_args(text: str, *values: Any) -> str:
    """Fill a window text written for Qt (``%1``, ``%2``): the same words, in Python."""
    for index in range(len(values), 0, -1):
        text = text.replace(f"%{index}", str(values[index - 1]))
    return text


def backend_label(backend: str) -> str:
    """The provider's name as the window writes it (Workspace._backend_label_for)."""
    return {"codex": "Codex", "ollama": "Ollama",
            "openai_chatgpt": tr("OpenAI diretto · ChatGPT"),
            "deepseek_account": tr("DeepSeek Account"),
            "deepseek_web": tr("DeepSeek Web · sperimentale"),
            "claude_code": tr("Claude Code · uso personale"),
            "google_cloud": tr("Google Cloud · Vertex AI"),
            "openrouter": tr("OpenRouter"),
            "kira_cloud": tr("Kira Cloud"),
            "openai_compatible": tr("Endpoint compatibile OpenAI"),
            "claude_api": "Claude API",
            "kira_local": tr("Kira Local (anteprima)")}.get(backend, backend)


def provider_need(backend: str) -> str:
    """What a provider asks for before the first chat (the window's first-start choice)."""
    return {
        "ollama": tr("Il programma Ollama sul PC"),
        "kira_local": tr("Modelli di Ollama sul PC · anteprima"),
        "kira_cloud": tr("Accesso a Kira · piano Kira"),
        "codex": tr("Programma Codex · account OpenAI"),
        "openai_chatgpt": tr("Account ChatGPT"),
        "claude_code": tr("Programma Claude Code · uso personale"),
        "google_cloud": tr("Progetto Google Cloud · Vertex AI"),
        "claude_api": tr("Chiave API di Anthropic"),
        "openrouter": tr("Chiave API OpenRouter"),
        "deepseek_account": tr("Chiave API DeepSeek"),
        "deepseek_web": tr("Sessione del sito DeepSeek"),
        "openai_compatible": tr("Un server tuo, con il suo indirizzo"),
    }.get(backend, "")


def permission_label(permission: str) -> str:
    """The permission's short name, as in the window's project settings."""
    return {"read_only": tr("Sola lettura"), "project_write": tr("Scrittura nel progetto"),
            "trusted_host": tr("Host fidato · comandi come il tuo utente"),
            "full_access": tr("Accesso completo")}.get(permission, permission)


def permission_status(permission: str) -> str:
    """The permission as the window's status line says it."""
    return {"full_access": tr("Accesso completo · file oltre il progetto e comandi come il tuo utente"),
            "trusted_host": tr("Host fidato · file nel progetto, comandi come il tuo utente"),
            "project_write": tr("Scrittura nel progetto · comandi Kira non autorizzati")}.get(
                permission, tr("Sola lettura"))


def permission_description(permission: str) -> str:
    """What the permission allows: the window's description under the choice."""
    return {
        "full_access": tr("Consenti lettura e scrittura anche fuori dal progetto e comandi come il tuo utente. "
                          "Restano i limiti del sistema operativo, senza privilegi amministrativi automatici."),
        "trusted_host": tr("Autorizzi i comandi sul computer con i tuoi permessi. Gli strumenti file restano "
                           "nel progetto; i comandi non sono in una sandbox."),
        "project_write": tr("Consenti lettura e scrittura dei file del progetto. Codex usa la propria sandbox "
                            "workspace; i comandi Kira richiedono Host fidato o Accesso completo."),
    }.get(permission, tr("Consenti la lettura dei file. Modifiche e comandi Kira vengono rifiutati dal servizio."))


STATE_LABELS = {
    "queued": "In coda", "running": "In esecuzione", "awaiting_input": "Serve una decisione",
    "cancelling": "Arresto richiesto", "completed": "Completato", "failed": "Non riuscito",
    "cancelled": "Annullato", "interrupted": "Interrotto · esito non confermato",
}


def state_label(state: str) -> str:
    """A run's state in the window's words."""
    return tr(STATE_LABELS[state]) if state in STATE_LABELS else state


def effort_label(effort: str) -> str:
    """A reasoning level in the app's language (the service names them in English)."""
    return {"none": tr("nessuno"), "minimal": tr("minimo"), "low": tr("basso"), "medium": tr("medio"),
            "high": tr("alto"), "xhigh": tr("molto alto"), "max": tr("massimo")}.get(effort, effort)


def ago(moment: str, now: datetime | None = None) -> str:
    """How long ago a moment of the service was (ISO time), in words: «3 ore fa», «ieri»."""
    try:
        then = datetime.fromisoformat(moment)
    except ValueError:
        return ""
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    now = now or datetime.now(UTC)
    seconds = (now - then).total_seconds()
    if seconds < 60:
        return tr("adesso")
    minutes = int(seconds // 60)
    if minutes < 60:
        return tr("1 minuto fa") if minutes == 1 else tr("{count} minuti fa", count=minutes)
    hours = minutes // 60
    if hours < 24:
        return tr("1 ora fa") if hours == 1 else tr("{count} ore fa", count=hours)
    local_then, local_now = then.astimezone(), now.astimezone()
    days = (local_now.date() - local_then.date()).days
    if days <= 1:
        return tr("ieri")
    if days < 7:
        return tr("{count} giorni fa", count=days)
    return tr("il {date}", date=local_then.strftime("%d/%m/%Y"))
