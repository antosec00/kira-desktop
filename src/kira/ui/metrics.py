"""Bounded presentation of reported usage, estimates and host observations."""

import math
from typing import Any

from PySide6.QtCore import QObject, Slot

from kira.domain.pricing import (
    calculate_cost_telemetry,
    estimate_context_gauge,
    evaluate_budget,
    openai_api_pricing,
)
from kira.domain.request_layout import PROVIDER_INPUT, apportion
from kira.ui.i18n import current_language, locale
from kira.ui.presentation import join_ui, tr

UNKNOWN = "Non disponibile"


def number(value: Any, maximum: int = 2**63 - 1) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0 or value > maximum or not math.isfinite(value):
        return None
    return value


def count(value: Any) -> str:
    valid = number(value)
    if valid is None or int(valid) != valid:
        return tr(UNKNOWN)
    return _legacy_italian_grouping(locale().toString(int(valid)))


def _legacy_italian_grouping(text: str) -> str:
    # Qt's current Italian CLDR data omits the separator for four-digit values.
    # Keep Kira's established Italian display while using Qt's locale symbols.
    if current_language() == "it":
        integer, separator, fraction = text.partition(locale().decimalPoint())
        if len(integer) == 4 and integer.isdecimal():
            return integer[0] + locale().groupSeparator() + integer[1:] + separator + fraction
    return text


def decimal(value: float, digits: int = 1) -> str:
    return _legacy_italian_grouping(locale().toString(float(value), "f", digits))


def gib(value: Any) -> str:
    valid = number(value)
    return tr(UNKNOWN) if valid is None else f"{decimal(valid / 1024**3)} GiB"


def label(value: Any, fallback: str = UNKNOWN) -> str:
    return value[:256] if isinstance(value, str) and value.strip() else tr(fallback)


def mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def row(name: str, value: str) -> dict[str, str]:
    return {"label": name, "value": value}


def context_card(context: dict[str, Any]) -> dict[str, Any]:
    """Context capacity is distinct from measured input and estimated next input."""
    policy = mapping(context.get("policy"))
    metrics = mapping(context.get("metrics"))
    partial = (metrics.get("measurement") == "partial_estimate"
               or (metrics.get("opaque_context") is True
                   and metrics.get("measurement") != "provider_preflight"))
    sources = {"account_catalog": tr("Catalogo dell’account"), "model_catalog": tr("Catalogo dell’account"),
               "provider_catalog": tr("Catalogo del provider"), "catalog": tr("Catalogo del provider"),
               "provider_catalog_maximum": tr("Massimo del catalogo del provider"),
               "provider": tr("Misura del provider"), "fallback": tr("Stima prudenziale Kira"),
               "ollama_requested_num_ctx": tr("Contesto scelto per questa chat"),
               "ollama_loaded_model": tr("Modello caricato in Ollama"),
               "ollama_modelfile": tr("Parametro num_ctx del modello"),
               "ollama_default_assumed": tr("Valore di serie di Ollama, presunto"),
               "endpoint_server": tr("Contesto dichiarato dal server"),
               "endpoint_setting": tr("Finestra indicata nelle Impostazioni"),
               "endpoint_default_assumed": tr("Finestra non dichiarata, presunta di 4096 token"),
               "kira_local_default": tr("Contesto di serie di Kira Local")}
    source_key = policy.get("source", policy.get("capacity_source"))
    source = sources.get(str(source_key or ""), label(source_key))
    verification = (tr("Capacità verificata per questa connessione.") if policy.get("verified", policy.get("maximum_verified")) is True
                    else tr("Il valore dichiarato non prova che l’intera finestra sia utilizzabile con questo account."))
    rows = [row(tr("Finestra predefinita dichiarata"), count(policy.get("default_context_window", policy.get("context_window")))),
            row(tr("Massimo dichiarato dal catalogo"), count(policy.get("max_context_window"))),
            row(tr("Finestra usata da Kira"), count(policy.get("active_context_window", policy.get("context_window")
                    if "default_context_window" in policy else None))),
            row(tr("Spazio riservato a risposta e strumenti"), count(policy.get("reserve_tokens", policy.get("reserved_tokens")))),
            row(tr("Soglia di compattazione"), count(policy.get("compact_threshold"))),
            row(tr("Ingresso dell’ultima richiesta misurata"), count(metrics.get("input_tokens"))),
            row(tr("Ultima stima del contesto"), count(None if partial else metrics.get("estimated_tokens")))]
    # DeepSeek keeps Kira-managed compaction; OpenAI direct plans on the catalog maximum.
    if context.get("mode") == "automatic_kira" or context.get("backend") in {"deepseek_account", "ollama",
                                                                              "openai_compatible", "claude_api", "kira_local"}:
        note: str = tr("Automatico — compattazione Kira. Fonte: {source}. {verification} Lo spazio residuo non è misurato.",
                       source=source, verification=verification)
    else:
        note = tr("Automatico — massimo disponibile. Fonte: {source}. {verification} Lo spazio residuo non è misurato.",
                  source=source, verification=verification)
    note += "\n" + tr("Stime e conteggi preliminari si riferiscono all’ultimo calcolo e possono non includere la risposta più recente.")
    if partial:
        rows.append(row(tr("Ultima stima della parte visibile"), count(metrics.get("visible_estimated_tokens"))))
        note += "\n" + tr("Parte del contesto è gestita internamente dal provider. La stima riguarda solo i contenuti visibili; il totale non è disponibile.")
    elif number(metrics.get("preflight_input_tokens")) is not None:
        rows.append(row(tr("Ultimo conteggio preliminare del provider"), count(metrics.get("preflight_input_tokens"))))
    return {"title": tr("Finestra di contesto"), "rows": rows, "note": note}


def _estimate_parts() -> tuple[tuple[str, str, str], ...]:
    """The parts of a request in the order they are shown; results appear inside their part."""
    return (("tools", tr("strumenti"), ""), ("instructions", tr("istruzioni di Kira"), ""),
            ("project", tr("progetto e note"), ""), ("other_chats", tr("altre chat"), ""),
            ("service", tr("dati del servizio"), ""),
            ("history", tr("cronologia"), "history_tool_results"), ("prompt", tr("richiesta"), ""),
            ("turn", tr("giri di strumenti di questo messaggio"), "turn_tool_results"),
            ("images", tr("immagini"), ""))


def _estimate(usage: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], int, bool] | None:
    """(tokens per part, bytes per part, total, whether the total is the provider's count).

    When the provider counted this same request, its count is the total and the parts are
    that count spread in proportion to Kira's estimate; otherwise the estimate is shown.
    """
    estimate = mapping(usage.get("request_estimate"))
    tokens, sizes = mapping(estimate.get("tokens")), mapping(estimate.get("bytes"))
    total = number(estimate.get("estimated_tokens"))
    if total is None or int(total) != total or not tokens:
        return None
    counted = estimate.get(PROVIDER_INPUT)
    if type(counted) is int and counted > 0 and counted == usage.get("input_tokens"):
        shares = apportion(tokens, counted)
        if shares:
            return shares, sizes, counted, True
    return tokens, sizes, int(total), False


def _cache_ttl(usage: dict[str, Any]) -> Any:
    """How long the provider was asked to keep Kira's cache entries, when Kira chose it."""
    return {"5m": tr("5 minuti"), "1h": tr("1 ora")}.get(str(usage.get("cache_ttl") or ""), "")


def request_estimate_line(usage: dict[str, Any]) -> str:
    """One line on the last request: its parts beside what the provider reported."""
    found = _estimate(usage)
    if found is None:
        return ""
    tokens, _, total, counted = found
    parts: list[str] = []
    for key, name, inner in _estimate_parts():
        value = number(tokens.get(key)) or 0
        nested = (number(tokens.get(inner)) or 0) if inner else 0
        if not value and not nested:
            continue
        text = tr("{part} {tokens}", part=name, tokens=count(value + nested))
        if nested:
            text = tr("{part} (risultati degli strumenti {tokens})", part=text, tokens=count(nested))
        parts.append(text)
    reported, cached = number(usage.get("input_tokens")), number(usage.get("cached_input_tokens"))
    if counted:
        provider = tr("in cache dal fornitore: {cached}", cached=count(cached) if cached is not None
                      else tr(UNKNOWN))
        provider = _with_cache_ttl(provider, usage)
        return tr("Ultima richiesta al modello: {total} token contati dal fornitore; "
                  "ripartizione stimata: {parts} · {provider}",
                  total=count(total), parts=join_ui(parts, ", "), provider=provider)
    provider = (tr("in cache dal fornitore: {cached} su {input}", cached=count(cached), input=count(reported))
                if reported is not None and cached is not None else
                tr("in cache dal fornitore: {cached}", cached=tr(UNKNOWN)))
    provider = _with_cache_ttl(provider, usage)
    return tr("Ultima richiesta al modello: circa {total} token, di cui {parts} · {provider}",
              total=count(total), parts=join_ui(parts, ", "), provider=provider)


def _with_cache_ttl(provider: Any, usage: dict[str, Any]) -> Any:
    ttl = _cache_ttl(usage)
    return join_ui((provider, tr("ricordo chiesto al fornitore: {duration}", duration=ttl)), " · ") if ttl else provider


def request_estimate_card(usage: dict[str, Any]) -> dict[str, Any] | None:
    found = _estimate(usage)
    if found is None:
        return None
    tokens, sizes, total, counted = found
    rows = [row(tr("Totale contato dal fornitore"), tr("{tokens} token", tokens=count(total))) if counted
            else row(tr("Totale stimato"), tr("circa {tokens} token", tokens=count(total)))]
    for key, name, inner in _estimate_parts():
        for part, label_text in ((key, name), (inner, tr("di cui risultati degli strumenti"))):
            value = number(tokens.get(part)) if part else None
            if not value:
                continue
            size = number(sizes.get(part))
            rows.append(row(label_text, tr("circa {tokens} token · {bytes} byte", tokens=count(value),
                                           bytes=count(size)) if size is not None else
                            tr("circa {tokens} token", tokens=count(value))))
    ttl = _cache_ttl(usage)
    if ttl:
        rows.append(row(tr("Ricordo chiesto al fornitore"), ttl))
    explanation: Any = (tr(
        "Il totale è il conteggio del fornitore per questa richiesta. La ripartizione tra le parti è "
        "una stima di Kira: il totale è diviso in proporzione a un token ogni 3 byte di testo e alle "
        "dimensioni delle immagini.") if counted else tr(
        "Stima di Kira, non il conteggio del fornitore: un token ogni 3 byte di testo, le immagini "
        "in base alle dimensioni. Il fornitore conta anche la propria formattazione dei messaggi e "
        "degli strumenti; il suo conteggio è in «Token in ingresso»."))
    if ttl:
        explanation = join_ui((explanation, tr(
            "Ricordo chiesto al fornitore: per quanto tempo conservare in cache l’inizio della "
            "richiesta. Kira chiede 5 minuti, oppure 1 ora quando l’ultima richiesta della chat al "
            "modello è di più di 5 minuti prima.")), "\n")
    note = join_ui((request_estimate_line(usage), explanation), "\n")
    return {"title": tr("Composizione stimata dell’ultima richiesta"), "note": note, "rows": rows}


def present_metrics(usage: dict[str, Any], resources: dict[str, Any],
                    context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Keep per-request, cumulative and capacity measures separate, including missing values."""
    source = label(usage.get("source"))
    provider = {"codex": "Codex", "ollama": "Ollama",
                "openai_chatgpt": tr("OpenAI diretto · ChatGPT"), "openai_api": "OpenAI API",
                "deepseek_account": tr("DeepSeek Account"), "deepseek_web": tr("DeepSeek Web"),
                "claude_code": tr("Claude Code"),
                "google_cloud": tr("Google Cloud · Vertex AI"),
                "openrouter": tr("OpenRouter"),
                "openai_compatible": tr("Endpoint compatibile OpenAI"),
                "claude_api": "Claude API",
                "kira_local": tr("Kira Local (anteprima)"),
        "kira_cloud": tr("Kira Cloud")}.get(source, source)
    scope = usage.get("scope")
    claude = source == "claude_code"
    heading = tr("Ultima richiesta") if scope == "last_request" else tr("Ultima misura del provider")
    if source == "ollama" and number(usage.get("round")) is not None:
        heading = tr("Ultimo ciclo di generazione")
    note = tr("Provider: {provider}. I token in cache sono già inclusi nell’ingresso.", provider=provider)
    rows = [row(tr("Token in ingresso"), count(usage.get("input_tokens"))),
            row(tr("Di cui in cache"), count(usage.get("cached_input_tokens"))),
            row(tr("Token in uscita"), count(usage.get("output_tokens"))),
            row(tr("Totale riportato"), count(usage.get("total_tokens")))]
    if claude:
        # Claude Code reports a whole turn; Kira folds cache reads and writes into input.
        heading = tr("Ultimo turno")
        note = tr("Provider: Claude Code. Totali del turno riportati da Claude Code; l’ingresso comprende i token letti e scritti in cache.")
        rows.insert(0, row(tr("Richieste al modello"), count(usage.get("requests"))))
        rows.insert(3, row(tr("Scritti in cache"), count(usage.get("cache_creation_input_tokens"))))
    cards: list[dict[str, Any]] = [{"title": heading, "note": note, "rows": rows}]
    estimate_card = request_estimate_card(usage)
    if estimate_card is not None:
        cards.append(estimate_card)
    last = mapping(usage.get("last_request")) if claude else {}
    if last:
        cards.append({
            "title": tr("Ultima richiesta"),
            "note": tr("Contesto inviato con l’ultima richiesta del turno: è l’occupazione attuale della finestra, cache inclusa."),
            "rows": [row(tr("Token in ingresso"), count(last.get("input_tokens"))),
                     row(tr("Di cui in cache"), count(last.get("cached_input_tokens"))),
                     row(tr("Token in uscita"), count(last.get("output_tokens")))],
        })
    thread = mapping(usage.get("thread_total"))
    if thread:
        cards.append({
            "title": tr("Totale della sessione del provider"),
            "note": tr("Conteggi cumulativi su più richieste; non indicano il contesto occupato."),
            "rows": [row(tr("Token totali"), count(thread.get("totalTokens"))),
                     row(tr("Token in ingresso"), count(thread.get("inputTokens"))),
                     row(tr("Di cui in cache"), count(thread.get("cachedInputTokens"))),
                     row(tr("Token in uscita"), count(thread.get("outputTokens"))),
                     row(tr("Token di ragionamento"), count(thread.get("reasoningOutputTokens")))],
        })
    if context and context.get("backend") in {"openai_chatgpt", "openai_api"}:
        cards.append(context_card(context))
    elif claude:
        capacity = number(usage.get("model_context_window"))
        occupied = number(last.get("input_tokens"))
        share = (f"{decimal(occupied / capacity * 100)} %" if capacity and occupied is not None
                 and occupied <= capacity else tr(UNKNOWN))
        cards.append({
            "title": tr("Finestra di contesto"),
            "note": tr("Capacità dichiarata da Claude Code per il modello {model}. L’occupazione confronta l’ingresso dell’ultima richiesta con la capacità.",
                       model=label(usage.get("model"))),
            "rows": [row(tr("Capacità in token"), count(capacity)),
                     row(tr("Contesto dell’ultima richiesta"), count(occupied)),
                     row(tr("Occupazione"), share)],
        })
    else:
        cards.append({
            "title": tr("Finestra di contesto"),
            "note": tr("Capacità dichiarata dal provider. Lo spazio residuo non è misurato."),
            "rows": [row(tr("Capacità in token"), count(usage.get("model_context_window")))],
        })
    memory = mapping(resources.get("memory"))
    total = number(memory.get("total_bytes"))
    available = number(memory.get("available_bytes"))
    used = total - available if total is not None and available is not None and available <= total \
        else None
    if total is not None and available is not None and available > total:
        available = None
    cards.append({
        "title": tr("RAM del sistema"),
        "note": tr("Risorse osservate sull’host · fonte: {origin}.", origin=label(memory.get("source"))),
        "rows": [row(tr("In uso (totale − disponibile)"), gib(used)),
                 row(tr("Disponibile"), gib(available)), row(tr("Totale"), gib(total))],
    })
    gpus = resources.get("gpus")
    gpu_list = gpus[:16] if isinstance(gpus, list) else []
    for gpu_value in gpu_list:
        gpu = mapping(gpu_value)
        total = number(gpu.get("memory_total_bytes"))
        used = number(gpu.get("memory_used_bytes"))
        if total is not None and used is not None and used > total:
            used = None
        load = number(gpu.get("utilization_percent"), 100)
        cards.append({
            "title": label(gpu.get("name"), "GPU"),
            "note": tr("GPU dell’host · fonte: {origin}.", origin=label(gpu.get("source"))),
            "rows": [row(tr("Memoria in uso"), gib(used)), row(tr("Memoria totale"), gib(total)),
                     row(tr("Utilizzo GPU"), tr(UNKNOWN) if load is None else f"{decimal(load)} %")],
        })
    if not gpu_list:
        cards.append({"title": tr("GPU del sistema"), "note": tr("Nessuna misura GPU disponibile."),
                      "rows": []})
    return {"cards": cards,
            "note": tr("Le risorse dell’host non misurano il consumo del modello remoto. "
                    "Costi e token residui non sono stimati.")}


def usd_text(value: Any, billing_mode: str = "api", *, with_mode: bool = True) -> str:
    valid = number(value)
    if valid is None:
        return tr(UNKNOWN)
    if billing_mode == "local":
        base = "$" + decimal(0.0, 2)
        return base + " · " + tr("Locale") if with_mode else base
    digits = 4 if 0 < valid < 0.1 else 2
    base = "$" + decimal(float(valid), digits)
    if with_mode and billing_mode == "subscription":
        return base + " " + tr("(stima eq. API)")
    return base


def money_text(value: float, currency: str = "EUR", digits: int = 2) -> str:
    """An amount in the interface language, like the model prices: "14,20 €" in Italian,
    "14.20 €" in English; dollars lead with their sign ("$0.02")."""
    amount = decimal(float(value), digits)
    return "$" + amount if currency == "USD" else amount + " €"


def eur_text(value: Any) -> str:
    """A charge in euro as the interface writes amounts: "0,02 €", "< 0,01 €" for less than a cent."""
    valid = number(value)
    if valid is None:
        return tr(UNKNOWN)
    if 0 < valid < 0.005:
        return "< " + money_text(0.01)
    return money_text(float(valid))


def share_text(value: Any) -> str:
    """A share of the quota as the interface writes it: "0,4%", "12%", "< 0,1%" for a sliver."""
    valid = number(value)
    if valid is None:
        return tr(UNKNOWN)
    if valid == 0:
        return "0%"
    if valid < 0.05:
        return "< " + decimal(0.1, 1) + "%"
    return decimal(float(valid), 1 if valid < 10 else 0) + "%"


def quota_text(month: Any, eco: Any = None) -> str:
    """What a request, or a chat, took from Kira Cloud's quota: "0,4% della quota", with the
    share of Kira Eco's free use beside it when there is one."""
    month_valid, eco_valid = number(month), number(eco)
    parts = []
    if month_valid is not None and (month_valid > 0 or not eco_valid):
        parts.append(tr("{share} della quota", share=share_text(month_valid)))
    if eco_valid:
        parts.append(tr("{share} di Kira Eco", share=share_text(eco_valid)))
    return " · ".join(parts) if parts else tr(UNKNOWN)


def price_unavailable() -> str:
    return tr("Prezzo del modello non disponibile. Impossibile verificare il budget in USD.")


def team_charge(value: Any, billing: str, data: dict[str, Any], *, with_mode: bool = True,
                eur_per_usd: float = 0.0, saving: bool = False) -> str:
    """Never advertise a zero-cost Team when a model has no published price."""
    prefix = "-" if saving else ""
    if data.get("backend") == "openai_api":
        if openai_api_pricing(str(data.get("model") or "")) is None or number(value) is None:
            return tr(UNKNOWN)
        cost = {"backend": "openai_api", "total_cost_usd": value, "billing_mode": "api"}
        return prefix + charge_text(cost, with_mode=with_mode, eur_per_usd=eur_per_usd)
    return prefix + usd_text(value, billing, with_mode=with_mode)


def _session_cost(thread: dict[str, Any], backend: str, model: str) -> dict[str, Any] | None:
    if number(thread.get("inputTokens")) is None:
        return None
    result = calculate_cost_telemetry(
        {
            "input_tokens": thread.get("inputTokens"),
            "cached_input_tokens": thread.get("cachedInputTokens", 0),
            "output_tokens": thread.get("outputTokens", 0),
            "total_tokens": thread.get("totalTokens"),
            "charged_usd": thread.get("budgetUsd", thread.get("chargedUsd")),
            "charged_eur": thread.get("chargedEur"),
            "quota_month_pct": thread.get("quotaMonthPct"),
            "quota_eco_pct": thread.get("quotaEcoPct"),
        },
        backend=backend,
        model=model,
    )
    if thread.get("priceUnavailable") is True:
        result["price_unavailable"] = True
    return result


def _priced(cost: dict[str, Any]) -> bool:
    if cost.get("price_unavailable"):
        return False
    return cost.get("backend") != "openai_api" or cost.get("family") != "unknown"


def charge_text(cost: dict[str, Any], *, with_mode: bool = True, eur_per_usd: float = 0.0) -> str:
    """What a request cost: the share of Kira Cloud's quota for an account counted by quota,
    the euro charge Kira Cloud reports, otherwise the dollar figure."""
    if cost.get("quota_month_pct") is not None or cost.get("quota_eco_pct") is not None:
        return quota_text(cost.get("quota_month_pct"), cost.get("quota_eco_pct"))
    if cost.get("charged_eur") is not None:
        return eur_text(cost["charged_eur"])
    if not _priced(cost):
        return tr(UNKNOWN)
    amount = usd_text(cost["total_cost_usd"], cost["billing_mode"], with_mode=with_mode)
    if cost.get("backend") == "openai_api":
        amount = "≈ " + amount
        if 0 < eur_per_usd < 100:
            converted = "≈ " + eur_text(cost["total_cost_usd"] * eur_per_usd)
            return amount + " · " + converted if with_mode else converted
    return amount


def compact_tokens(value: Any) -> str:
    valid = number(value)
    if valid is None:
        return tr(UNKNOWN)
    n = int(valid)
    if n >= 1_000_000:
        val = n / 1_000_000.0
        return f"{decimal(val, 1 if val % 1 else 0)}M"
    if n >= 1_000:
        val = n / 1_000.0
        return f"{decimal(val, 1 if n < 100_000 and (n % 1000 >= 100) else 0)}k"
    return str(n)


def duration_ms_text(value: Any) -> str:
    valid = number(value)
    if valid is None:
        return tr(UNKNOWN)
    ms = int(valid)
    if ms < 1000:
        return f"{count(ms)} ms"
    secs = ms / 1000.0
    return f"{count(ms)} ms ({decimal(secs, 1)} s)"


def present_context_gauge(
    usage: dict[str, Any],
    context: dict[str, Any] | None = None,
    backend: str = "",
    model: str = "",
    draft_text: str = "",
    transcript_tokens: int = 0,
    catalog_window: int = 0,
    eur_per_usd: float = 0.0,
) -> dict[str, Any]:
    """Return real-time Context Window fill percentage, cost badge, and caching summary for the composer bar."""
    u = mapping(usage)
    ctx = mapping(context)
    gauge = estimate_context_gauge(
        u,
        ctx,
        backend=backend,
        model=model,
        draft_text=draft_text,
        transcript_tokens=transcript_tokens,
        catalog_window=catalog_window if catalog_window > 0 else None,
    )
    cost = calculate_cost_telemetry(u, backend=gauge["backend"], model=gauge["model"])
    thread = mapping(u.get("thread_total"))
    session_total_tokens = number(thread.get("totalTokens"))
    if session_total_tokens is None:
        session_total_tokens = number(u.get("total_tokens"))
    session_cost = _session_cost(thread, gauge["backend"], gauge["model"])
    active_cost = session_cost if (session_cost and session_cost["measured"]) else cost

    pct_str = f"{decimal(gauge['fill_percent'], 0 if gauge['fill_percent'] >= 10 else 1)}%"
    used_compact = compact_tokens(gauge["used_tokens"])
    cap_compact = compact_tokens(gauge["capacity_tokens"])
    if session_total_tokens is not None and session_total_tokens > 0:
        consumed_compact = compact_tokens(session_total_tokens)
        if int(session_total_tokens) != int(gauge["used_tokens"]):
            full_label = f"{consumed_compact} tok · {used_compact} / {cap_compact} · {pct_str}"
        else:
            full_label = f"{used_compact} / {cap_compact} · {pct_str}"
        short_label = f"{consumed_compact} · {pct_str}"
    else:
        full_label = f"{used_compact} / {cap_compact} · {pct_str}"
        short_label = f"{used_compact} · {pct_str}" if (gauge["used_tokens"] > 0 and u) else pct_str

    cost_badge = (charge_text(active_cost, with_mode=False, eur_per_usd=eur_per_usd)
                  if active_cost["measured"] and _priced(active_cost) else "")
    quota_measured = active_cost["measured"] and (active_cost.get("quota_month_pct") is not None
                                                  or active_cost.get("quota_eco_pct") is not None)
    cache_pct = active_cost["cache_hit_percent"]
    cache_badge = f"Cache {decimal(cache_pct, 0)}%" if active_cost["measured"] and cache_pct > 0 else ""

    lines: list[str] = [
        tr(
            "Finestra di contesto: {used} / {capacity} token ({percent}%)",
            used=count(gauge["used_tokens"]),
            capacity=count(gauge["capacity_tokens"]),
            percent=decimal(gauge["fill_percent"], 1),
        )
    ]
    if session_total_tokens is not None and session_total_tokens > 0:
        in_total = thread.get("inputTokens", u.get("input_tokens"))
        out_total = thread.get("outputTokens", u.get("output_tokens"))
        lines.append(
            f"{tr('Totale della sessione del provider')}: {count(session_total_tokens)} "
            f"({tr('Token in ingresso')}: {count(in_total)} · {tr('Token in uscita')}: {count(out_total)})"
        )
    if gauge["draft_tokens"] > 0:
        lines.append(tr("Bozza in scrittura: +{tokens} token stimati", tokens=count(gauge["draft_tokens"])))
    if cost["measured"]:
        lines.append(
            tr(
                "Costo ultimo turno: {cost}",
                cost=charge_text(cost, eur_per_usd=eur_per_usd),
            )
        )
        if session_cost and session_cost["measured"]:
            lines.append(
                f"{tr('Totale cumulativo sessione')}: {charge_text(session_cost, eur_per_usd=eur_per_usd)}"
            )
        if _priced(active_cost) and (active_cost.get("cached_input_tokens") or 0) > 0:
            lines.append(
                tr(
                    "Prompt Caching: {hit}% in cache · risparmio {saved}",
                    hit=decimal(cache_pct, 1),
                    saved=usd_text(active_cost["cache_savings_usd"], active_cost["billing_mode"], with_mode=False),
                )
            )
    return {
        **gauge,
        "session_total_tokens": int(session_total_tokens) if session_total_tokens is not None else 0,
        "label": full_label,
        "short_label": short_label,
        "cost_badge": cost_badge,
        # "quota" when the badge is a share of Kira Cloud's quota rather than an amount.
        "cost_kind": "quota" if quota_measured else "amount" if cost_badge else "",
        # "api" when the cost is a real charge or list price; "subscription" and "local" are estimates.
        "billing_mode": active_cost["billing_mode"] if active_cost["measured"] else "",
        "cache_badge": cache_badge,
        "tooltip": "\n".join(lines),
    }


def present_telemetry(
    usage: dict[str, Any],
    context: dict[str, Any] | None = None,
    backend: str = "",
    model: str = "",
    token_budget: int = 0,
    cost_budget_usd: float = 0.0,
    team_telemetry: dict[str, Any] | None = None,
    eur_per_usd: float = 0.0,
) -> dict[str, Any]:
    """Build detailed Cost Telemetry, Prompt Caching savings, Token Budget, and Team Waterfall summary."""
    u = mapping(usage)
    ctx = mapping(context)
    resolved_backend = str(u.get("source") or backend or ctx.get("backend") or "codex")
    resolved_model = str(u.get("model") or model or ctx.get("model") or "")
    cost = calculate_cost_telemetry(u, backend=resolved_backend, model=resolved_model)
    billing_mode = cost["billing_mode"]

    thread = mapping(u.get("thread_total"))
    session_cost = _session_cost(thread, resolved_backend, resolved_model)

    mode_label = (
        tr("Locale · costo zero")
        if billing_mode == "local"
        else tr("Piano / Web · stima equivalente API")
        if billing_mode == "subscription"
        else tr("Tariffa API per token")
    )
    cost_rows = [
        row(tr("Modalità di calcolo"), mode_label),
        row(
            tr("Costo ultimo turno / richiesta"),
            charge_text(cost, eur_per_usd=eur_per_usd) if cost["measured"] else tr(UNKNOWN),
        ),
        row(
            tr("Ingresso non in cache"),
            usd_text(cost["input_cost_usd"], billing_mode, with_mode=False) if cost["measured"] else tr(UNKNOWN),
        ),
        row(
            tr("Ingresso letto da cache"),
            usd_text(cost["cached_input_cost_usd"], billing_mode, with_mode=False) if cost["measured"] else tr(UNKNOWN),
        ),
        row(
            tr("Generazione in uscita"),
            usd_text(cost["output_cost_usd"], billing_mode, with_mode=False) if cost["measured"] else tr(UNKNOWN),
        ),
    ]
    if session_cost and session_cost["measured"]:
        cost_rows.append(
            row(
                tr("Totale cumulativo sessione"),
                charge_text(session_cost, eur_per_usd=eur_per_usd),
            )
        )

    if not _priced(cost):
        cost_rows = [cost_rows[0], row(tr("Costo ultimo turno / richiesta"), tr(UNKNOWN))]

    cache_hit_str = f"{decimal(cost['cache_hit_percent'], 1)} %" if cost["measured"] else tr(UNKNOWN)
    savings_str = (
        f"-{usd_text(cost['cache_savings_usd'], billing_mode, with_mode=False)} ({decimal(cost['cache_savings_percent'], 1)} %)"
        if cost["measured"]
        else tr(UNKNOWN)
    )
    caching_rows = [
        row(tr("Efficienza Prompt Caching (Hit Rate)"), cache_hit_str),
        row(tr("Token serviti dalla cache"), count(cost["cached_input_tokens"])),
        row(tr("Token non in cache"), count(cost["uncached_input_tokens"])),
        row(
            tr("Costo teorico senza cache"),
            usd_text(cost["baseline_cost_usd"], billing_mode, with_mode=False) if cost["measured"] else tr(UNKNOWN),
        ),
        row(tr("Risparmio netto Prompt Caching"), savings_str),
    ]
    if session_cost and session_cost["measured"] and _priced(session_cost):
        caching_rows.append(
            row(
                tr("Risparmio cumulativo nella sessione"),
                f"-{usd_text(session_cost['cache_savings_usd'], billing_mode, with_mode=False)}",
            )
        )

    if not _priced(cost):
        caching_rows = caching_rows[:3]

    active_tokens = (
        int(session_cost["total_tokens"] or 0)
        if session_cost and session_cost["measured"]
        else int(cost["total_tokens"] or 0)
    )
    active_usd = (
        (float(session_cost["total_cost_usd"] or 0.0) if _priced(session_cost) else 0.0)
        if session_cost and session_cost["measured"]
        else float(cost["total_cost_usd"] or 0.0)
    )
    budget = evaluate_budget(
        active_tokens,
        active_usd,
        token_budget=token_budget,
        cost_budget_usd=cost_budget_usd,
    )
    budget_status = (
        tr("Budget superato")
        if budget["exceeded"]
        else tr("Vicino alla soglia di budget")
        if budget["warning"]
        else tr("Entro il budget fissato")
        if budget["active"]
        else tr("Nessun limite attivo (illimitato)")
    )
    budget_rows = [
        row(tr("Stato del budget"), budget_status),
        row(
            tr("Budget token"),
            f"{count(budget['tokens_used'])} / {count(budget['token_budget'])} ({decimal(budget['token_percent'], 1)} %)"
            if budget["token_budget"] > 0
            else tr("Illimitato"),
        ),
        row(
            tr("Budget costo"),
            f"{usd_text(budget['cost_used_usd'], billing_mode, with_mode=False)} / {usd_text(budget['cost_budget_usd'], billing_mode, with_mode=False)} ({decimal(budget['cost_percent'], 1)} %)"
            if budget["cost_budget_usd"] > 0
            else tr("Illimitato"),
        ),
    ]

    if not _priced(session_cost or cost) and budget["cost_budget_usd"] > 0:
        budget_rows[0] = row(tr("Stato del budget"), tr(UNKNOWN))
        budget_rows[-1] = row(tr("Budget costo"), tr(UNKNOWN))

    team_data = mapping(team_telemetry)
    team_spans = []
    team_billing = str(team_data.get("billing_mode") or billing_mode)
    team_total = team_charge(team_data.get("total_cost_usd", 0.0), team_billing, team_data, eur_per_usd=eur_per_usd)
    for span in (team_data.get("spans") or [])[:32] if isinstance(team_data.get("spans"), list) else []:
        s = mapping(span)
        team_spans.append({
            "run_id": str(s.get("run_id") or ""),
            "round_index": int(s.get("round_index") or 0),
            "member_name": label(s.get("member_name") or s.get("member_id"), "Agente"),
            "title": label(s.get("title"), "Incarico"),
            "state": str(s.get("state") or "completed"),
            "duration_label": duration_ms_text(s.get("duration_ms", 0)),
            "tokens_label": f"{count(s.get('total_tokens', 0))} tok",
            "cost_label": team_charge(s.get("cost_usd", 0.0), team_billing, team_data, with_mode=False, eur_per_usd=eur_per_usd),
            "cache_label": f"{decimal(float(s.get('cache_hit_percent') or 0.0), 0)}% cache",
            "start_pct": float(s.get("start_pct") or 0.0),
            "width_pct": float(s.get("width_pct") or 6.0),
            "tool_calls_count": int(s.get("tool_calls_count") or 0),
        })

    team_summary_rows = [
        row(tr("Totale cumulativo sessione"), team_total),
        row(tr("Efficienza Prompt Caching (Hit Rate)"), f"{decimal(float(team_data.get('cache_hit_percent') or 0.0), 1)} %"),
    ]
    team_trace_obj = {
        "available": bool(team_spans),
        "title": tr("Telemetria e Timeline"),
        "note": tr("Importi comunicati dal provider, con stime da listino quando mancano."),
        "wall_duration_label": duration_ms_text(team_data.get("wall_duration_ms", 0)),
        "total_tokens_label": count(team_data.get("total_tokens", 0)),
        "total_cost_label": team_total,
        "summary_rows": team_summary_rows,
        "spans": team_spans,
    }
    return {
        "cost_card": {
            "title": tr("Telemetria dei costi al centesimo"),
            "note": (tr("Stima dei token a tariffa standard, escluse imposte e funzioni a pagamento come la ricerca web.")
                     if resolved_backend == "openai_api"
                     else tr("Importi comunicati dal provider, con stime da listino quando mancano.")),
            "rows": cost_rows,
        },
        "caching_card": {
            "title": tr("Statistiche Prompt Caching"),
            "note": tr("Il Prompt Caching riduce fino al 90% il costo dei token di contesto riutilizzati con Anthropic, DeepSeek e OpenAI."),
            "hit_percent": cost["cache_hit_percent"] if cost["measured"] else 0.0,
            "hit_rate_pct": cost["cache_hit_percent"] if cost["measured"] else 0.0,
            "measured": cost["measured"],
            "rows": caching_rows,
        },
        "budget_card": {
            "title": tr("Token e Cost Budgeting"),
            "note": tr("Soglie della chat e dei nuovi Team. Alla soglia si fermano i prossimi avvii automatici e i nuovi cicli del Team. I messaggi manuali e il lavoro già avviato possono superarla."),
            "active": budget["active"],
            "exceeded": budget["exceeded"],
            "warning": budget["warning"],
            "max_percent": budget["max_percent"],
            "level": budget["level"],
            "rows": budget_rows,
        },
        "team_trace": team_trace_obj,
        "team_timeline": team_trace_obj,
    }


class MetricsPresenter(QObject):
    @Slot("QVariantMap", "QVariantMap", result="QVariantMap")
    @Slot("QVariantMap", "QVariantMap", "QVariantMap", result="QVariantMap")
    def present(self, usage: dict[str, Any], resources: dict[str, Any],
                context: dict[str, Any] | None = None) -> dict[str, Any]:
        return present_metrics(usage, resources, context)

    @Slot("QVariantMap", "QVariantMap", str, str, int, float, "QVariantMap", result="QVariantMap")
    @Slot("QVariantMap", "QVariantMap", str, str, int, float, "QVariantMap", float, result="QVariantMap")
    def presentTelemetry(
        self,
        usage: dict[str, Any],
        context: dict[str, Any],
        backend: str,
        model: str,
        token_budget: int,
        cost_budget_usd: float,
        team_telemetry: dict[str, Any],
        eur_per_usd: float = 0.0,
    ) -> dict[str, Any]:
        return present_telemetry(
            usage,
            context,
            backend=backend,
            model=model,
            token_budget=token_budget,
            cost_budget_usd=cost_budget_usd,
            team_telemetry=team_telemetry,
            eur_per_usd=eur_per_usd,
        )

    @Slot("QVariantMap", "QVariantMap", str, str, str, int, int, result="QVariantMap")
    @Slot("QVariantMap", "QVariantMap", str, str, str, int, int, float, result="QVariantMap")
    def contextGauge(
        self,
        usage: dict[str, Any],
        context: dict[str, Any],
        backend: str,
        model: str,
        draft_text: str,
        transcript_tokens: int,
        catalog_window: int,
        eur_per_usd: float = 0.0,
    ) -> dict[str, Any]:
        return present_context_gauge(
            usage,
            context,
            backend=backend,
            model=model,
            draft_text=draft_text,
            transcript_tokens=transcript_tokens,
            catalog_window=catalog_window,
            eur_per_usd=eur_per_usd,
        )

