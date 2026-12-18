"""Translated summaries for the service's stable error codes.

The service reports a stable code and an English diagnostic. The interface
explains known codes in the selected language and keeps the service message
literal beside it, so no detail is lost and no service text is translated.
"""

from typing import Any

from kira.domain.contracts import DRAIN_REFUSAL
# The refusals without the service module, which needs Qt for pictures.
from kira.domain import image_refusals as limits
from kira.ui.presentation import join_ui, tr

#: Codes whose outcome cannot be known from the reply: the request may have
#: been applied. Their durable identity must be kept for an exact retry.
UNCERTAIN_ERRORS = frozenset({"DISCONNECTED", "INTERRUPTED", "DELIVERY_UNKNOWN", "UNKNOWN_OUTCOME",
                              "TIMEOUT", "INTERNAL", "INTERNAL_ERROR"})


def local_engine_error_summary(code: Any) -> str | None:
    """Explain Kira Local's error codes (engine, Ollama models, GGUF files)."""
    if not isinstance(code, str):
        return None
    known = {
        "LOCAL_DISABLED": tr("Kira Local (anteprima) è spento: accendilo in Impostazioni → Connessioni."),
        "LOCAL_ENGINE_MODIFIED": tr("I file del motore di Kira Local sono cambiati dopo l’installazione, quindi Kira non lo avvia. Reinstallalo da Impostazioni → Connessioni → Kira Local (anteprima): il prossimo messaggio lo scarica di nuovo da GitHub."),
        "LOCAL_ENGINE_CANCELLED": tr("Download del motore di Kira Local annullato. Riprenderà dall’inizio al prossimo messaggio."),
        "LOCAL_ENGINE_DOWNLOAD": tr("Il download del motore di Kira Local da GitHub non è riuscito. Controlla la connessione e riprova."),
        "LOCAL_ENGINE_CHECKSUM": tr("Il motore scaricato non corrisponde a quello previsto da Kira ed è stato scartato. Riprova più tardi."),
        "LOCAL_ENGINE_ARCHIVE": tr("L’archivio del motore di Kira Local non è valido ed è stato scartato."),
        "LOCAL_ENGINE_DISK_SPACE": tr("Non c’è abbastanza spazio sul disco del profilo di Kira per il motore di Kira Local."),
        "LOCAL_ENGINE_BUSY": tr("Kira Local è occupato (sta installando il motore o risponde a un’altra chat). Riprova quando ha finito."),
        "LOCAL_ENGINE_UNSUPPORTED": tr("Kira Local funziona solo su Windows e Linux con processore x86 a 64 bit."),
        "LOCAL_ENGINE_MISSING": tr("Il motore di Kira Local non è installato: il prossimo messaggio lo scarica."),
        "LOCAL_ENGINE_START_FAILED": tr("llama-server non è partito. Il dettaglio riporta le ultime righe del suo registro; spesso il modello non entra nella memoria disponibile: prova un contesto più piccolo."),
        "LOCAL_ENGINE_START_TIMEOUT": tr("llama-server non è stato pronto in tempo. Il modello potrebbe essere troppo grande per questo computer."),
        "LOCAL_ENGINE_NOT_RUNNING": tr("Kira Local non è in esecuzione."),
        "LOCAL_PLAN_REFUSED": tr("Kira Local non ha avviato il modello perché la memoria non basta (la RAM, o la RAM più il file di paging): avviarlo potrebbe bloccare il PC o farlo fallire. La riga KIRA LOCAL (ANTEPRIMA) della chat mostra i numeri e le alternative."),
        "LOCAL_TUNE_RUNNING": tr("Kira Tune sta misurando questo PC con Kira Local: riprova quando ha finito, oppure annulla la prova in Impostazioni → Connessioni → Kira Local (anteprima)."),
        "LOCAL_TUNE_NO_MODEL": tr("Avvia prima un modello di Kira Local in una chat: Kira Tune ottimizza l’ultimo modello avviato."),
        "LOCAL_TUNE_FAILED": tr("Kira Tune non è riuscito a misurare nessuna configurazione. Il registro della prova è kira-tune.log nel profilo di Kira."),
        "LOCAL_MODEL_MISSING": tr("Il file del modello non c’è più. Scaricalo di nuovo con Ollama."),
        "LOCAL_MODEL_OTHER_VOLUME": tr("Il modello di Ollama è su un disco diverso dal profilo di Kira: Kira lo riusa con collegamenti fisici, che funzionano solo sullo stesso disco, e non lo copia."),
        "LOCAL_MODEL_NO_HARD_LINKS": tr("Il disco del profilo di Kira non supporta i collegamenti fisici, quindi Kira non può riusare il modello di Ollama senza copiarlo."),
        "LOCAL_MODEL_LINK_FAILED": tr("Kira non è riuscito a collegare il file del modello di Ollama."),
        "OLLAMA_MODEL_NOT_FOUND": tr("Ollama non ha questo modello su questo computer. Scaricalo con Ollama, poi aggiorna l’elenco."),
        "OLLAMA_BLOB_MISSING": tr("Manca un file del modello di Ollama: scaricalo di nuovo con Ollama."),
        "OLLAMA_MODEL_UNSUPPORTED": tr("Questo modello di Ollama non è un modello GGUF che llama-server può caricare."),
    }
    if code in known:
        return known[code]
    if code.startswith(("LOCAL_", "OLLAMA_", "GGUF_")):
        return tr("Kira Local non è riuscito a usare il motore o il modello.")
    return None


def codex_error_summary(code: Any, *, terminal: bool = False) -> str | None:
    """Codex's stable failure codes (``CODEX_*``), with what to do in this interface."""
    if code != "CODEX_AUTH_REQUIRED":
        return None
    what = tr("L’accesso a Codex non vale più (scaduto o revocato), anche se Codex può dirsi ancora collegato: "
              "Kira non può usare il tuo account ChatGPT finché non accedi di nuovo.")
    how = (tr("Scrivi /provider, scegli Codex e premi Ctrl+A.") if terminal
           else tr("Apri Modelli, scegli Codex e premi «Accedi con Codex»."))
    return join_ui([what, how], " ")


def claude_api_error_summary(code: Any, details: Any = None) -> str | None:
    """Explain the Claude API's codes (``CLAUDE_API_*``): never the library's English text."""
    if not isinstance(code, str) or not code.startswith("CLAUDE_API_"):
        return None
    details = details if isinstance(details, dict) else {}
    seconds = details.get("retry_after_seconds")
    wait = (tr("riprova tra {seconds} secondi", seconds=str(seconds)) if type(seconds) is int and seconds > 0
            else tr("riprova tra poco"))
    if code == "CLAUDE_API_REFUSAL":
        parts = [tr("Claude ha rifiutato di continuare questa richiesta.")]
        category = details.get("category")
        if isinstance(category, str) and category:
            parts.append(tr("Categoria: {category}.", category=category))
        explanation = details.get("explanation")
        if isinstance(explanation, str) and explanation:
            parts.append(tr("Spiegazione: {explanation}", explanation=explanation))
        return join_ui(parts, " ")
    known = {
        "CLAUDE_API_LIBRARY_MISSING": tr("Manca la libreria di Anthropic: aggiorna Kira."),
        "CLAUDE_API_NO_CREDENTIAL": tr("Claude API non configurato: salva una chiave in Impostazioni → Connessioni "
                                       "o accedi con ant auth login."),
        "CLAUDE_API_KEY_INVALID": tr("Chiave API non valida o accesso scaduto: controlla la chiave in Impostazioni → "
                                     "Connessioni o ripeti ant auth login."),
        "CLAUDE_API_CREDIT_EXHAUSTED": tr("Credito API esaurito: si rinnova con il piano o si ricarica nella Console."),
        "CLAUDE_API_SPEND_LIMIT": tr("L’organizzazione ha raggiunto il limite di spesa dell’API: alzalo nella Console "
                                     "o aspetta il mese prossimo."),
        "CLAUDE_API_RAMP_LIMIT": tr("L’uso dell’API sta crescendo più in fretta di quanto l’account consente: {wait}.",
                                    wait=wait),
        "CLAUDE_API_RATE_LIMITED": tr("Troppe richieste in poco tempo (limite di frequenza dell’API): {wait}.", wait=wait),
        "CLAUDE_API_OVERLOADED": tr("I server di Anthropic sono sovraccarichi: riprova tra poco."),
        "CLAUDE_API_MODEL_NOT_FOUND": tr("Modello non trovato, o la chiave non può usarlo: scegline un altro e aggiorna "
                                         "il catalogo."),
        "CLAUDE_API_PERMISSION": tr("La chiave non ha il permesso per questa richiesta."),
        "CLAUDE_API_CONTEXT_FULL": tr("La richiesta supera la finestra di contesto del modello: compatta la chat o "
                                      "comincia una chat nuova."),
        "CLAUDE_API_SERVER_ERROR": tr("Errore interno dell’API di Claude: riprova tra poco."),
        "CLAUDE_API_UNREACHABLE": tr("L’API di Claude non risponde: controlla la connessione a Internet."),
        "CLAUDE_API_INTERRUPTED": tr("La risposta di Claude si è interrotta prima della fine: riprova."),
    }
    return known.get(code, tr("L’API di Claude ha rifiutato la richiesta. Apri i dettagli dell’esecuzione."))


def error_summary(code: Any) -> str | None:
    """Explain a known service error code; unknown codes have no summary."""
    if not isinstance(code, str):
        return None
    local = local_engine_error_summary(code) or claude_api_error_summary(code)
    if local is not None:
        return local
    return {
        "BUSY": tr("Il servizio sta completando altro lavoro o aggiornando le impostazioni. Riprova quando ha finito."),
        "ARCHIVED": tr("La chat è archiviata: ripristinala prima di continuare."),
        "QUEUE_FULL": tr("La coda del progetto è piena: attendi la fine delle richieste o rimuovine alcune."),
        "CONFLICT": tr("La richiesta non corrisponde più allo stato registrato dal servizio. Aggiorna la vista e riprova."),
        "SHUTTING_DOWN": tr("Il servizio di Kira si sta riavviando: riprova tra qualche secondo."),
        "AUTH_REQUIRED": tr("Serve l’accesso al provider: collegalo da Modelli e riprova."),
        "UNSUPPORTED": tr("Operazione non supportata da questo provider o in questa chat."),
        "INVALID_ARGUMENT": tr("Il servizio ha rifiutato la richiesta perché non è valida."),
        "NOT_FOUND": tr("L’elemento richiesto non è più disponibile. Aggiorna la vista."),
        "MANAGED_RUN": tr("Questo lavoro appartiene a un Team: gestiscilo dalla vista Team."),
        "UNAVAILABLE": tr("Funzione non disponibile in questo momento."),
        "PERMISSION_DENIED": tr("Operazione non consentita dai permessi del progetto o della chat."),
        "UNSAFE_PATH": tr("Percorso non consentito: usa un file contenuto nel progetto."),
        "LIMIT_REACHED": tr("È stato raggiunto un limite del servizio."),
        "PROVIDER_DISABLED": tr("Questo provider è spento: accendilo in Modelli con «Attiva provider»."),
    }.get(code)


def shutting_down_text(message: Any) -> str:
    """SHUTTING_DOWN in the interface language: closing «when done», or a service that restarts."""
    if message == DRAIN_REFUSAL:
        return tr("Kira si chiude appena finisce il lavoro in corso, quindi non ne comincia altro. "
                  "Per continuare, annulla la chiusura.")
    return tr("Il servizio di Kira si sta riavviando: riprova tra qualche secondo.")


def restart_summary(reason: Any) -> str | None:
    """Why a run ended when systemd restarted Kira's service on its own."""
    if reason == "out_of_memory":
        return tr("Kira si è riavviata perché il computer ha finito la memoria (un comando usava troppa RAM). "
                  "Il lavoro si è interrotto: controlla l’ultimo passo e chiedi a Kira di continuare.")
    if reason == "unexpected":
        return tr("Kira si è riavviata da sola dopo un arresto imprevisto. Il lavoro si è interrotto: "
                  "controlla l’ultimo passo e chiedi a Kira di continuare.")
    return None


def browser_error_summary(code: Any) -> str | None:
    """Explain the browser worker's result codes; its English messages stay in the details."""
    if not isinstance(code, str):
        return None
    return {
        "browser_timeout": tr("L’operazione del browser ha superato il tempo massimo e il suo esito non è noto. Il browser e le schede restano aperti: controlla la pagina prima di riprovare."),
        "browser_error_page": tr("La pagina non è stata caricata: la scheda mostra la pagina di errore di Chromium."),
        "browser_sandbox_unavailable": tr("Il browser non si è avviato perché il sistema blocca la sandbox di Chromium (namespace utente limitati da AppArmor, per esempio su Ubuntu 24.04 e successivi). Kira non disattiva mai la sandbox: segui la risoluzione dei problemi della guida all’installazione."),
        "network_budget_exhausted": tr("Il budget di rete del browser per questa pagina è esaurito e la pagina può essere incompleta. Riparte con la navigazione successiva."),
        # The service's own code: on Linux the browser is installed once, explicitly, per profile.
        "BROWSER_NOT_INSTALLED": tr("Il browser di Kira non è installato in questo profilo: installalo una volta con kira-desktop browser-install, poi riprova."),
    }.get(code)


def tool_error_summary(tool: str, code: Any) -> str | None:
    """Explain a recorded tool result code, which can depend on the tool that reported it."""
    if code == "command_out_of_memory":
        # The kernel ended the command (or the program it waited for); Kira went on.
        return tr("Chiuso dal sistema per memoria esaurita: il comando usava più RAM di quella disponibile.")
    if code == "write_confinement_unavailable":
        # A completed command under Trusted host that nothing confined.
        return tr("Eseguito senza blocco delle scritture: questo sistema non lo offre.")
    if code == "UNSUPPORTED" and (tool == "write_file" or tool.endswith(".write_file")):
        return tr("Il file esistente non è testo UTF-8: write_file non lo sostituisce, perché read_file non può mostrarne i byte. Modificalo con un comando o fuori da Kira.")
    return browser_error_summary(code)


def browser_error_text(error: Any, fallback: str) -> str:
    """Like service_error_text, for the browser's own result codes only."""
    if not isinstance(error, dict):
        return fallback
    message = error.get("message")
    literal = message if isinstance(message, str) and message.strip() else ""
    summary = browser_error_summary(error.get("code"))
    if summary is None:
        return literal or fallback
    if not literal:
        return summary
    return tr("{summary}\nDettaglio del servizio: {message}", summary=summary, message=literal)


def service_error_text(error: Any, fallback: str) -> str:
    """A translated summary for a known code, followed by the literal service message.

    Unknown codes keep the literal service message alone, as before; a reply
    without a message uses the caller's translated fallback.
    """
    if not isinstance(error, dict):
        return fallback
    message = error.get("message")
    if error.get("code") == "SHUTTING_DOWN":
        # The service's English adds nothing to the explanation.
        return shutting_down_text(message)
    literal = message if isinstance(message, str) and message.strip() else ""
    summary = error_summary(error.get("code"))
    if summary is None:
        return literal or fallback
    if not literal or literal == summary:
        return summary
    return tr("{summary}\nDettaglio del servizio: {message}", summary=summary, message=literal)


def attachment_error_text(error: Any) -> str:
    """Why an image could not be attached, in the interface language, with what to do.

    The service refuses an import with INVALID_ATTACHMENT and one of its stable messages;
    each becomes a plain sentence here, and an unknown one a general sentence, never the
    service's English. Other codes keep the usual summary.
    """
    if not isinstance(error, dict) or error.get("code") != "INVALID_ATTACHMENT":
        return service_error_text(error, tr("Impossibile importare l'immagine."))
    damaged = tr("L'immagine è danneggiata o incompleta e Kira non riesce a leggerla. Salvala di nuovo, "
                 "o scegline un'altra copia, e allegala ancora.")
    known = {
        limits.NOT_AN_IMAGE: tr("Questo file non è un'immagine che Kira sa allegare: usa una foto PNG, JPEG, "
                                "WebP o GIF non animata."),
        limits.HEIF_PHOTO: tr("Kira non legge le foto HEIC, il formato di serie dell'iPhone. Esportala in JPEG "
                              "(per esempio dall'app Foto) e allegala di nuovo. Sull'iPhone, con Impostazioni → "
                              "Fotocamera → Formati → «Più compatibile», le foto nuove sono già in JPEG."),
        limits.ANIMATED: tr("Le immagini animate non si possono allegare: scegli un'immagine ferma."),
        limits.EMPTY_FILE: tr("Il file dell'immagine è vuoto."),
        limits.TOO_MANY_BYTES: tr("Il file supera 32 MiB e Kira non lo apre. Salvane una copia più leggera, per "
                                  "esempio in JPEG, e allegala."),
        limits.TOO_MANY_PIXELS: tr("La foto ha più di 250 milioni di pixel e Kira non la apre. Salvane una copia "
                                   "più piccola e allegala."),
        limits.WHOLE_PIXELS: tr("Un'immagine PNG, WebP o GIF può avere al massimo 32 milioni di pixel. Salvala "
                                "in JPEG, o più piccola, e allegala di nuovo."),
        limits.DAMAGED: damaged,
        limits.UNDECODABLE: damaged,
        limits.TOO_DETAILED: tr("Kira non riesce a ridurre questa immagine abbastanza da allegarla. Prova con una "
                                "copia più piccola."),
        limits.CHANGED: tr("Il file è cambiato mentre Kira lo leggeva: allegalo di nuovo."),
        limits.UNREADABLE: tr("Kira non riesce ad aprire il file o a salvarne la copia: controlla che il file ci "
                              "sia ancora e che il disco abbia spazio."),
    }
    return known.get(str(error.get("message") or ""),
                     tr("Kira non è riuscito ad allegare questa immagine. Prova con un'altra copia, in JPEG o PNG."))
