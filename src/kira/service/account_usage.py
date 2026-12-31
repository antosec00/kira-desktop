"""Read-only provider allowance snapshots and attributed local usage records."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
from typing import TYPE_CHECKING, Any

from kira.domain.account_usage import normalize_claude_plan, unavailable_claude_usage
from kira.domain.contracts import Json, KiraError
from kira.service.storage import now

if TYPE_CHECKING:
    from kira.service.server import Service

MAX_EVENTS = 10_000
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cached_input_tokens", "total_tokens")


def _iso_seconds(value: str) -> int | None:
    """Epoch seconds of an ISO-8601 UTC timestamp, or None when it is absent or malformed."""
    from datetime import datetime
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()) if value else None
    except ValueError:
        return None


class AccountUsage:
    def __init__(self, service: Service):
        self.service = service
        self._codex_lock = asyncio.Lock()

    def local(self, backend: str, account_id: str | None, observed_at: str) -> Json:
        since = (datetime.fromisoformat(observed_at) - timedelta(days=7)).isoformat()
        # Unbound legacy runs are attributable only while their session has never
        # changed provider/account. Missing evidence must not follow today's account.
        selection = """FROM runs r JOIN sessions s ON s.id=r.session_id
            LEFT JOIN run_provider_bindings b ON b.run_id=r.id
            WHERE r.created_at>=? AND r.created_at<=? AND COALESCE(b.backend,s.backend)=?
            AND (b.run_id IS NOT NULL OR NOT EXISTS
                (SELECT 1 FROM session_provider_generations g WHERE g.session_id=s.id AND g.generation>0))"""
        args: tuple[object, ...] = (since, observed_at, backend)
        if backend == "openai_chatgpt":
            selection += " AND json_extract(COALESCE(b.settings,s.settings),'$.openai_account_id')=?"
            args += (account_id,)
        store = self.service.store
        runs = store.db.execute("SELECT count(*) " + selection, args).fetchone()[0]
        rows = store.all("WITH selected AS (SELECT r.id,r.created_at " + selection + ") "
            "SELECT e.run_id,e.seq,e.payload FROM events e JOIN selected r ON r.id=e.run_id "
            "WHERE e.type='usage' ORDER BY r.created_at DESC,r.id DESC,e.seq DESC LIMIT ?",
            (*args, MAX_EVENTS + 1))
        measured: dict[tuple[str, int | str], Json] = {}
        maintenance_requests = 0
        rejected = False
        for row in rows[:MAX_EVENTS]:
            payload = row["payload"]
            if payload.get("scope") == "account":
                continue  # Plan-limit notices describe the account, not a request.
            round_ = payload.get("round")
            if payload.get("source") == backend and payload.get("scope") == "context_compaction":
                identity = payload.get("measurement_id")
                if isinstance(identity, str) and 1 <= len(identity) <= 128:
                    key = (row["run_id"], identity)
                    if key not in measured:
                        measured[key] = payload
                        maintenance_requests += 1
                    continue
            if (payload.get("source") != backend or type(round_) is not int
                    or not 0 <= round_ <= 1_000_000):
                rejected = True
                continue
            measured.setdefault((row["run_id"], round_), payload)
        for m_key, item in list(measured.items()):
            in_tok = item.get("input_tokens")
            out_tok = item.get("output_tokens")
            if ("total_tokens" not in item
                    and type(in_tok) is int and 0 <= in_tok < 2**52
                    and type(out_tok) is int and 0 <= out_tok < 2**52):
                normalized = dict(item)
                normalized["total_tokens"] = in_tok + out_tok
                if "cached_input_tokens" not in normalized:
                    normalized["cached_input_tokens"] = 0
                measured[m_key] = normalized
        coverage = {field: sum(type(item.get(field)) is int and 0 <= item[field] < 2**53
                              for item in measured.values()) for field in TOKEN_FIELDS}
        totals = {field: sum(item[field] for item in measured.values())
                  if measured and coverage[field] == len(measured) else None for field in TOKEN_FIELDS}
        measured_runs = len({identity for identity, _ in measured})
        manual_requests = 0
        manual_truncated = False
        if backend == "openai_api" or (backend == "openai_chatgpt" and account_id):
            if backend == "openai_api":
                # As for ordinary API turns, this is local usage across keys. A
                # later provider switch must not reattribute a manual compaction.
                operations = store.db.execute(
                    "SELECT o.result FROM direct_context_operations o JOIN sessions s ON s.id=o.session_id "
                    "LEFT JOIN session_provider_generations g ON g.session_id=o.session_id AND g.generation=o.generation "
                    "WHERE COALESCE(g.backend,s.backend)=? AND o.created_at>=? AND o.created_at<=? "
                    "ORDER BY o.created_at DESC LIMIT ?", (backend, since, observed_at, MAX_EVENTS + 1)).fetchall()
            else:
                operations = store.db.execute("SELECT result FROM direct_context_operations WHERE account_id=? "
                    "AND created_at>=? AND created_at<=? ORDER BY created_at DESC LIMIT ?",
                    (account_id, since, observed_at, MAX_EVENTS + 1)).fetchall()
            manual_truncated = len(operations) > MAX_EVENTS
            rejected |= manual_truncated
            for operation in operations[:MAX_EVENTS]:
                usage = json.loads(operation[0]).get("usage", {})
                count = usage.get("requests", 0)
                if type(count) is not int or count <= 0:
                    continue
                manual_requests += count
                for field in TOKEN_FIELDS:
                    value = usage.get(field)
                    covered = usage.get("field_coverage", {}).get(field, count if type(value) is int else 0)
                    if type(covered) is int and 0 <= covered <= count:
                        coverage[field] += covered
                    if type(value) is int and 0 <= value < 2**63:
                        if totals[field] is None and not measured and manual_requests == count:
                            totals[field] = value
                        else:
                            previous = totals[field]
                            if previous is not None:
                                totals[field] = previous + value
                    else:
                        totals[field] = None
        complete = (bool(measured or manual_requests) and measured_runs == runs and not rejected and len(rows) <= MAX_EVENTS
                    and all(coverage[field] == len(measured) + manual_requests for field in ("input_tokens", "output_tokens", "total_tokens")))
        return {"period_days": 7, "since": since, "until": observed_at,
                "runs": runs, "runs_with_usage": measured_runs, "requests": len(measured) + manual_requests,
                "context_compaction_requests": maintenance_requests + manual_requests,
                **totals, "coverage": "complete" if complete else "partial" if measured or manual_requests else "none",
                "field_coverage": coverage, "truncated": len(rows) > MAX_EVENTS or manual_truncated,
                "scope": "kira_recorded", "is_plan_allowance": False}

    async def read(self, backend: str, account_id: str | None) -> Json:
        if backend == "codex":
            async with self._codex_lock:
                if self.service._closing or self.service.stopping.is_set() or self.service._settings_changing:
                    raise KiraError("BUSY", "Provider settings or service state are changing")
                provider = self.service._control_backends.get("codex")
                if provider is None:
                    provider = self.service._backend("codex")
                    self.service._control_backends["codex"] = provider
                read = getattr(provider, "account_usage", None)
                if read is None:
                    return self.unavailable(backend, "unsupported")
                try:
                    result = await asyncio.wait_for(read(), timeout=20)
                except Exception:
                    return self.unavailable(backend, "unavailable")
                if self.service._settings_changing or self.service._control_backends.get("codex") is not provider:
                    return self.unavailable(backend, "unavailable")
                return dict(self.service.redactor.clean(result))
        observed_at = now()
        if backend == "claude_code":
            return {**self.claude_plan(), "local_usage": self.local(backend, None, observed_at)}
        if backend == "google_cloud":
            g_status = self.service.google_accounts.auth.status()
            accounts = g_status.get("accounts", [])
            active_id = g_status.get("active_account_id")
            found = next((item for item in accounts if item.get("id") == active_id), accounts[0] if accounts else None)
            label_text = (
                f"{found.get('email') or found.get('label') or 'Google Cloud'} ({len(accounts)} account)"
                if found and len(accounts) > 1
                else (found.get("email") or found.get("label") or "Google Cloud")
                if found
                else "Google Cloud"
            )
            account: Json = {
                "type": "google_cloud",
                "label": label_text,
                "plan_type": found.get("project_id") if found else None,
                "connected": bool(g_status.get("connected")),
            }
            return {
                "available": True,
                "source": backend,
                "scope": "kira_recorded",
                "observed_at": observed_at,
                "account": account,
                "limits": [],
                "reason": "not_exposed",
                "local_usage": self.local(backend, None, observed_at),
            }
        if backend == "deepseek_account":
            d_status = self.service.deepseek_accounts.auth.status()
            account = {
                "type": "deepseek_account",
                "label": d_status.get("label") or "DeepSeek",
                "plan_type": "API",
                "connected": bool(d_status.get("connected")),
            }
            return {
                "available": True,
                "source": backend,
                "scope": "kira_recorded",
                "observed_at": observed_at,
                "account": account,
                "limits": [],
                "reason": "not_exposed",
                "local_usage": self.local(backend, None, observed_at),
            }
        if backend == "openai_api":
            status = self.service.openai_api_accounts.auth.status()
            return {
                "available": True, "source": backend, "scope": "kira_recorded", "observed_at": observed_at,
                "account": {"type": backend, "label": "OpenAI API", "plan_type": "API",
                            "connected": bool(status.get("configured"))},
                "limits": [], "reason": "not_exposed", "local_usage": self.local(backend, None, observed_at),
            }
        if backend == "openrouter":
            or_status = self.service.openrouter_accounts.auth.status()
            raw_key_info = or_status.get("key_info")
            key_info: Json = raw_key_info if isinstance(raw_key_info, dict) else {}
            plan_type = "Free tier" if key_info.get("is_free_tier") else "API"
            account = {
                "type": "openrouter",
                "label": key_info.get("label") or or_status.get("label") or "OpenRouter",
                "plan_type": plan_type,
                "connected": bool(or_status.get("connected")),
            }
            return {
                "available": True,
                "source": backend,
                "scope": "kira_recorded",
                "observed_at": observed_at,
                "account": account,
                "limits": [],
                "reason": "not_exposed",
                "local_usage": self.local(backend, None, observed_at),
            }
        if backend == "kira_cloud":
            auth = self.service.kira_cloud_accounts.auth
            try:
                status = await auth.refresh()
            except Exception:
                status = auth.status()
            connected = bool(status.get("connected"))
            email = str(status.get("email") or "")
            name = str(status.get("name") or "")
            plan_label = str(status.get("plan_label") or "") or "Kira Cloud"
            account = {
                "type": "kira_cloud",
                "email": email,
                "label": f"{name} ({email})" if name and email else (email or "Kira Cloud"),
                "plan_type": plan_label,
                "connected": connected,
            }
            if not connected or status.get("payment_required") is True:
                return {
                    "available": False,
                    "source": backend,
                    "scope": "provider_account",
                    "observed_at": observed_at,
                    "account": account,
                    "limits": [],
                    "reason": "payment_required" if connected else "not_connected",
                    "local_usage": self.local(backend, None, observed_at),
                }
            quota = status.get("quota")
            if isinstance(quota, dict):
                # Counted by quota: the month and today's Kira Eco, in percent, never an amount.
                month, eco = quota.get("month") or {}, quota.get("eco") or {}

                def share(part: Json, kind: str, reset: str) -> Json:
                    used = max(0.0, min(100.0, float(part.get("used_pct") or 0.0)))
                    return {"kind": kind, "used_percent": round(used, 1), "remaining_percent": round(100.0 - used, 1),
                            "resets_at": _iso_seconds(reset),
                            **({"status": "rejected"} if part.get("exhausted") is True else {})}

                return {
                    "available": True,
                    "source": backend,
                    "scope": "provider_account",
                    "observed_at": observed_at,
                    "account": account,
                    "quota": True,
                    "limits": [{
                        "id": "kira_cloud_quota",
                        "name": "Kira Cloud",
                        "plan_type": plan_label,
                        "status": "allowed",
                        "credits": {},
                        "windows": [share(month, "kira_quota_month", str(month.get("renews_at") or "")),
                                    share(eco, "kira_quota_eco", str(eco.get("resets_at") or ""))],
                    }],
                    "local_usage": self.local(backend, None, observed_at),
                }
            # Amounts travel as numbers: the interface writes them in its own language.
            currency = "USD" if status.get("currency") == "USD" else "EUR"

            def window(kind: str, limit: Any, remaining: Any, reset: str) -> Json:
                total = float(limit or 0.0)
                left = max(0.0, min(total, float(remaining or 0.0)))
                percent = int(round(left / total * 100.0)) if total > 0 else 0
                return {
                    "kind": kind,
                    "used_percent": 100 - percent if total > 0 else 0,
                    "remaining_percent": percent,
                    "amount_remaining": round(left, 2),
                    "amount_limit": round(total, 2),
                    "currency": currency,
                    "resets_at": _iso_seconds(reset),
                }

            windows: list[Json] = []
            if float(status.get("monthly_limit") or 0.0) > 0:
                windows.append(window("kira_monthly_credit", status.get("monthly_limit"),
                                      status.get("monthly_remaining"),
                                      str(status.get("monthly_period_ends_at") or "")))
            if float(status.get("credits_limit") or 0.0) > 0:
                windows.append(window("kira_extra_credit", status.get("credits_limit"),
                                      status.get("credits_remaining"), ""))
            total_remaining = float(status.get("total_remaining") or 0.0)
            group: Json = {
                "id": "kira_cloud_credit",
                "name": "Kira Cloud",
                "plan_type": plan_label,
                "status": "allowed" if total_remaining > 0 else "allowed_warning",
                "credits": {"has_credits": True, "unlimited": False,
                            "balance": f"{max(0.0, total_remaining):.2f}", "currency": currency},
                "windows": windows,
            }
            return {
                "available": True,
                "source": backend,
                "scope": "provider_account",
                "observed_at": observed_at,
                "account": account,
                "limits": [group],
                "local_usage": self.local(backend, None, observed_at),
            }
        account = {"type": "local", "label": "Ollama", "plan_type": None}
        if backend == "openai_chatgpt":
            status = await self.service.direct_accounts.status()
            selected = account_id or status.get("active_account_id")
            found = next((item for item in status.get("accounts", []) if item.get("id") == selected), None)
            if found is None:
                return {**self.unavailable(backend, "not_connected"), "account": {"id": selected}}
            account = {key: found.get(key) for key in ("id", "label", "connected", "plan_enabled")}
            account.update(type="chatgpt", plan_type=None)
            account_id = found["id"]
        return {"available": True, "source": backend, "scope": "kira_recorded", "observed_at": observed_at,
                "account": account, "limits": [], "reason": "not_exposed" if backend == "openai_chatgpt" else "not_applicable",
                "local_usage": self.local(backend, account_id, observed_at)}

    def claude_plan(self) -> Json:
        """The latest plan-limit notice Claude Code emitted during a Kira run.

        Claude Code derives it from its own API responses; Kira records it as an
        account-scoped usage event and reads it back here. No provider call, no
        credential access and no account identity are involved.
        """
        rows = self.service.store.all(
            "SELECT payload, timestamp FROM events WHERE type='usage' "
            "AND json_extract(payload,'$.source')='claude_code' "
            "AND json_extract(payload,'$.measurement')='plan_limits' "
            "ORDER BY timestamp DESC, seq DESC LIMIT 1")
        if not rows:
            return unavailable_claude_usage("no_observation")
        return normalize_claude_plan(rows[0]["payload"], rows[0]["timestamp"])

    @staticmethod
    def unavailable(backend: str, reason: str) -> Json:
        return {"available": False, "source": backend, "scope": "provider_account",
                "observed_at": datetime.now(UTC).isoformat(), "account": {}, "limits": [], "reason": reason}
