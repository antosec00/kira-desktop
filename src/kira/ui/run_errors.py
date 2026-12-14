"""Compact presentation of the latest failed ordinary chat request."""

import json
import re
import sys
from typing import Any

from kira import __version__
from kira.ui.presentation import tr
from kira.ui.local_runs import failure_summary as local_answer_summary
from kira.ui.service_errors import (claude_api_error_summary, codex_error_summary, local_engine_error_summary,
                                    restart_summary)

Json = dict[str, Any]
MAX_ERROR_PREVIEW = 360
MAX_REQUEST_PREVIEW = 120
# Kira's own failure texts (not provider prose), shown in the interface language.
DEEPSEEK_WEB_TOKEN_EXPIRED = "Token web DeepSeek scaduto: ricollegalo"


def _updates() -> Any:
    """The report helpers live with the window's updater (Qt): loaded only for a report."""
    from kira.ui import updates

    return updates


def _known_failure(literal_error: str) -> tuple[str, str] | None:
    """A translated text and a stable code for a failure Kira itself describes."""
    if literal_error.strip() == DEEPSEEK_WEB_TOKEN_EXPIRED:
        return str(tr("Token web DeepSeek scaduto: ricollegalo")), "DEEPSEEK_WEB_TOKEN_EXPIRED"
    return None


def _derive_error_code(state: str, literal_error: str, outcome: Any) -> str:
    if isinstance(outcome, dict):
        raw_code = outcome.get("code") or outcome.get("reason")
        if isinstance(raw_code, str) and raw_code.strip():
            return raw_code.strip()[:64]
        status = outcome.get("http_status")
        if type(status) is int and status > 0:
            return f"HTTP_{status}"
    match = re.search(r"\(([A-Za-z0-9_]+(?:Error|Exception|Timeout))\)", literal_error)
    if match:
        return match.group(1)[:64]
    return "RUN_INTERRUPTED" if state == "interrupted" else "RUN_FAILED"


def build_run_error_report_preview(
    *,
    title: str,
    summary: str,
    error_preview: str,
    details: str,
    backend: str = "",
    model: str = "",
    code: str = "",
    installation_id: str = "",
) -> str:
    """Build the exact redacted text shown in the confirmation dialog and sent to telemetry."""
    header_lines: list[str] = [str(title or "Errore esecuzione")]
    if summary and str(summary) != str(title):
        header_lines.append(str(summary))
    if installation_id:
        header_lines.append(f"Installazione: {installation_id}")
    if backend or model:
        provider_info = f"{backend} ({model})" if (backend and model) else (backend or model)
        header_lines.append(f"Provider: {provider_info}")
    if code:
        header_lines.append(f"Codice: {code}")
    if error_preview:
        header_lines.append(f"Errore: {error_preview}")

    body_block = str(details or "").strip()
    if body_block:
        try:
            parsed = json.loads(body_block)
            if isinstance(parsed, dict):
                sanitized: Json = {
                    "installation_id": installation_id or None,
                    "kira_version": __version__,
                    "os": _updates().detect_os_platform(),
                    "backend": backend or None,
                    "model": model or None,
                    "error_code": code or None,
                }
                for key, val in parsed.items():
                    if key in {"request", "request_truncated", "prompt", "prompt_truncated"}:
                        continue
                    sanitized[key] = val
                body_block = json.dumps(sanitized, ensure_ascii=False, indent=2, default=str)
        except (ValueError, TypeError):
            pass

    combined = "\n".join(header_lines)
    if body_block:
        combined = f"{combined}\n\n{body_block}"
    return _updates().redact_report_text(combined).strip()


def run_error_presentation(
    run: Json,
    details: str,
    *,
    fallback_backend: str = "",
    fallback_model: str = "",
    reported_code: str = "",
    installation_id: str = "",
    restart_reason: str = "",
    report: bool = True,
    terminal: bool = False,
) -> Json:
    """Derive labels from durable state without interpreting provider prose.

    ``report=False`` leaves out the error report's preview, which needs the window's
    updater (Qt): Kira Terminal shows the same texts without a report.

    ``terminal`` picks the instructions of Kira Terminal (commands) instead of the window's.

    ``restart_reason`` is the service's word (``out_of_memory``, ``unexpected``)
    when systemd restarted it on its own and this run ended with that stop.
    """
    state = run.get("state")
    if state not in {"failed", "interrupted"}:
        return {"visible": False}
    error = run.get("error")
    literal_error = error if isinstance(error, str) else ""
    outcome = run.get("outcome")
    status = outcome.get("http_status") if isinstance(outcome, dict) else None
    if state == "interrupted" and isinstance(outcome, dict) and outcome.get("service_stop"):
        restart_reason = str(outcome["service_stop"])
    restarted = restart_summary(restart_reason) if state == "interrupted" else None
    summary: Any = ""
    # A local model's long answer (silence past the limit, length cap) before Kira Local's own codes.
    long_answer = local_answer_summary(outcome)
    local = local_engine_error_summary(outcome.get("error_code")) if isinstance(outcome, dict) else None
    # The Claude API's codes: a translated explanation instead of the provider's English.
    claude = claude_api_error_summary(outcome.get("error_code"), outcome) if isinstance(outcome, dict) else None
    # Codex's sign-in no longer valid: what happened and how to sign in again; its words stay below.
    codex = codex_error_summary(outcome.get("error_code"), terminal=terminal) if isinstance(outcome, dict) else None
    if restarted:
        summary = restarted
    elif claude:
        summary = claude
    elif codex:
        summary = codex
    elif long_answer:
        summary = long_answer
    elif type(status) is int and status == 503:
        summary = tr("Il provider non era disponibile per questa richiesta (HTTP 503).")
    elif (local and isinstance(outcome, dict) and outcome.get("error_code") == "LOCAL_PLAN_REFUSED"
          and isinstance(outcome.get("plan"), dict) and "PySide6.QtCore" in sys.modules):
        # (Without Qt, as in Kira Terminal, the stable code's explanation below is shown.)
        # «Do not start»: the numbers and the alternatives, in the interface language.
        from kira.ui.kira_local import refusal_text
        summary = refusal_text(str(run.get("model") or fallback_model or ""), outcome["plan"])
    elif local:
        # Kira Local's stable codes: a translated explanation, the service text stays below.
        summary = local
    elif not literal_error:
        summary = (tr("L’esecuzione è stata interrotta e l’esito non è confermato.") if state == "interrupted"
                   else tr("Il servizio non ha fornito un motivo. Apri i dettagli dell’esecuzione."))
    preview = literal_error[:MAX_ERROR_PREVIEW]
    if len(literal_error) > MAX_ERROR_PREVIEW:
        preview += "…"
    known = _known_failure(literal_error)
    if known is not None:
        preview = known[0]
    elif claude or restarted:
        # The summary says it in the interface language; the service's English stays in Details.
        preview = ""
    request = " ".join(str(run.get("prompt") or "").split())
    if len(request) > MAX_REQUEST_PREVIEW:
        request = request[:MAX_REQUEST_PREVIEW].rstrip() + "…"
    title = tr("Richiesta non riuscita") if state == "failed" else tr("Esecuzione interrotta")
    backend = str(run.get("backend") or fallback_backend or "")
    model = str(run.get("model") or fallback_model or "")
    code = (known[1] if known is not None
            else ("SERVICE_RESTARTED_OUT_OF_MEMORY" if restart_reason == "out_of_memory" else "SERVICE_RESTARTED")
            if restarted else _derive_error_code(str(state), literal_error, outcome))
    clean_install_id = str(installation_id or "").strip()
    report_preview = build_run_error_report_preview(
        title=str(title),
        summary=str(summary),
        error_preview=preview,
        details=details,
        backend=backend,
        model=model,
        code=code,
        installation_id=clean_install_id,
    ) if report else ""
    clean_reported_code = str(reported_code or "").strip()
    return {
        "visible": True,
        "runId": str(run.get("id", "")),
        "title": title,
        "summary": summary,
        "errorPreview": preview,
        "requestExcerpt": request,
        "details": details,
        "backend": backend,
        "model": model,
        "code": code,
        "installationId": clean_install_id,
        "alreadyReported": bool(clean_reported_code),
        "reportedCode": clean_reported_code,
        "reportPreview": report_preview,
    }

