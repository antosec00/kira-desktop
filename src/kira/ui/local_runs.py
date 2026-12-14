"""Long answers of local models, in the interface language.

The service reports what a local model is doing as ``backend.notice`` events with
``source: "local_progress"`` (``backends/local_progress.py``) and ends a turn with the
stable codes ``LOCAL_MODEL_SILENT`` and ``LOCAL_OUTPUT_CAP``. Here they become the chat's
status line («Il modello sta ragionando · 1.234 token · 3 min») and the summary of a
failed request; the service's own English text stays below it.
"""

from __future__ import annotations

from typing import Any

from kira.ui.text import count  # the window's own formatter once Qt is loaded
from kira.ui.presentation import tr

Json = dict[str, Any]
SOURCE = "local_progress"
SILENT_CODE = "LOCAL_MODEL_SILENT"
CAP_CODE = "LOCAL_OUTPUT_CAP"


def is_progress(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("source") == SOURCE and isinstance(payload.get("phase"), str)


def _number(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def elapsed(seconds: Any) -> str:
    """«45 s» under a minute, «3 min» from then on."""
    value = _number(seconds) or 0
    return f"{value} s" if value < 60 else f"{value // 60} min"


def progress_text(payload: Json) -> str:
    """The chat's status line while a local model works."""
    phase = payload.get("phase")
    if phase == "reasoning":
        tokens = count(_number(payload.get("tokens")) or 0)
        return tr("Il modello sta ragionando · {tokens} token · {time}", tokens=tokens,
                  time=elapsed(payload.get("seconds")))
    if phase == "tool_input":
        tool, path = str(payload.get("tool") or "?"), str(payload.get("path") or "")
        chars = count(_number(payload.get("chars")) or 0)
        if path:
            return tr("Il modello sta scrivendo con {tool} ({path}) · {chars} caratteri", tool=tool, path=path,
                      chars=chars)
        return tr("Il modello sta scrivendo con {tool} · {chars} caratteri", tool=tool, chars=chars)
    if phase == "prompt":
        return tr("Il modello sta leggendo la richiesta · {time}", time=elapsed(payload.get("seconds")))
    if phase == "silent":
        if payload.get("tool_calls_buffered") is True:
            return tr("Il modello sta scrivendo senza mandare testo · {time} (con Ollama succede mentre prepara una "
                      "chiamata a uno strumento)", time=elapsed(payload.get("seconds")))
        return tr("Il modello sta lavorando senza mandare testo · {time}", time=elapsed(payload.get("seconds")))
    return tr("Sto pensando…")


def failure_summary(outcome: Any) -> str | None:
    """The translated summary of a local answer that stayed silent or reached the length cap."""
    if not isinstance(outcome, dict):
        return None
    code = outcome.get("error_code")
    if code == SILENT_CODE:
        limit = _number(outcome.get("limit_minutes"))
        waited = (tr("{minutes} minuti", minutes=str(limit)) if limit
                  else elapsed(outcome.get("silence_seconds")))
        if outcome.get("first_token_received") is not True:
            return tr("Il modello non ha mandato nulla per {waited} prima del primo token: leggere una richiesta "
                      "lunga ha richiesto più del limite di silenzio. Alza il limite in Impostazioni → Connessioni "
                      "e limiti degli strumenti, scegli un contesto più piccolo o inizia una nuova chat.",
                      waited=waited)
        if outcome.get("tool_calls_buffered") is True:
            return tr("Il modello non ha mandato nulla per {waited} dopo aver cominciato a rispondere. Con ogni "
                      "probabilità stava scrivendo una chiamata a uno strumento molto lunga (per esempio un file "
                      "intero), che Ollama trasmette solo quando è finita. Chiedi di scrivere i file grandi a pezzi, "
                      "usa Kira Local (anteprima), che mostra le chiamate mentre vengono scritte, oppure alza il "
                      "limite di silenzio in Impostazioni → Connessioni e limiti degli strumenti.", waited=waited)
        return tr("Il modello non ha mandato nulla per {waited} dopo aver cominciato a rispondere. Ferma e invia di "
                  "nuovo la richiesta, oppure alza il limite di silenzio in Impostazioni → Connessioni e limiti "
                  "degli strumenti.", waited=waited)
    if code == CAP_CODE:
        cap = count(_number(outcome.get("max_output_tokens")) or 0)
        if outcome.get("tool_execution") == "not_started":
            return tr("La risposta ha raggiunto il tetto di {cap} token (ragionamento compreso) mentre il modello "
                      "scriveva una chiamata a uno strumento, che quindi non è stata eseguita. Chiedi il lavoro in "
                      "passi più piccoli, per esempio un file o una parte alla volta, oppure alza la lunghezza "
                      "massima di una risposta in Impostazioni → Connessioni e limiti degli strumenti.", cap=cap)
        return tr("La risposta ha raggiunto il tetto di {cap} token (ragionamento compreso) ed è incompleta. Chiedi "
                  "il lavoro in passi più piccoli, per esempio un file o una parte alla volta, oppure alza la "
                  "lunghezza massima di una risposta in Impostazioni → Connessioni e limiti degli strumenti.",
                  cap=cap)
    return None
