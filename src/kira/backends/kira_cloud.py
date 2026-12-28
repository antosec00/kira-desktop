"""Kira Cloud backend: the models included with a Kira account.

Kira Desktop talks to two Kira services only:

- the account portal, for sign-in, plan and balance;
- the Kira Cloud gateway, for the model catalog and chat completions.

The desktop holds a single credential, the Kira Desktop token issued by the portal
after a browser sign-in. Plan limits, credit and billing are decided by the service;
this module never computes or reports costs on the user's behalf.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import json
import os
import re
import stat
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import urlparse

import httpx

from kira import __version__
from kira.backends.ollama import (
    CAPABILITIES,
    DISCOVERY_TIMEOUT,
    MAX_DISCOVERY_BYTES,
    OllamaBackend,
    StreamError,
    _json_size,
    _model_name,
)
from kira.backends.reasoning_levels import OFF_VALUES, nearest_effort, ordered_efforts
from kira.domain import voice
from kira.domain.audio_files import MAX_AUDIO_BYTES, audio_type
from kira.domain.catalog_pages import MAX_CLOUD_MODELS
from kira.domain.contracts import Json, KiraError, RunContext
from kira.domain.image_edit import TOOLS, available_tools
from kira.domain.pricing import ModelPricing, register_dynamic_model_pricing
from kira.domain.request_layout import (
    clock,
    counted_by_provider,
    estimate_request,
    mark_cache_breakpoints,
    message_cache_ttl,
)

if TYPE_CHECKING:
    from kira.service.server import Service

BACKEND = "kira_cloud"
DEFAULT_PORTAL_URL = "https://kiradesktop.com"
TRUSTED_DOMAIN = "kiradesktop.com"
#: Developer overrides. Only the Kira domain over HTTPS or a loopback address is accepted.
PORTAL_ENV = "KIRA_CLOUD_PORTAL_URL"
GATEWAY_ENV = "KIRA_CLOUD_GATEWAY_URL"
MAX_AUTH_BYTES = 65_536
PNG_DATA_URL = "data:image/png;base64,"
MAX_IMAGE_BASE64_CHARS = 12_000_000
DEFAULT_REQUEST_MAX_TOKENS = 16_384
# Cost bounds. The context window says what a model can read, not what a request should cost:
# with a 1M-token window an unbounded tool result is resent, and paid, at every step.
MAX_TOOL_RESULT_CHARS = 32_000
MAX_CONTEXT_CHARS = 180_000
RETRY_BACKOFF_DELAYS: tuple[float, ...] = (1.5, 3.5, 7.0)
DEFAULT_FIRST_TOKEN_TIMEOUT = 90.0
CATALOG_TTL = 120.0
BALANCE_REFRESH_INTERVAL = 20.0
_TOKEN_RE = re.compile(r"kira_usr_[0-9a-f]{20,96}")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
#: Service answers worth retrying after a short pause.
_RETRYABLE_CODES = frozenset({"overloaded", "rate_limited", "timeout", "too_many_concurrent"})

#: The monthly quota. An account the service counts by quota gets a ``quota`` object in its
#: configuration and percentages, never amounts: the budget behind them stays on the service.
QUOTA_VERSION = 1
ECO_MODEL = "kira-eco"
#: Sent with a Kira Eco request once the user agreed to go on with the month's quota after
#: today's free use of Kira Eco is over (until it starts again).
ECO_OVERFLOW_HEADER = "X-Kira-Eco-Overflow"
QUOTA_ERRORS = frozenset({"quota_exhausted", "eco_daily_exhausted", "quota_daily_protection"})
#: What one request took from the quota, and the totals after it, as headers and as fields of
#: the stream's final usage record.
QUOTA_HEADERS: tuple[tuple[str, str], ...] = (
    ("x-kira-quota-month-pct", "quota_month_pct"),
    ("x-kira-quota-eco-pct", "quota_eco_pct"),
    ("x-kira-quota-month-used-pct", "quota_month_used_pct"),
    ("x-kira-quota-eco-used-pct", "quota_eco_used_pct"),
)
USAGE_LEVELS = ("leggero", "medio", "alto", "molto_alto")

#: Image models. A picture arrives whole, in one stream record, after a wait that can last minutes.
IMAGE_TOOL = "kira_cloud.image_generation"
MAX_GENERATED_IMAGES = 4
MAX_GENERATED_IMAGE_BASE64_CHARS = 44_739_244  # 32 MiB of image bytes
MAX_IMAGE_STREAM_RECORD_BYTES = 48 * 1024 * 1024
MAX_IMAGE_STREAM_BYTES = 96 * 1024 * 1024
IMAGE_FIRST_TOKEN_TIMEOUT = 300.0
#: Reference pictures per request when the catalog states no limit of its own.
MAX_REFERENCE_IMAGES = 4
_GENERATED_DATA_URL = re.compile(r"data:(image/(?:png|jpe?g|webp|gif|svg\+xml));base64,")
_ASPECT_RATIOS = frozenset({"1:1", "1:2", "2:1", "1:3", "3:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
                            "9:16", "16:9", "9:21", "21:9"})
_ASPECT_RATIO = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{1,2})(?![:.,]?\d)")
#: Voice models. One request reads one message aloud; the answer is a whole audio file.
AUDIO_TOOL = "kira_cloud.audio_generation"
#: The service waits up to its own audio timeout (150-300 s by model), plus up to 45 s on a free lane.
AUDIO_READ_TIMEOUT = 400.0
ESTIMATE_TIMEOUT = 15.0
#: What this app can show. The service offers image and voice models only to apps that declare them,
#: and counts by quota (the `quota` object, `usage.quota`) only for apps that declare `quota`.
FEATURES = "image-output, audio-output, quota"
LANGUAGES = frozenset({"it", "en"})

KIRA_CLOUD_CAPABILITIES: Json = {
    **CAPABILITIES,
    "tools": True,
    "images": True,
    "context_controls": True,
}


class KiraCloudAuthError(StreamError):
    """The Kira account is not connected or its session is no longer valid."""


class KiraCloudContextOverflow(StreamError):
    """The service rejected the request because the conversation exceeds the model context."""

    context_overflow = True


class KiraCloudHTTPError(httpx.HTTPStatusError):
    """A service rejection carrying the user-facing message chosen by Kira Cloud."""

    def __init__(self, response: httpx.Response, code: str, message: str, extra: Json | None = None) -> None:
        super().__init__(
            f"Kira Cloud HTTP {response.status_code}",
            request=response.request,
            response=response,
        )
        self.code = code
        self.safe_detail = message
        #: For the quota's refusals: when the quota renews, when Kira Eco starts again.
        self.extra: Json = dict(extra or {})

    def outcome(self) -> Json:
        """What the run's outcome records of this refusal: its code and the quota's details."""
        return {"error_code": self.code, "provider": BACKEND, **self.extra}


class _FirstTokenStall(StreamError):
    """No content arrived within the first-token deadline."""


def _is_loopback(url: str) -> bool:
    return (urlparse(url).hostname or "").lower() in _LOOPBACK_HOSTS


def _trusted_url(url: str, *, allow_loopback: bool) -> str:
    """Return ``url`` without a trailing slash when Kira may send credentials to it."""
    cleaned = url.strip()
    parts = urlparse(cleaned)
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        return ""
    if parts.scheme == "https" and (host == TRUSTED_DOMAIN or host.endswith("." + TRUSTED_DOMAIN)):
        return cleaned.rstrip("/")
    if allow_loopback and parts.scheme in {"http", "https"} and host in _LOOPBACK_HOSTS:
        return cleaned.rstrip("/")
    return ""


def portal_url() -> str:
    """The account portal: the official site unless a developer override is set."""
    override = os.environ.get(PORTAL_ENV, "")
    return (_trusted_url(override, allow_loopback=True) if override else "") or DEFAULT_PORTAL_URL


def _portal_page(url: str) -> str:
    """A page Kira may open in the browser: on the contacted portal or on the official site."""
    base = portal_url()
    if url.startswith(base + "/"):
        return url
    return url if _trusted_url(url.split("?", 1)[0], allow_loopback=False) else ""


def _mapping(value: Any) -> Json:
    return value if isinstance(value, dict) else {}


def _amount(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return round(float(value), 4) if value == value and abs(value) < 1e9 else 0.0


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _service_error(response: httpx.Response, body: bytes) -> tuple[str, str, Json]:
    """Extract Kira Cloud's stable error code, its user-facing message and the quota's details."""
    code, message, extra = "", "", {}
    with contextlib.suppress(ValueError, UnicodeError):
        error = _mapping(_mapping(json.loads(body)).get("error"))
        if isinstance(error.get("code"), str):
            code = error["code"][:64]
        if isinstance(error.get("message"), str):
            message = " ".join(error["message"].split())[:400]
        extra = _quota_error_details(error)
    if not message:
        message = "Kira Cloud non è riuscito a completare la richiesta. Riprova tra poco."
    return code or f"http_{response.status_code}", message, extra


def _moment(value: Any) -> str:
    """An ISO 8601 time from the service, kept as written; "" when it is not one."""
    if not isinstance(value, str) or not 10 <= len(value) <= 40:
        return ""
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return value


def _passed(moment: str) -> bool:
    """True once an ISO time is in the past (a time without a zone counts as UTC)."""
    try:
        when = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when <= datetime.now(timezone.utc)


def _share(value: Any, *, places: int = 1) -> float | None:
    """A percentage from the service, 0 to 100; None when it is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return None
    return round(min(100.0, max(0.0, float(value))), places)


def _quota_error_details(error: Json) -> Json:
    """The quota's fields of a refusal: when the quota renews, when Kira Eco starts again."""
    details: Json = {}
    for key in ("renews_at", "resets_at"):
        moment = _moment(error.get(key))
        if moment:
            details[key] = moment
    if isinstance(error.get("month_available"), bool):
        details["month_available"] = error["month_available"]
    return details


def _quota(value: Any) -> Json | None:
    """The account's monthly quota as percentages, or None when the service counts in credit.

    Only version 1 is read; a value that breaks its shape counts as missing, and the app then
    shows the account as it always has.
    """
    if not isinstance(value, dict) or value.get("version") != QUOTA_VERSION:
        return None
    month, eco, protection = (_mapping(value.get(key)) for key in ("month", "eco", "protection"))
    month_used = _share(month.get("used_pct"))
    if month_used is None:
        return None
    eco_used = _share(eco.get("used_pct"))
    warn_at = _share(value.get("warn_at_pct"))
    daily_max = _share(protection.get("daily_max_pct"))
    eco_model = eco.get("model")
    return {
        "month": {
            "used_pct": month_used,
            "renews_at": _moment(month.get("renews_at")),
            "exhausted": month.get("exhausted") is True,
            "warn": month.get("warn") is True,
        },
        "eco": {
            "model": eco_model[:64] if isinstance(eco_model, str) and eco_model.strip() else ECO_MODEL,
            "used_pct": eco_used if eco_used is not None else 0.0,
            "resets_at": _moment(eco.get("resets_at")),
            "exhausted": eco.get("exhausted") is True,
            "daily_new_chat": _count(eco.get("daily_new_chat")),
            "daily_ongoing_chat": _count(eco.get("daily_ongoing_chat")),
        },
        "protection": {
            "enabled": protection.get("enabled") is True,
            "daily_max_pct": daily_max if daily_max is not None else 0.0,
            "today_pct": _share(protection.get("today_pct")) or 0.0,
            "triggered": protection.get("triggered") is True,
        },
        "warn_at_pct": warn_at if warn_at is not None and warn_at > 0 else 80.0,
    }


def _estimate_count(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1e9 or value != value:
        return None
    return int(value) if float(value).is_integer() else round(float(value), 2)


def _usage_estimate(value: Any) -> Json | None:
    """How much of the monthly quota a model uses, as the catalog estimates it (version 1).

    Numbers arrive already rounded by the service and are shown as they come.
    """
    if not isinstance(value, dict) or value.get("version") != QUOTA_VERSION:
        return None
    level = value.get("level") if value.get("level") in USAGE_LEVELS else None
    dots = value.get("dots") if type(value.get("dots")) is int and 1 <= value["dots"] <= 4 else None
    if (level is None) != (dots is None):
        level, dots = None, None
    estimate: Json = {"level": level, "dots": dots}
    for key in ("month_new_chat", "month_ongoing_chat", "month_images", "month_audio_hours",
                "eco_daily_new_chat", "eco_daily_ongoing_chat"):
        estimate[key] = _estimate_count(value.get(key))
    if not any(estimate[key] for key in ("month_new_chat", "month_ongoing_chat", "month_images",
                                         "month_audio_hours", "eco_daily_new_chat")):
        return None
    return estimate


def _quota_fields(source: Any, *, headers: bool) -> Json:
    """What a request took from the quota: from the ``X-Kira-Quota-*`` response headers, or from
    ``usage.quota`` (version 1) of the stream's last record and of answers sent whole."""
    found: Json = {}
    if headers:
        pairs = [(key, source.get(name, "")) for name, key in QUOTA_HEADERS]
    else:
        nested = _mapping(source.get("quota"))
        if nested.get("version", QUOTA_VERSION) != QUOTA_VERSION:
            return found
        pairs = [(key, nested.get(key.removeprefix("quota_"))) for _name, key in QUOTA_HEADERS]
    for key, raw in pairs:
        value: Any = raw
        if isinstance(raw, str):
            try:
                value = float(raw) if raw.strip() else None
            except ValueError:
                value = None
        share = _share(value, places=4)
        if share is not None:
            found[key] = share
    return found


async def _cancelable_sleep(seconds: float, ctx: RunContext | None) -> bool:
    if seconds <= 0:
        return True
    deadline = time.monotonic() + seconds
    while True:
        if ctx is not None and ctx.cancel.is_set():
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        await asyncio.sleep(min(0.25, remaining))


class KiraCloudAccount:
    """The Kira account stored in the private profile: one token and the last known plan."""

    def __init__(
        self,
        directory: Path,
        protect_secrets: Callable[[tuple[str, ...]], None] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.directory = directory
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.is_symlink():
            raise KiraError("UNSAFE_PATH", "Kira Cloud credential storage cannot be a symlink")
        self.directory.chmod(0o700)
        info = self.directory.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise KiraError("UNSAFE_PATH", "Kira Cloud credential storage must be private and user-owned")
        self.path = self.directory / "account.json"
        self.protect_secrets = protect_secrets
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=8.0),
            follow_redirects=False,
            trust_env=False,
        )
        self.token: str = ""
        self.config: Json = {}
        #: Until when Kira Eco may go on with the month's quota (ISO time), as the user agreed.
        self.eco_overflow_until = ""
        self.session_expired = False
        #: The interface language, sent so the service answers in it (catalog texts, default voice).
        self.language = ""
        self._refreshed_at = 0.0
        self._load()

    # ------------------------------------------------------------------ storage
    def _load(self) -> None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return
        migrate = False
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1
            ):
                raise KiraError("UNSAFE_PATH", "Kira Cloud credential file must be private and user-owned")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_AUTH_BYTES + 1)
            if len(raw) > MAX_AUTH_BYTES:
                raise ValueError("Kira Cloud credential file exceeds size limit")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Invalid Kira Cloud credential file")
            if data.get("version") == 2:
                token = data.get("token", "")
                self.config = dict(_mapping(data.get("config")))
                self.eco_overflow_until = _moment(data.get("eco_overflow_until"))
            else:
                # An earlier layout kept other material next to the token. Only the token is
                # carried over; the file is rewritten below so nothing else stays on disk.
                token = data.get("kira_pro_token", "")
                migrate = True
            self.token = token if isinstance(token, str) and _TOKEN_RE.fullmatch(token) else ""
            if self.token and self.protect_secrets:
                self.protect_secrets((self.token,))
        except (ValueError, TypeError, UnicodeError) as exc:
            raise KiraError("CREDENTIAL_STORE", "Kira Cloud account storage is invalid") from exc
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
        if migrate:
            self._save()

    def _save(self) -> None:
        payload: Json = {"version": 2, "token": self.token, "config": self.config}
        if self.eco_overflow_until:
            payload["eco_overflow_until"] = self.eco_overflow_until
        encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        tmp_path = self.directory / f"account.json.tmp.{os.getpid()}"
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb", closefd=False) as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(fd)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)
        os.replace(tmp_path, self.path)
        if self.token and self.protect_secrets:
            self.protect_secrets((self.token,))

    # ------------------------------------------------------------------ state
    @property
    def connected(self) -> bool:
        return bool(self.token)

    def gateway_url(self) -> str:
        """Where chat requests go: announced by the portal, always on a trusted host."""
        override = os.environ.get(GATEWAY_ENV, "")
        if override:
            trusted = _trusted_url(override, allow_loopback=True)
            if trusted:
                return trusted
        announced = _mapping(self.config.get("gateway")).get("base_url")
        if not isinstance(announced, str):
            return ""
        return _trusted_url(announced, allow_loopback=_is_loopback(portal_url()))

    def headers(self, *, auth: bool = True) -> dict[str, str]:
        headers = {"User-Agent": f"Kira-Desktop/{__version__}", "Accept": "application/json",
                   "X-Kira-Features": FEATURES}
        if self.language in LANGUAGES:
            headers["X-Kira-Lang"] = self.language
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _active_plan(self) -> bool:
        plan = _mapping(self.config.get("plan"))
        return self.connected and plan.get("active") is True and plan.get("payment_required") is not True

    def status(self) -> Json:
        """Account summary for the interface. It never contains the token."""
        user = _mapping(self.config.get("user"))
        plan = _mapping(self.config.get("plan"))
        balance = _mapping(self.config.get("balance"))
        limits = _mapping(self.config.get("limits"))
        connected = self.connected
        payment_required = connected and plan.get("payment_required") is True
        active = self._active_plan()
        currency = "USD" if balance.get("currency") == "USD" else "EUR"
        if payment_required:
            # Older cached responses include frozen amounts and a renewal date.
            balance = {}
            limits = {}
        return {
            "connected": connected,
            "session_expired": self.session_expired and not connected,
            "service_available": connected and bool(self.gateway_url()),
            "email": str(user.get("email") or "")[:190] if connected else "",
            "name": str(user.get("name") or "")[:120] if connected else "",
            "plan_tier": str(plan.get("tier") or "free")[:40] if connected else "free",
            "plan_label": str(plan.get("label") or "")[:60] if connected else "",
            "plan_active": active,
            "payment_required": payment_required,
            "currency": currency,
            "monthly_limit": _amount(balance.get("monthly_limit")),
            "monthly_used": _amount(balance.get("monthly_used")),
            "monthly_remaining": _amount(balance.get("monthly_remaining")),
            "monthly_period_ends_at": str(balance.get("monthly_period_ends_at") or "")[:40],
            "credits_limit": _amount(balance.get("credits_limit")),
            "credits_used": _amount(balance.get("credits_used")),
            "credits_remaining": _amount(balance.get("credits_remaining")),
            "total_remaining": _amount(balance.get("total_remaining")),
            "max_concurrent": _count(limits.get("max_concurrent")),
            "max_rpm": _count(limits.get("max_rpm")),
            "max_output_tokens": _count(limits.get("max_output_tokens")),
            # Only for an account counted by quota: percentages, never the budget behind them.
            "quota": _quota(self.config.get("quota")) if active else None,
            "eco_overflow_until": self.eco_overflow_until if self.eco_overflow_active() else "",
        }

    def eco_overflow_active(self) -> bool:
        """True while Kira Eco requests may use the month's quota, as the user agreed."""
        return (bool(self.eco_overflow_until) and self._active_plan()
                and not _passed(self.eco_overflow_until))

    def allow_eco_overflow(self) -> Json:
        """The user's choice: once today's Kira Eco is over, go on with the month's quota until it restarts."""
        quota = _quota(self.config.get("quota")) if self._active_plan() else None
        until = quota["eco"]["resets_at"] if quota else ""
        if not until or _passed(until):
            raise KiraError("INVALID_ARGUMENT", "Kira Eco non ha un orario di ripartenza: aggiorna l'account e riprova.")
        self.eco_overflow_until = until
        self._save()
        return self.status()

    def expire(self) -> None:
        """Forget a token the service no longer accepts."""
        if self.token:
            self.token = ""
            self.config = {}
            self.eco_overflow_until = ""
            self.session_expired = True
            self._save()

    def _apply(self, config: Json, token: str = "") -> None:
        if token:
            self.token = token
        self.config = {
            key: config[key] for key in ("gateway", "user", "plan", "limits", "balance", "quota")
            if isinstance(config.get(key), dict)
        }
        if self.eco_overflow_until and not self.eco_overflow_active():
            self.eco_overflow_until = ""
        self.session_expired = False
        self._refreshed_at = time.monotonic()
        self._save()

    # ------------------------------------------------------------------ portal
    async def _portal(self, method: str, path: str, *, auth: bool, body: Json | None = None,
                      params: Json | None = None) -> httpx.Response:
        try:
            return await self.client.request(
                method, portal_url() + path, headers=self.headers(auth=auth), json=body,
                params=params, timeout=12.0,
            )
        except httpx.HTTPError as exc:
            raise KiraError(
                "PROVIDER_UNAVAILABLE",
                "Impossibile contattare Kira Cloud. Controlla la connessione e riprova.",
            ) from exc

    @staticmethod
    def _json(response: httpx.Response) -> Json:
        with contextlib.suppress(ValueError):
            return _mapping(response.json())
        return {}

    async def refresh(self) -> Json:
        """Reload plan and balance from the portal."""
        if not self.connected:
            return self.status()
        response = await self._portal("GET", "/v1/pro/config", auth=True)
        if response.status_code in {401, 403}:
            self.expire()
            return self.status()
        config = self._json(response)
        if response.status_code != 200 or config.get("ok") is not True:
            raise KiraError("PROVIDER_UNAVAILABLE", "Kira Cloud non ha restituito i dati dell'account. Riprova tra poco.")
        self._apply(config)
        return self.status()

    async def refresh_if_stale(self) -> None:
        """Keep the balance current after usage without querying the portal on every round."""
        if self.connected and time.monotonic() - self._refreshed_at >= BALANCE_REFRESH_INTERVAL:
            self._refreshed_at = time.monotonic()
            with contextlib.suppress(KiraError):
                await self.refresh()

    async def connect_with_token(self, token: str) -> Json:
        cleaned = token.strip()
        if not _TOKEN_RE.fullmatch(cleaned):
            raise KiraError("INVALID_ARGUMENT", "Il token Kira Desktop non è valido (inizia con kira_usr_).")
        previous, self.token = self.token, cleaned
        try:
            response = await self._portal("GET", "/v1/pro/config", auth=True)
        except KiraError:
            self.token = previous
            raise
        config = self._json(response)
        if response.status_code != 200 or config.get("ok") is not True:
            self.token = previous
            if response.status_code in {401, 403}:
                raise KiraError("AUTH_REJECTED", "Token Kira Desktop non riconosciuto. Generane uno nuovo dalla Console.")
            raise KiraError("PROVIDER_UNAVAILABLE", "Kira Cloud non ha restituito i dati dell'account. Riprova tra poco.")
        self._apply(config, token=cleaned)
        return self.status()

    async def start_browser_login(self) -> Json:
        response = await self._portal("POST", "/api/auth/desktop-session/start", auth=False, body={})
        payload = self._json(response)
        code = payload.get("code")
        auth_url = payload.get("auth_url")
        if (response.status_code != 200 or not isinstance(code, str) or not code
                or not isinstance(auth_url, str)):
            raise KiraError("PROVIDER_UNAVAILABLE", "Kira Cloud non ha avviato l'accesso dal browser. Riprova tra poco.")
        trusted = _portal_page(auth_url)
        if not trusted:
            raise KiraError("PROVIDER_UNAVAILABLE", "Kira Cloud ha restituito un indirizzo di accesso non valido.")
        return {"ok": True, "code": code[:128], "auth_url": trusted}

    async def poll_browser_login(self, code: str) -> Json:
        cleaned = code.strip()
        if not cleaned or len(cleaned) > 128:
            return {"ok": False, "poll_status": "invalid"}
        try:
            response = await self._portal("GET", "/api/auth/desktop-session/poll", auth=False,
                                          params={"code": cleaned})
        except KiraError:
            return {"ok": True, "poll_status": "pending"}
        payload = self._json(response)
        if response.status_code == 404:
            return {"ok": False, "poll_status": "expired"}
        if payload.get("status") != "approved":
            return {"ok": True, "poll_status": "pending"}
        token = payload.get("desktop_token")
        if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
            return {"ok": False, "poll_status": "invalid"}
        self._apply(_mapping(payload.get("pro_config")), token=token)
        return {"ok": True, "poll_status": "approved", **self.status()}

    async def console_link(self) -> Json:
        """A short-lived, single-use link that opens the web Console already signed in."""
        base = portal_url()
        if not self.connected:
            return {"ok": True, "url": base + "/signin"}
        response = await self._portal("POST", "/api/auth/console-ticket", auth=True, body={})
        if response.status_code in {401, 403}:
            self.expire()
            return {"ok": True, "url": base + "/signin"}
        url = self._json(response).get("url")
        if response.status_code != 200 or not isinstance(url, str) or not _portal_page(url):
            return {"ok": True, "url": base + "/console"}
        return {"ok": True, "url": url}

    def logout(self) -> Json:
        self.token = ""
        self.config = {}
        self.eco_overflow_until = ""
        self.session_expired = False
        self._save()
        return self.status()

    async def close(self) -> None:
        await self.client.aclose()


class KiraCloudAccounts:
    """Service-side manager for the Kira Cloud account."""

    def __init__(self, service: Service) -> None:
        self.service = service
        self._auth: KiraCloudAccount | None = None
        self.changing = False

    @property
    def auth(self) -> KiraCloudAccount:
        if self._auth is None:
            self._auth = KiraCloudAccount(
                self.service.paths.config / "kira_cloud",
                protect_secrets=functools.partial(
                    self.service.redactor.set_provider_values,
                    owner=BACKEND,
                ),
            )
        return self._auth

    def busy(self) -> bool:
        return self.changing

    async def _drop_backend(self) -> None:
        provider = self.service._control_backends.pop(BACKEND, None)
        if provider is not None:
            await provider.close()

    async def dispatch(self, action: str, params: Json | None = None) -> Json:
        params = params or {}
        if action == "status":
            return self.auth.status()
        if action == "poll_browser_login":
            result = await self.auth.poll_browser_login(str(params.get("code") or ""))
            if result.get("poll_status") == "approved":
                await self._drop_backend()
            return result
        if action == "console_link":
            return await self.auth.console_link()
        if self.changing:
            raise KiraError("BUSY", "L'account Kira Cloud è già in fase di aggiornamento")
        self.changing = True
        try:
            if action in {"refresh", "login"}:
                return await self.auth.refresh()
            if action == "start_browser_login":
                return await self.auth.start_browser_login()
            if action == "eco_overflow":
                return self.auth.allow_eco_overflow()
            if action == "connect_token":
                result = await self.auth.connect_with_token(str(params.get("token") or ""))
                await self._drop_backend()
                return result
            if action == "logout":
                result = self.auth.logout()
                await self._drop_backend()
                return result
            raise KiraError("INVALID_ARGUMENT", "Azione Kira Cloud non supportata")
        finally:
            self.changing = False

    async def prepare(self) -> None:
        if self.changing:
            raise KiraError("BUSY", "L'account Kira Cloud è in fase di aggiornamento")
        if self.service.backend_factory is not None and self._auth is None:
            return
        if not self.auth.connected:
            raise KiraError(
                "AUTH_REQUIRED",
                "Accedi al tuo account Kira Cloud nel pannello Modelli prima di usare questo provider",
            )

    async def close(self) -> None:
        if self._auth is not None:
            await self._auth.close()
            self._auth = None


def _price(prices: Json, key: str, default: float = 0.0) -> float:
    value = prices.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return default
    return float(value)


def _optional_price(prices: Json, key: str) -> float | None:
    value = prices.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1e6:
        return None
    return float(value)


RETENTION_LABEL_MAX = 80


def _retention_words(value: Any) -> str | None:
    """One of the gateway's retention labels on one line; "" when not given, None when malformed."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    words = " ".join(value.split())
    return words if len(words) <= RETENTION_LABEL_MAX else None


def _data_retention(value: Any) -> Json | None:
    """How long the model's operator may keep the data, as the catalog states it.

    ``mode`` (zero, retained or undeclared), ``days`` (only when retained, 1 to 3650 or None) and
    the gateway's own words to show: ``label`` in the account's language, ``labels`` by interface
    language. Kira never makes up its own words: a field that breaks any of these rules, or that
    gives no words at all, counts as missing and nothing is shown.
    """
    if not isinstance(value, dict) or value.get("mode") not in {"zero", "retained", "undeclared"}:
        return None
    mode, days = value["mode"], value.get("days")
    if days is not None and (mode != "retained" or type(days) is not int or not 1 <= days <= 3650):
        return None
    label = _retention_words(value.get("label"))
    raw_labels = value.get("labels")
    if label is None or (raw_labels is not None and not isinstance(raw_labels, dict)):
        return None
    labels: dict[str, str] = {}
    for key, text in (raw_labels or {}).items():
        if key not in LANGUAGES:
            continue  # Languages Kira does not offer are left alone, whatever they hold.
        words = _retention_words(text) if isinstance(text, str) else None
        if words is None:
            return None
        if words:
            labels[key] = words
    if not label and not labels:
        return None
    return {"mode": mode, "days": days, "label": label, "labels": labels}


LEGACY_REASONING_EFFORTS: tuple[str, ...] = ("off", "low", "medium", "high", "xhigh")


def _reasoning_block(row: Json) -> Json | None:
    """The model's reasoning levels from the gateway (``reasoning``, gateway 1.7.0 and later).

    ``can_disable`` false: reasoning cannot be turned off. ``efforts``: accepted levels, lowest
    first; empty means none declared (only on/off). ``default_effort``: one of ``efforts`` or
    None. Older gateways send no block: None, and Kira keeps its previous levels.
    """
    raw = row.get("reasoning")
    if not isinstance(raw, dict):
        return None
    efforts = ordered_efforts(raw.get("efforts"))
    default = raw.get("default_effort")
    default_on = raw.get("default_on")
    return {
        "can_disable": raw.get("can_disable") is not False,
        "default_on": default_on if isinstance(default_on, bool) else None,
        "efforts": efforts,
        "default_effort": default if isinstance(default, str) and default in efforts else None,
    }


def _model_detail(row: Json) -> Json:
    """Translate one catalog entry into the detail shape shared by Kira's HTTP backends."""
    model_id = str(row.get("id") or "").strip()
    name = str(row.get("name") or model_id).strip() or model_id
    capabilities = _mapping(row.get("capabilities"))
    context_window = _count(row.get("context_length")) or 128_000
    max_output_tokens = _count(row.get("max_output_tokens")) or min(DEFAULT_REQUEST_MAX_TOKENS, context_window // 4)
    usd = _mapping(_mapping(row.get("pricing")).get("usd"))
    eur = _mapping(_mapping(row.get("pricing")).get("eur"))
    input_per_m = _price(usd, "input_per_mtok")
    output_per_m = _price(usd, "output_per_mtok")
    register_dynamic_model_pricing(
        BACKEND,
        model_id,
        ModelPricing(
            family=model_id,
            billing_mode="api",
            input_per_m=input_per_m,
            cached_input_per_m=_price(usd, "cached_input_per_mtok", input_per_m),
            cache_write_per_m=_price(usd, "cache_write_per_mtok", input_per_m),
            output_per_m=output_per_m,
            default_context_window=context_window,
        ),
    )
    supports_reasoning = capabilities.get("reasoning") is True
    reasoning = _reasoning_block(row) if supports_reasoning else None
    if reasoning is None:
        reasoning_efforts = list(LEGACY_REASONING_EFFORTS) if supports_reasoning else []
    else:
        reasoning_efforts = (["off"] if reasoning["can_disable"] else []) + reasoning["efforts"]
    image_output = capabilities.get("image_output") is True
    # A voice model reads a message aloud: it has no tools and never sees the conversation.
    audio = voice.audio_spec(row) if not image_output else None
    raw_descriptions = row.get("descriptions")
    descriptions = {key: " ".join(text.split())[:240] for key, text in raw_descriptions.items()
                    if key in LANGUAGES and isinstance(text, str) and text.strip()} \
        if isinstance(raw_descriptions, dict) else {}
    audio_block: Json = row["audio"] if isinstance(row.get("audio"), dict) else {}
    notice = audio_block.get("pricing_notices") or audio_block.get("pricing_notice") or row.get("pricing_notice")
    pricing_notice = ({key: " ".join(text.split())[:200] for key, text in notice.items()
                       if key in LANGUAGES and isinstance(text, str) and text.strip()}
                      if isinstance(notice, dict) else
                      {"it": " ".join(notice.split())[:200], "en": " ".join(notice.split())[:200]}
                      if isinstance(notice, str) and notice.strip() else {})
    reference_limit = row.get("max_reference_images")
    # The editor's tools the catalog turns on for this model; None when an older catalog does not say.
    listed_tools = capabilities.get("image_edit_tools")
    edit_tools = [tool for tool in TOOLS if tool in listed_tools] \
        if image_output and isinstance(listed_tools, list) else None
    scores = {key: float(value) for key, value in _mapping(row.get("scores")).items()
              if isinstance(key, str) and len(key) <= 40 and type(value) in (int, float) and 0 < value < 1e6}
    return {
        "name": name,
        # How the catalog presents the model: who makes it, and whether it is one of Kira's quick choices.
        "family": " ".join(str(row.get("family") or "").split())[:60],
        "maker": " ".join(str(row.get("maker") or "").split())[:60],
        "recommended": isinstance(row.get("resolves_to"), str) and bool(row["resolves_to"]),
        # Independent capability scores, only when the catalog reports them.
        "scores": scores,
        # How many reference pictures one request may carry; None when the catalog does not say.
        "max_reference_images": reference_limit if type(reference_limit) is int and reference_limit >= 0 else None,
        "image_edit_tools": edit_tools,
        "data_retention": _data_retention(row.get("data_retention")),
        # How much of the monthly quota the model uses; shown only to accounts counted by quota.
        "usage_estimate": _usage_estimate(row.get("usage_estimate")),
        "description": str(row.get("description") or "")[:240],
        "descriptions": descriptions,
        "audio": audio,
        "premium": row.get("premium") is True,
        "pricing_notice": pricing_notice,
        "audio_prices": {"eur": voice.audio_prices(row, "eur"), "usd": voice.audio_prices(row, "usd")}
        if audio is not None else {},
        "context_window": context_window,
        "max_output_tokens": max_output_tokens,
        "capabilities": [
            # A model that answers with pictures never drives Kira's tool loop.
            *(["tools"] if capabilities.get("tools") is True and not image_output and audio is None else []),
            *(["vision"] if capabilities.get("vision") is True and audio is None else []),
            *(["image_output"] if image_output else []),
            *(["audio_output"] if audio is not None else []),
        ],
        "supports_reasoning": supports_reasoning,
        "supports_temperature": capabilities.get("temperature") is not False,
        "supports_prompt_cache": capabilities.get("prompt_cache") is True,
        "supported_reasoning_efforts": reasoning_efforts,
        "reasoning": reasoning,
        "model_info": {
            "id": model_id,
            "name": name,
            "context_length": context_window,
            "max_completion_tokens": max_output_tokens,
            "pricing": {
                "input_per_1m_usd": input_per_m,
                "output_per_1m_usd": output_per_m,
                "cached_input_per_1m_usd": _price(usd, "cached_input_per_mtok", input_per_m),
                "input_per_1m_eur": _price(eur, "input_per_mtok"),
                "output_per_1m_eur": _price(eur, "output_per_mtok"),
                # Indicative price of one generated image, when the catalog states it.
                "per_image_usd": _price(usd, "per_image"),
                "per_image_eur": _price(eur, "per_image"),
                # Indicative price of each reference picture sent; None when not known.
                "per_reference_image_usd": _optional_price(usd, "per_reference_image"),
                "per_reference_image_eur": _optional_price(eur, "per_reference_image"),
            },
        },
    }


_LEAKED_CALL_MARK = re.compile(r"</?(?:arg_key|arg_value|tool_call)>")
_LEAKED_CALL = re.compile(
    r"([A-Za-z_][\w.-]{0,63})\s*((?:<arg_key>.*?</arg_key>\s*<arg_value>.*?</arg_value>\s*)+)", re.S)
_LEAKED_ARG = re.compile(r"<arg_key>(.*?)</arg_key>\s*<arg_value>(.*?)</arg_value>", re.S)


def _recover_leaked_tool_calls(text: str, offered: set[str]) -> tuple[str, list[Json]]:
    """Split text containing leaked tool-call markup into the readable part and the calls it names.

    Only calls to tools offered in this request are returned; the readable part is everything
    before the first piece of markup, so no markup ever reaches the transcript.
    """
    first = _LEAKED_CALL_MARK.search(text)
    if first is None:
        return text, []
    clean = text[:first.start()].rstrip()
    calls: list[Json] = []
    for match in _LEAKED_CALL.finditer(text[first.start():] if first.group(0).startswith("</") else text):
        name = match.group(1)
        if name not in offered:
            continue
        arguments: Json = {}
        for key, value in _LEAKED_ARG.findall(match.group(2)):
            key = key.strip()
            if not key:
                continue
            try:
                arguments[key] = json.loads(value)
            except ValueError:
                arguments[key] = value
        calls.append({"id": f"call_recovered_{len(calls)}", "type": "function",
                      "function": {"name": name, "arguments": arguments}})
        if len(calls) >= 8:
            break
    if not calls:
        # The call may start before the first mark: "<name><arg_key>…" with the name in clean text.
        whole = _LEAKED_CALL.search(text)
        if whole is not None and whole.group(1) in offered:
            clean = text[:whole.start()].rstrip()
            arguments = {}
            for key, value in _LEAKED_ARG.findall(whole.group(2)):
                try:
                    arguments[key.strip()] = json.loads(value)
                except ValueError:
                    arguments[key.strip()] = value
            calls.append({"id": "call_recovered_0", "type": "function",
                          "function": {"name": whole.group(1), "arguments": arguments}})
    return clean, calls


def _message_serialized_chars(msg: Json) -> int:
    content = msg.get("content", "")
    total = len(content) if isinstance(content, str) else len(json.dumps(content, ensure_ascii=False))
    tool_calls = msg.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        total += len(json.dumps(tool_calls, ensure_ascii=False))
    return total


def _bound_tool_result(content: str) -> str:
    """Keep the head and tail of an oversized tool result; the model can ask for a specific part."""
    if len(content) <= MAX_TOOL_RESULT_CHARS:
        return content
    head, tail = MAX_TOOL_RESULT_CHARS * 3 // 4, MAX_TOOL_RESULT_CHARS // 5
    omitted = len(content) - head - tail
    return (content[:head]
            + f"\n...[{omitted} characters omitted by Kira to keep this request affordable; "
              "ask for a narrower range, a search or a filtered command to see more]...\n"
            + content[-tail:])


def _compact_messages(source: Any, max_chars: int = 240_000) -> list[Json]:
    """Bound tool outputs so the conversation fits the selected model and stays affordable."""
    if not isinstance(source, list):
        return []
    cloned: list[Json] = [dict(m) for m in source if isinstance(m, dict)]
    # Every request is paid per token, and every later step of the same turn sends the result
    # again. The bound is the same at any age so the prefix stays identical and cacheable.
    for idx, msg in enumerate(cloned):
        content = msg.get("content")
        if isinstance(content, str) and len(content) > MAX_TOOL_RESULT_CHARS and (
                msg.get("role") == "tool"
                or (msg.get("role") == "user" and content.startswith("Recorded tool outcome (historical data,"))):
            cloned[idx] = {**msg, "content": _bound_tool_result(content)}
    total = sum(_message_serialized_chars(m) for m in cloned)
    if total <= max_chars:
        return cloned
    non_system = [i for i, m in enumerate(cloned) if m.get("role") != "system"]
    protected_tail = set(non_system[-6:])
    for idx in non_system:
        if total <= max_chars:
            break
        if idx in protected_tail:
            continue
        msg = cloned[idx]
        role, content = msg.get("role"), msg.get("content")
        historical = role == "tool" or (
            role == "user" and isinstance(content, str)
            and content.startswith("Recorded tool outcome (historical data,"))
        if historical and isinstance(content, str) and len(content) > 1200:
            total -= len(content) - 1050
            cloned[idx] = {**msg, "content": content[:800] + "\n...[truncated historical tool output]...\n" + content[-200:]}
    if total <= max_chars:
        return cloned
    strict_tail = set(non_system[-4:])
    for idx in non_system:
        if total <= max_chars:
            break
        if idx in strict_tail:
            continue
        msg = cloned[idx]
        content = msg.get("content")
        if isinstance(content, str) and len(content) > 500:
            total -= len(content) - 420
            cloned[idx] = {**msg, "content": content[:320] + "\n...[compacted]...\n" + content[-80:]}
    return cloned


def _attachment_image_part(image: Any) -> Json:
    if (
        not isinstance(image, dict)
        or image.get("type") != "input_image"
        or not isinstance(image.get("image_url"), str)
        or not image["image_url"].startswith(PNG_DATA_URL)
    ):
        raise StreamError("Kira Cloud received an invalid Kira image attachment")
    if len(image["image_url"]) - len(PNG_DATA_URL) > MAX_IMAGE_BASE64_CHARS:
        raise StreamError("Kira Cloud image attachment exceeds size limit")
    return {"type": "image_url", "image_url": {"url": image["image_url"], "detail": "auto"}}


def _tool_image_part(image: Any) -> Json:
    data = image[len(PNG_DATA_URL):] if isinstance(image, str) and image.startswith(PNG_DATA_URL) else image
    if not isinstance(data, str) or not data or len(data) > MAX_IMAGE_BASE64_CHARS:
        raise StreamError("Kira Cloud received an invalid or oversized Kira tool image")
    try:
        base64.b64decode(data, validate=True)
    except ValueError as exc:
        raise StreamError("Kira Cloud received an invalid Kira tool image") from exc
    return {"type": "image_url", "image_url": {"url": f"{PNG_DATA_URL}{data}", "detail": "auto"}}


def _bind_active_prompt(source: Any, ctx: RunContext) -> list[Json]:
    if not isinstance(source, list):
        raise StreamError("Invalid provider message history")
    for index in range(len(source) - 1, -1, -1):
        message = source[index]
        if (
            isinstance(message, dict)
            and message.get("role") == "user"
            and "run_id" not in message
            and message.get("content") == ctx.prompt
        ):
            return [*source[:index], {**message, "run_id": ctx.run_id}, *source[index + 1:]]
    raise StreamError("Kira Cloud image inputs have no matching user turn")


def _chat_messages(source: Any, image_inputs: dict[str, list[Json]], *, vision: bool = True) -> tuple[list[Json], str]:
    """Translate Kira's internal history into the chat format of the Kira Cloud gateway."""
    if not isinstance(source, list):
        raise StreamError("Invalid provider message history")
    system_parts: list[str] = []
    result: list[Json] = []
    pending_ids: dict[str, list[str]] = {}

    for message in source:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = message.get("content", "")
        if role == "system":
            if isinstance(content, str) and content.strip():
                system_parts.append(content)
        elif role == "assistant":
            out_calls: list[Json] = []
            for idx, call in enumerate(message.get("tool_calls", [])):
                if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                    continue
                fn = call["function"]
                name = fn.get("name")
                args = fn.get("arguments", {})
                if not isinstance(name, str) or not name:
                    continue
                call_id = call.get("id")
                if not isinstance(call_id, str) or not call_id:
                    call_id = f"kira-call-{len(result)}-{idx}"
                args_str = args if isinstance(args, str) else json.dumps(
                    args if isinstance(args, dict) else {}, ensure_ascii=False)
                out_calls.append({"id": call_id, "type": "function",
                                  "function": {"name": name, "arguments": args_str}})
                pending_ids.setdefault(name, []).append(call_id)
            text = content if isinstance(content, str) else ""
            if not text and not out_calls:
                continue
            assistant: Json = {"role": "assistant", "content": text}
            if out_calls:
                assistant["tool_calls"] = out_calls
            # Opaque continuation state issued by the service; returned untouched.
            state = message.get("reasoning_state")
            if isinstance(state, str) and state:
                assistant["reasoning_state"] = state
            result.append(assistant)
        elif role == "tool":
            name = message.get("tool_name")
            if not isinstance(name, str) or not name:
                continue
            call_id = message.get("tool_call_id")
            candidates = pending_ids.get(name, [])
            if not isinstance(call_id, str) or not call_id:
                call_id = candidates.pop(0) if candidates else f"kira-tool-{len(result)}"
            elif call_id in candidates:
                candidates.remove(call_id)
            value = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            images = message.get("images", [])
            image_parts = ([_tool_image_part(img) for img in images]
                           if vision and isinstance(images, list) and images else [])
            tool_content: str | list[Json] = (
                [{"type": "text", "text": value}, *image_parts] if image_parts else value)
            result.append({"role": "tool", "tool_call_id": call_id, "content": tool_content})
        elif role == "user" and isinstance(content, str):
            run_id = message.get("run_id")
            images = image_inputs.get(run_id, []) if vision and isinstance(run_id, str) else []
            if images:
                parts: list[Json] = [{"type": "text", "text": content}] if content else []
                parts.extend(_attachment_image_part(img) for img in images)
                result.append({"role": "user", "content": parts})
            elif content:
                result.append({"role": "user", "content": content})

    if not result:
        result.append({"role": "user", "content": "Continue."})
    return result, "\n\n".join(system_parts)


@dataclass
class _ImageRequest:
    """One request to an image model: what is sent, and what came back."""

    messages: list[Json]
    config: Json = field(default_factory=dict)
    received: list[str] = field(default_factory=list)
    #: The code of a failure the service reported inside the answer, if any.
    error_code: str = ""


def _requested_aspect_ratio(prompt: str) -> str:
    """The first standard aspect ratio the user wrote in the request, such as 16:9."""
    for match in _ASPECT_RATIO.finditer(prompt[:4000]):
        ratio = f"{int(match.group(1))}:{int(match.group(2))}"
        if ratio in _ASPECT_RATIOS:
            return ratio
    return ""


def _image_brief(source: Any, prompt: str) -> str:
    """What the user is asking for now: the request of this turn, or guidance added after it.

    The service draws from one description and its reference pictures; it keeps no dialogue.
    Earlier turns, Kira's agent instructions, project context and tool records are never sent
    to an image model: they describe other work and would only leak into the picture.
    """
    turns = [message for message in source if isinstance(message, dict)
             and message.get("role") in {"user", "assistant"}
             and isinstance(message.get("content"), str)] if isinstance(source, list) else []
    start = next((index for index in range(len(turns) - 1, -1, -1)
                  if turns[index]["role"] == "user" and turns[index]["content"] == prompt), None)
    if start is None:
        return prompt.strip()
    texts: list[str] = []
    for message in reversed(turns[start:]):
        if message["role"] != "user":
            break
        texts.append(message["content"].strip())
    return "\n\n".join(text for text in reversed(texts) if text)


class KiraCloudBackend(OllamaBackend):
    """Chat completions through the Kira Cloud gateway, with Kira's full tool loop."""

    def __init__(
        self,
        account: KiraCloudAccount,
        client: httpx.AsyncClient | None = None,
        backoff_delays: tuple[float, ...] = RETRY_BACKOFF_DELAYS,
        first_token_timeout: float | None = None,
    ) -> None:
        super().__init__(DEFAULT_PORTAL_URL)
        if client is not None:
            self.client = client
        else:
            self.client = httpx.AsyncClient(
                timeout=httpx.Timeout(180.0, connect=10.0),
                follow_redirects=False,
                trust_env=False,
            )
        self.account = account
        self._details: dict[str, Json] = {}
        self._order: list[str] = []
        self._catalog_loaded_at = 0.0
        self._catalog_updated_at = 0
        self._catalog_page_language = ""
        self._catalog_revision = ""
        self._catalog_stale = False
        self._backoff_delays = backoff_delays
        self._first_token_timeout = first_token_timeout

    def _require_service(self) -> tuple[str, str]:
        if not self.account.connected:
            raise KiraCloudAuthError(
                "Accedi al tuo account Kira Cloud nel pannello Modelli prima di usare questo provider")
        base = self.account.gateway_url()
        if not base:
            raise KiraCloudAuthError("Kira Cloud non è ancora disponibile per questo account. Riprova più tardi.")
        return base, self.account.token

    async def _probe_tools(self, model: str, ctx: RunContext) -> bool:
        detail = await self._show(model)
        return "tools" in detail.get("capabilities", [])

    def _probe_outcome(self, provider: str, model: str, detail: Json) -> str:
        return "passed" if "tools" in detail.get("capabilities", []) else "not_run"

    async def prepare_model(self, model: str) -> Json:
        """Resolve the selection before admitting a turn, using the complete catalog."""
        return await self._show(model, refresh=self._catalog_expired())

    def _catalog_expired(self) -> bool:
        return (not self._catalog_loaded_at or self._catalog_stale
                or time.monotonic() - self._catalog_loaded_at > CATALOG_TTL)

    def _catalog_unavailable(self) -> str:
        if self.account.language == "en":
            return "Could not load the Kira Cloud catalog. Try again shortly."
        return "Impossibile caricare il catalogo di Kira Cloud. Riprova tra poco."

    def use_prepared_model(self, model: str, detail: Json) -> None:
        """Reuse only this turn's verified capabilities on the separate run client."""
        self._details[model] = detail

    async def run(self, ctx: RunContext) -> Json:
        try:
            return await super().run(ctx)
        except KiraError as exc:
            # Background turns can bypass the interactive run.start check.
            if exc.code not in {"MODEL_UNAVAILABLE", "PROVIDER_UNAVAILABLE", "AUTH_REQUIRED"}:
                raise
            return {"state": "failed", "error": str(exc),
                    "outcome": {"provider": BACKEND, "error_code": exc.code.lower()}}

    async def _show(self, model: str, *, refresh: bool = False) -> Json:
        model = _model_name(model)
        if refresh or (model not in self._details and self._catalog_expired()):
            try:
                async with asyncio.timeout(DISCOVERY_TIMEOUT):
                    await self._load_catalog()
            except KiraCloudAuthError as exc:
                raise KiraError("AUTH_REQUIRED", str(exc)) from exc
            except (httpx.HTTPError, TimeoutError, ValueError, StreamError) as exc:
                self._catalog_stale = True
                if model not in self._details:
                    raise KiraError("PROVIDER_UNAVAILABLE", self._catalog_unavailable()) from exc
        if model not in self._details:
            raise KiraError("MODEL_UNAVAILABLE",
                            "This model is no longer available on Kira Cloud. Choose another model."
                            if self.account.language == "en" else
                            "Questo modello non è più disponibile su Kira Cloud. Scegli un altro modello.")
        return self._details[model]

    async def _load_catalog(self) -> None:
        base, token = self._require_service()
        response = await self.client.get(f"{base}/models", headers=self.account.headers(), timeout=15.0)
        if token != self.account.token:
            # A late response from a previous login must never expire the new account.
            raise KiraCloudAuthError("L'account Kira Cloud è cambiato. Aggiorna il catalogo.")
        if response.status_code == 401:
            self.account.expire()
            raise KiraCloudAuthError("Sessione Kira Cloud scaduta. Accedi di nuovo dal pannello Modelli.")
        response.raise_for_status()
        if len(response.content) > 2_000_000:
            raise StreamError("Kira Cloud model catalog exceeds size limit")
        payload = response.json()
        entries = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(entries, list) or not entries or len(entries) > MAX_CLOUD_MODELS:
            raise StreamError("Kira Cloud returned an invalid model catalog")
        loaded: dict[str, Json] = {}
        for row in entries:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
                raise StreamError("Kira Cloud returned an incomplete model catalog")
            loaded[row["id"].strip()] = _model_detail(row)
        self._details = loaded
        self._order = list(loaded)
        # Only expose a validated UTC epoch, never the gateway's raw metadata.
        # Older gateways have no timestamp. Record that successful fetch once,
        # independently from the monotonic timer used for cache expiry.
        # Exclude pre-2000 dates and tolerate five minutes of clock skew.
        fetched_at = int(time.time())
        updated_at = payload.get("catalog_updated_at")
        self._catalog_updated_at = (
            updated_at if type(updated_at) is int and 946_684_800 <= updated_at <= fetched_at + 300 else fetched_at
        )
        self._catalog_page_language = self.account.language
        self._catalog_revision = uuid.uuid4().hex
        self._catalog_stale = False
        self._catalog_loaded_at = time.monotonic()

    async def discover(self, *, force: bool = False, cursor: str = "") -> Json:
        unavailable: Json = {"available": False, "models": [], "capabilities": KIRA_CLOUD_CAPABILITIES}
        if not self.account.connected:
            return {**unavailable, "account": self.account.status(), "error_code": "AUTH_REQUIRED",
                    "error": "Accedi al tuo account Kira Cloud nel pannello Modelli per vedere i modelli."}
        offset = 0
        if cursor:
            revision, _, index = cursor.partition(":")
            if (force or self._catalog_page_language != self.account.language or revision != self._catalog_revision
                    or not re.fullmatch(r"[1-9][0-9]{0,3}", index) or int(index) >= len(self._order)):
                raise KiraError("INVALID_ARGUMENT", "Invalid or expired Kira Cloud catalog cursor")
            offset = int(index)
        try:
            async with asyncio.timeout(DISCOVERY_TIMEOUT):
                if not cursor and (force or not self._order or not self._catalog_loaded_at
                                   or time.monotonic() - self._catalog_loaded_at > CATALOG_TTL):
                    await self._load_catalog()
        except KiraCloudAuthError as exc:
            return {**unavailable, "account": self.account.status(), "error_code": "AUTH_REQUIRED", "error": str(exc)}
        except Exception:
            # A language change invalidates the TTL clock. Give the cached
            # result a new cursor so its remaining pages can still be read.
            if self._catalog_page_language != self.account.language:
                self._catalog_page_language = self.account.language
                self._catalog_revision = uuid.uuid4().hex
            self._catalog_stale = True
            if not self._order:
                return {**unavailable, "account": self.account.status(), "error_code": "PROVIDER_UNAVAILABLE",
                        "error": self._catalog_unavailable()}
        models: list[Json] = []
        result: Json = {"available": True, "models": models, "capabilities": KIRA_CLOUD_CAPABILITIES,
                        "account": self.account.status(), "catalog_updated_at": self._catalog_updated_at}
        if self._catalog_stale:
            result["catalog_stale"] = True
        # Reserve space for the continuation cursor. Keep every page below the discovery
        # budget, including voice controls, translated descriptions and the account.
        size = _json_size(result) + 80
        # Prices travel with each row: the UI process shows them on the model cards and
        # uses the USD rates to compute the cost of a turn (it has no access to this catalog).
        currency = "USD" if str(self.account.status().get("currency") or "").upper() == "USD" else "EUR"
        for model_id in self._order[offset:]:
            detail = self._details[model_id]
            caps = detail.get("capabilities", [])
            has_tools = "tools" in caps
            prices = _mapping(_mapping(detail.get("model_info")).get("pricing"))
            suffix = "usd" if currency == "USD" else "eur"
            audio_prices = _mapping(_mapping(detail.get("audio_prices")).get(suffix))
            models.append({
                "id": model_id,
                "name": detail["name"],
                "description": detail.get("description", ""),
                "descriptions": dict(detail.get("descriptions") or {}),
                "family": detail.get("family", ""),
                "maker": detail.get("maker", ""),
                "recommended": bool(detail.get("recommended")),
                "scores": dict(detail.get("scores") or {}),
                "capabilities": {
                    **KIRA_CLOUD_CAPABILITIES,
                    "tools": has_tools,
                    "images": "vision" in caps,
                    "reasoning": bool(detail.get("supports_reasoning")),
                    "image_generation": "image_output" in caps,
                    "audio_generation": "audio_output" in caps,
                },
                **({"audio": detail["audio"], "premium": bool(detail.get("premium")),
                    "pricing_notice": dict(detail.get("pricing_notice") or {})}
                   if detail.get("audio") is not None else {}),
                "tools_metadata": has_tools,
                "tools_verified": has_tools,
                "tool_probe": "passed" if has_tools else "not_run",
                "context_window": detail.get("context_window"),
                "max_output_tokens": detail.get("max_output_tokens"),
                "max_reference_images": detail.get("max_reference_images"),
                # Only for picture models: the tools of the picture editor.
                **({"image_edit_tools": list(detail["image_edit_tools"])}
                   if "image_output" in caps and isinstance(detail.get("image_edit_tools"), list) else {}),
                # How long the model's operator may keep the data, with the gateway's words to show.
                **({"data_retention": {**detail["data_retention"],
                                       "labels": dict(detail["data_retention"]["labels"])}}
                   if isinstance(detail.get("data_retention"), dict) else {}),
                **({"usage_estimate": dict(detail["usage_estimate"])}
                   if isinstance(detail.get("usage_estimate"), dict) else {}),
                "supported_reasoning_efforts": list(detail.get("supported_reasoning_efforts", [])),
                **({"default_reasoning_effort": detail["reasoning"]["default_effort"]}
                   if isinstance(detail.get("reasoning"), dict) and detail["reasoning"].get("default_effort")
                   else {}),
                "catalog_fallback": self._catalog_stale,
                "pricing": {
                    "currency": currency,
                    "input_per_1m": prices.get(f"input_per_1m_{suffix}", 0.0),
                    "output_per_1m": prices.get(f"output_per_1m_{suffix}", 0.0),
                    "input_per_1m_usd": prices.get("input_per_1m_usd", 0.0),
                    "output_per_1m_usd": prices.get("output_per_1m_usd", 0.0),
                    "cached_input_per_1m_usd": prices.get("cached_input_per_1m_usd", 0.0),
                    "per_image": prices.get(f"per_image_{suffix}", 0.0),
                    **({"per_reference_image": prices.get(f"per_reference_image_{suffix}")}
                       if "image_output" in caps else {}),
                    **({"per_kchar": audio_prices.get("per_kchar", 0.0),
                        "per_minute": audio_prices.get("per_minute_est", 0.0),
                        "per_second": audio_prices.get("per_second", 0.0)} if detail.get("audio") is not None else {}),
                },
            })
            size += _json_size(models[-1]) + 1
            if size > MAX_DISCOVERY_BYTES:
                models.pop()
                if not models:
                    raise KiraError("OUTPUT_LIMIT", "Kira Cloud model exceeds discovery size limit")
                result["next_cursor"] = f"{self._catalog_revision}:{offset + len(models)}"
                break
        return result

    async def _stream(
        self,
        body: Json,
        ctx: RunContext | None = None,
        item_id: str | None = None,
    ) -> tuple[Json, Json]:
        base, _token = self._require_service()
        ctx_model = ctx.session.get("model") if ctx and isinstance(ctx.session, dict) else None
        model_id = _model_name(str(body.get("model") or ctx_model or "kira-auto"))
        detail = await self._show(model_id)
        if ctx is not None and "audio_output" in detail.get("capabilities", []):
            message, terminal = await self._audio_turn(base, model_id, detail, ctx, item_id)
            # A voice model reads one message aloud: no conversation to break down.
            return message, {**terminal, "request_estimate": {}}
        if ctx is not None and "image_output" in detail.get("capabilities", []):
            return await self._image_turn(base, model_id, detail, body, ctx, item_id)
        return await self._exchange(base, model_id, detail, body, ctx, item_id)

    async def _image_turn(self, base: str, model_id: str, detail: Json, body: Json,
                          ctx: RunContext, item_id: str | None) -> tuple[Json, Json]:
        """One request to an image model: send a lean brief, keep the pictures it returns."""
        if any(isinstance(space, dict) and space.get("name") == "goal" for space in ctx.client_tools):
            # A goal advances through Kira's tools. An image model has none: every automatic
            # cycle would only produce, and charge, another picture.
            raise StreamError("In questa chat è attivo un obiettivo autonomo, che richiede un modello con "
                              "strumenti. Scegli un modello di testo, oppure crea le immagini in un'altra chat.")
        vision = "vision" in detail.get("capabilities", [])
        limit = detail.get("max_reference_images")
        limit = (limit if type(limit) is int else MAX_REFERENCE_IMAGES) if vision else 0
        references = list(ctx.image_inputs.get(ctx.run_id) or [])
        edit = ctx.image_edit if isinstance(ctx.image_edit, dict) else None
        if edit is not None:
            # An edit from Kira's editor: only with a tool the catalog turns on for this model,
            # and only with the pictures the editor attached. Checked before anything is sent.
            tool = edit.get("tool")
            if tool not in available_tools(detail.get("image_edit_tools"), vision=vision,
                                           limit=detail.get("max_reference_images")):
                raise StreamError(f"Lo strumento dell'editor scelto non è disponibile con il modello {model_id}: "
                                  "scegli un altro strumento o un altro modello.")
            if not references:
                raise StreamError("La modifica non ha le sue immagini: riaprila dall'editor e invia di nuovo.")
        # Checked here, before the service is called: nothing is generated or charged.
        if references and limit == 0:
            raise StreamError(f"Il modello Kira Cloud selezionato ({model_id}) non supporta allegati immagine")
        if len(references) > limit:
            allowed = "1 immagine" if limit == 1 else f"{limit} immagini"
            raise StreamError(f"Il modello Kira Cloud selezionato ({model_id}) accetta al massimo {allowed} di "
                              "riferimento per richiesta: rimuovi quelle in più e invia di nuovo.")
        brief = _image_brief(body.get("messages", []), ctx.prompt)
        if not brief:
            raise StreamError("Scrivi che cosa creare o modificare: un modello per immagini ha bisogno di una descrizione.")
        if not references and limit and ctx.generated_image_inputs is not None and edit is None:
            # No new attachment: the request continues from the last picture made in this chat.
            references = (await ctx.generated_image_inputs())[:limit]
        parts = [_attachment_image_part(part) for part in references]
        request = _ImageRequest(messages=[{"role": "user", "content": (
            [{"type": "text", "text": brief}, *parts] if parts else brief)}])
        if edit is not None:
            # An edit's format is the one chosen in the editor, never a ratio read in the text:
            # the user's words may hold other numbers.
            chosen = edit.get("aspect_ratio")
            ratio = chosen if isinstance(chosen, str) and chosen in _ASPECT_RATIOS else ""
        else:
            ratio = _requested_aspect_ratio(brief)
        if ratio:
            request.config["aspect_ratio"] = ratio
        tool_id = f"{item_id or ctx.run_id}:image"
        await ctx.emit("tool.started", {"tool_id": tool_id, "name": IMAGE_TOOL, "source": BACKEND, "arguments": {
            "model": model_id, "prompt": brief[:2000], "reference_images": len(references), **request.config,
            **({"edit": edit.get("tool")} if edit is not None else {})}})

        async def completed(result: Json) -> None:
            await ctx.emit("tool.completed", {"tool_id": tool_id, "name": IMAGE_TOOL, "result": result})

        try:
            message, terminal = await self._exchange(base, model_id, detail, body, ctx, item_id, request)
        except (httpx.HTTPError, StreamError) as exc:
            # A refusal before the answer carries its code; one reported inside it was noted while reading.
            code = getattr(exc, "code", "") or request.error_code
            reason = getattr(exc, "safe_detail", "") or str(exc)
            await completed({"ok": False, "error": {
                "code": code if isinstance(code, str) and code else "request_failed",
                "message": " ".join(str(reason).split())[:400]}})
            raise

        records: list[Json] = []
        previews: list[Json] = []
        failure = ""
        for url in request.received[:MAX_GENERATED_IMAGES]:
            match = _GENERATED_DATA_URL.match(url)
            if match is None or len(url) - match.end() > MAX_GENERATED_IMAGE_BASE64_CHARS:
                failure = failure or "Kira Cloud returned an image in an unsupported form"
                continue
            if ctx.save_generated_image is None:
                failure = failure or "Image storage is unavailable for this run"
                continue
            try:
                record = await ctx.save_generated_image(
                    base64.b64decode(url[match.end():], validate=True), match.group(1), tool_id)
            except (ValueError, KiraError) as exc:
                failure = failure or (str(exc) if isinstance(exc, KiraError) else "Kira Cloud returned an invalid image")
                continue
            preview = record.pop("preview", None)
            if isinstance(preview, dict):
                previews.append({**preview, "path": record.get("path", "")})
            records.append(record)
        result: Json = {"ok": bool(records) or not request.received, "count": len(records), "images": records}
        if records:
            result["path"] = records[0]["path"]
        if len(request.received) > MAX_GENERATED_IMAGES:
            result["omitted"] = len(request.received) - MAX_GENERATED_IMAGES
        if failure:
            # Some pictures may have been kept: then this is a remark, not the outcome.
            result["warning" if records else "error"] = {"code": "invalid_image", "message": failure[:400]}
        elif not request.received:
            result["notice"] = "The model answered without an image"
        await completed(result)
        if previews:
            # Private normalized copies: what the interface shows and a later edit starts from.
            message["attachments"] = previews
        return message, terminal

    async def _audio_turn(self, base: str, model_id: str, detail: Json, ctx: RunContext,
                          item_id: str | None) -> tuple[Json, Json]:
        """One request to a voice model: the message text is read aloud and kept as a file.

        Nothing else is sent: no instructions of Kira's agent, no project context, no earlier
        turns. The chat's voice choices (voice, language, speed, style) come from its settings.
        """
        if any(isinstance(space, dict) and space.get("name") == "goal" for space in ctx.client_tools):
            raise StreamError("In questa chat è attivo un obiettivo autonomo, che richiede un modello con "
                              "strumenti. Scegli un modello di testo, oppure fai leggere il testo in un'altra chat.")
        if ctx.image_inputs.get(ctx.run_id):
            raise StreamError("Un modello vocale legge solo il testo del messaggio: rimuovi le immagini allegate "
                              "e invia di nuovo.")
        spec = detail.get("audio")
        if not isinstance(spec, dict):
            raise StreamError(f"Il modello Kira Cloud selezionato ({model_id}) non è più disponibile come voce.")
        lang = self.account.language if self.account.language in LANGUAGES else "it"
        planned = voice.plan(spec, ctx.prompt.strip(), voice.options_for(model_id, ctx.settings.get("voice")),
                             lang=lang)
        problem = planned["problem"]
        if problem == "empty":
            raise StreamError("Scrivi il testo da leggere: un modello vocale legge ad alta voce il tuo messaggio.")
        if problem == "too_long":
            raise StreamError(f"Il testo da leggere ha {planned['chars']} caratteri: questo modello ne legge al "
                              f"massimo {planned['limit']} per messaggio. Dividilo in messaggi più brevi.")
        if problem == "dialogue_turns":
            raise StreamError(f"Il dialogo ha più di {planned['limit']} battute: dividilo in più messaggi.")
        if problem == "dialogue_voices":
            raise StreamError("Per il dialogo servono due voci diverse: scegline due nella barra Voce.")
        if problem == "instructions_too_long":
            raise StreamError(f"Le indicazioni di stile superano i {planned['limit']} caratteri: accorciale.")
        body: Json = {"model": model_id, **planned["body"]}
        names = {item["id"]: item["name"] for item in spec.get("voices", [])}
        chosen = ([turn["voice"] for turn in body["input"]] if isinstance(body["input"], list)
                  else [body["voice"]] if body.get("voice") else [])
        voices = list(dict.fromkeys(chosen))
        tool_id = f"{item_id or ctx.run_id}:audio"
        arguments: Json = {"model": model_id, "chars": planned["chars"], "text": ctx.prompt.strip()[:2000]}
        if voices:
            arguments["voice"] = ", ".join(names.get(item, item) for item in voices)
        for key in ("speed", "instructions"):
            if key in body:
                arguments[key] = body[key]
        if "options" in body:
            arguments["language"] = body["options"]["language"]
        if planned["dialogue"]:
            arguments["turns"] = planned["turns"]
        await ctx.emit("tool.started", {"tool_id": tool_id, "name": AUDIO_TOOL, "source": BACKEND,
                                        "arguments": arguments})

        async def completed(result: Json) -> None:
            await ctx.emit("tool.completed", {"tool_id": tool_id, "name": AUDIO_TOOL, "result": result})

        try:
            status_headers, data = await self._speech(base, body, ctx, model_id)
            kind = audio_type(data)
            if kind is None:
                raise StreamError("Kira Cloud ha restituito un audio non valido: non è stato salvato. Riprova.")
            if ctx.save_generated_audio is None:
                raise StreamError("Il salvataggio dell'audio non è disponibile per questa richiesta.")
            record = await ctx.save_generated_audio(data, kind[1], tool_id)
        except (httpx.HTTPError, StreamError, KiraError) as exc:
            code = getattr(exc, "code", "")
            reason = getattr(exc, "safe_detail", "") or str(exc)
            await completed({"ok": False, "error": {
                "code": code if isinstance(code, str) and code else "audio_failed",
                "message": " ".join(str(reason).split())[:400]}})
            if isinstance(exc, KiraError):
                raise StreamError(str(exc)) from exc
            raise

        def header_number(name: str) -> float | None:
            raw = status_headers.get(name.lower(), "")
            with contextlib.suppress(ValueError):
                value = float(raw)
                if value == value and 0 <= value < 1e7:
                    return value
            return None

        seconds = header_number("X-Kira-Audio-Seconds") or float(record.get("seconds") or 0.0)
        cost_eur = header_number("X-Kira-Cost-EUR")
        cost_usd = header_number("X-Kira-Cost-USD")
        used_voice = status_headers.get("x-kira-voice", "")[:100] or (voices[0] if len(voices) == 1 else "")
        voice_label = (", ".join(names.get(item, item) for item in voices) if len(voices) > 1
                       else names.get(used_voice, used_voice))
        counted = header_number("X-Kira-Input-Chars")
        clip: Json = {
            **{key: record[key] for key in ("path", "name", "in_project", "mime", "bytes", "sha256") if key in record},
            "seconds": round(seconds, 3), "model": model_id, "model_name": detail.get("name") or model_id,
            "voice": voice_label[:200], "chars": int(counted) if counted is not None else planned["chars"],
            "ai_generated": status_headers.get("x-kira-ai-generated", "") == "1",
        }
        if cost_eur is not None:
            clip["cost_eur"] = round(cost_eur, 6)
        if cost_usd is not None:
            clip["cost_usd"] = round(cost_usd, 6)
        if status_headers.get("x-kira-free-lane", "") == "1" or (spec.get("free_lane") and cost_eur == 0):
            clip["free_lane"] = True
        quota_used = _quota_fields(status_headers, headers=True)
        if "quota_month_pct" in quota_used:
            clip["quota_month_pct"] = quota_used["quota_month_pct"]
        await completed({"ok": True, **clip})
        refresh = asyncio.get_running_loop().create_task(self.account.refresh_if_stale())
        refresh.add_done_callback(lambda task: task.cancelled() or task.exception())
        terminal: Json = {"done": True, "done_reason": "stop", "prompt_eval_count": None,
                          "cached_input_tokens": None, "eval_count": None, "reasoning_output_tokens": None,
                          "total_tokens": None, "max_output_tokens": 0, "tool_input_incomplete": False}
        if cost_usd is not None:
            terminal["charged_usd"] = cost_usd
        if cost_eur is not None and self._account_currency() == "EUR":
            terminal["charged_eur"] = round(cost_eur, 6)
        terminal.update(quota_used)
        return {"role": "assistant", "content": "", "audio": clip}, terminal

    def _account_currency(self) -> str:
        return "USD" if str(self.account.status().get("currency") or "").upper() == "USD" else "EUR"

    async def _speech(self, base: str, body: Json, ctx: RunContext, model_id: str) -> tuple[dict[str, str], bytes]:
        """POST one speech request; retry only what the service reports as safe to retry."""
        retries = 0
        waiting_notice_sent = False
        headers = {**self.account.headers(), "Accept": "audio/wav, audio/mpeg, application/json"}

        async def fetch() -> tuple[int, dict[str, str], bytes]:
            async with self.client.stream(
                    "POST", f"{base}/audio/speech", json=body, headers=headers,
                    timeout=httpx.Timeout(AUDIO_READ_TIMEOUT, connect=20.0)) as response:
                limit = 65_536 if response.status_code >= 400 else MAX_AUDIO_BYTES
                received = bytearray()
                async for chunk in response.aiter_bytes():
                    received.extend(chunk)
                    if len(received) > limit:
                        if response.status_code >= 400:
                            break
                        raise StreamError("L'audio restituito da Kira Cloud supera la dimensione consentita.")
                kept = {key.lower(): value for key, value in response.headers.items()
                        if key.lower().startswith("x-kira-") or key.lower() == "content-type"}
                if response.status_code >= 400:
                    code, message, extra = _service_error(response, bytes(received[:65_536]))
                    raise KiraCloudHTTPError(response, code, message, extra)
                return response.status_code, kept, bytes(received)

        while True:
            request = asyncio.ensure_future(fetch())
            stop = asyncio.ensure_future(ctx.cancel.wait())
            try:
                await asyncio.wait({request, stop}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                stop.cancel()
            if not request.done():
                # Closing the connection before the audio is ready cancels it upstream: nothing is charged.
                request.cancel()
                with contextlib.suppress(BaseException):
                    await request
                raise asyncio.CancelledError
            try:
                _status, kept, data = request.result()
                return kept, data
            except KiraCloudHTTPError as exc:
                if exc.code == "invalid_token":
                    self.account.expire()
                    raise KiraCloudAuthError(exc.safe_detail) from exc
                if exc.code in _RETRYABLE_CODES and retries < len(self._backoff_delays):
                    delay = self._backoff_delays[retries]
                    retries += 1
                    if exc.code == "too_many_concurrent" and not waiting_notice_sent:
                        waiting_notice_sent = True
                        await ctx.emit("backend.notice", {"message": exc.safe_detail, "model": model_id})
                    if await _cancelable_sleep(delay, ctx):
                        continue
                    raise asyncio.CancelledError from exc
                raise
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                # Nothing reached the service: sending again cannot produce a second audio.
                if retries < len(self._backoff_delays):
                    delay = self._backoff_delays[retries]
                    retries += 1
                    if await _cancelable_sleep(delay, ctx):
                        continue
                    raise asyncio.CancelledError from exc
                raise StreamError("Impossibile contattare Kira Cloud. Controlla la connessione e riprova.") from exc
            except httpx.TimeoutException as exc:
                raise StreamError(f"Il modello {model_id} su Kira Cloud non ha consegnato l'audio in tempo. "
                                  "Riprova tra poco.") from exc
            except httpx.TransportError as exc:
                raise StreamError("La connessione con Kira Cloud si è interrotta durante l'audio. Riprova.") from exc

    async def voice_estimate(self, model_id: str, text: str, saved: Any) -> Json:
        """The service's own estimate for reading `text` with the chat's voice choices.

        Nothing is held or charged and no model is called (`estimate_only`). Returns {} when the
        text cannot be sent as it is (empty, too long): the interface says why on its own.
        """
        base, _token = self._require_service()
        detail = await self._show(model_id)
        spec = detail.get("audio")
        if not isinstance(spec, dict):
            return {}
        lang = self.account.language if self.account.language in LANGUAGES else "it"
        planned = voice.plan(spec, text.strip(), voice.options_for(model_id, saved), lang=lang)
        if planned["problem"] or planned["body"] is None:
            return {}
        response = await self.client.post(
            f"{base}/audio/speech", json={"model": model_id, **planned["body"], "estimate_only": True},
            headers=self.account.headers(), timeout=ESTIMATE_TIMEOUT)
        if response.status_code == 401:
            self.account.expire()
            raise KiraCloudAuthError("Sessione Kira Cloud scaduta. Accedi di nuovo dal pannello Modelli.")
        if response.status_code != 200 or len(response.content) > 65_536:
            code, message, _extra = _service_error(response, response.content[:65_536])
            return {"error": {"code": code, "message": message}}
        payload = _mapping(response.json())
        if payload.get("object") != "audio.estimate":
            return {}
        result: Json = {key: round(_price(payload, key), 6) for key in (
            "cost_eur_est", "cost_usd_est", "max_cost_eur", "max_cost_usd", "seconds_est")}
        result.update(billable_units=_count(payload.get("billable_units")),
                      free_lane=payload.get("free_lane") is True,
                      over_request_cap=payload.get("over_request_cap") is True)
        return result

    async def _exchange(self, base: str, model_id: str, detail: Json, body: Json,
                        ctx: RunContext | None, item_id: str | None,
                        image: _ImageRequest | None = None) -> tuple[Json, Json]:
        caps = detail.get("capabilities", [])
        vision = "vision" in caps
        window_tokens = int(detail.get("context_window") or 128_000)
        max_context_chars = min(MAX_CONTEXT_CHARS, max(60_000, int(window_tokens * 1.8)))
        image_inputs = ctx.image_inputs if ctx else {}
        source: Any = []
        compacted: list[Json] | None = None
        if image is not None:
            messages, system_text = image.messages, ""
        else:
            raw_source = body.get("messages", [])
            has_image_attachments = bool(ctx is not None and ctx.image_inputs.get(ctx.run_id))
            if has_image_attachments and ctx is not None:
                if not vision:
                    raise StreamError(f"Il modello Kira Cloud selezionato ({model_id}) non supporta allegati immagine")
                source = _bind_active_prompt(raw_source, ctx)
            else:
                source = raw_source
            compacted = _compact_messages(source, max_chars=max_context_chars)
            messages, system_text = _chat_messages(compacted, image_inputs, vision=vision)
            if body.get("format"):
                system_text += ("\nReturn one JSON object matching this schema, with no surrounding text: "
                                + json.dumps(body["format"]))

        requested_max = body.get("max_tokens", DEFAULT_REQUEST_MAX_TOKENS)
        if not isinstance(requested_max, int) or isinstance(requested_max, bool) or requested_max <= 0:
            requested_max = DEFAULT_REQUEST_MAX_TOKENS
        max_tokens = min(requested_max, int(detail.get("max_output_tokens") or DEFAULT_REQUEST_MAX_TOKENS),
                         max(1024, window_tokens // 4))
        if ctx:
            byte_limit = ctx.settings.get("max_output_bytes")
            if type(byte_limit) is int and byte_limit > 0:
                max_tokens = min(max_tokens, max(256, byte_limit // 4))

        effort = ctx.settings.get("reasoning_effort") if ctx else body.get("reasoning_effort")
        effort_str = effort.strip().lower() if isinstance(effort, str) else ""
        think = body.get("think")
        reasoning_cfg: Json | None = None
        if detail.get("supports_reasoning"):
            # The model's levels (gateway 1.7.0+); without them the request is sent as before.
            # The rules match the gateway's own: "off" where reasoning cannot be turned off runs
            # at the lowest level (or the model default), any other level goes to the nearest one.
            block = detail.get("reasoning") if isinstance(detail.get("reasoning"), dict) else None
            efforts = list(block["efforts"]) if block else []
            if think is False or think in OFF_VALUES or effort_str in OFF_VALUES:
                if block is None or block["can_disable"]:
                    reasoning_cfg = {"enabled": False}
                elif efforts:
                    reasoning_cfg = {"effort": efforts[0]}
            elif effort_str in {"minimal", "low", "medium", "high", "xhigh", "max"}:
                reasoning_cfg = {"effort": nearest_effort(effort_str, efforts)}
            elif think is True:
                reasoning_cfg = {"enabled": True}

        temperature: float | int | None = None
        options = body.get("options")
        if detail.get("supports_temperature") and isinstance(options, dict):
            temp = options.get("temperature")
            if isinstance(temp, (int, float)) and not isinstance(temp, bool):
                temperature = temp

        tools = body.get("tools", [])
        tool_defs: list[Json] = []
        if isinstance(tools, list) and tools and "tools" in caps:
            tool_defs = [
                {"type": "function", "function": {
                    "name": item["function"]["name"],
                    "description": item["function"].get("description", ""),
                    "parameters": item["function"].get("parameters", {"type": "object"}),
                }}
                for item in tools
                if isinstance(item, dict) and isinstance(item.get("function"), dict)
            ]

        def breakdown(sent: list[Json] | None) -> Json | None:
            if sent is None:
                return None
            return estimate_request(sent, tool_defs, prompt=ctx.prompt if ctx else "",
                                    parts=ctx.supplied_parts if ctx else (),
                                    run_images=image_inputs if vision else {})

        request_estimate = breakdown(compacted)
        session_id = str(ctx.session.get("id") or "")[:256] if ctx and isinstance(ctx.session, dict) else ""
        use_cache = bool(detail.get("supports_prompt_cache")) and image is None
        use_temperature = temperature is not None
        # Claude caches only where a breakpoint says so: mark the stable context and the end
        # of the history, which the next turn repeats (see request_layout).
        explicit_breakpoints = "claude" in f"{detail.get('family') or ''} {model_id}".lower()
        # How long those breakpoints ask to be kept: 5 minutes, or an hour after a pause,
        # chosen at this message's first request (see request_layout.choose_cache_ttl).
        cache_ttl = message_cache_ttl(ctx) if use_cache and explicit_breakpoints else ""

        def build_request(cur_messages: list[Json], cur_max_tokens: int) -> Json:
            req_messages: list[Json] = []
            if system_text:
                req_messages.append({"role": "system", "content": system_text})
            req_messages.extend(mark_cache_breakpoints(cur_messages, stable_context=True, ttl=cache_ttl)
                                if cache_ttl else cur_messages)
            request: Json = {"model": model_id, "messages": req_messages,
                             "max_tokens": cur_max_tokens, "stream": True}
            if image is not None:
                # A picture is not bounded in text tokens: the service sizes and charges it as a whole.
                del request["max_tokens"]
                if image.config:
                    request["image_config"] = dict(image.config)
            if session_id:
                request["session_id"] = session_id
            if use_cache:
                # The request-level marker stays at 5 minutes, after any 1-hour breakpoint: it
                # covers the end of the request, which changes with every message.
                request["cache_control"] = {"type": "ephemeral"}
            if tool_defs:
                request["tools"] = tool_defs
            if reasoning_cfg is not None:
                request["reasoning"] = reasoning_cfg
            if use_temperature and temperature is not None:
                request["temperature"] = temperature
            return request

        def request_headers() -> dict[str, str]:
            headers = self.account.headers()
            if model_id == ECO_MODEL and self.account.eco_overflow_active():
                # The user agreed: once today's Kira Eco is over, it goes on with the month's quota.
                headers[ECO_OVERFLOW_HEADER] = "1"
            return headers

        summary_item_id = f"{item_id}:summary" if item_id else None
        summary_status_emitted = False
        retries = 0
        overflow_retried = False
        param_fallback_retried = False
        waiting_notice_sent = False
        first_token_deadline = self._first_token_timeout or (
            IMAGE_FIRST_TOKEN_TIMEOUT if image is not None else DEFAULT_FIRST_TOKEN_TIMEOUT)
        limit = int(ctx.settings.get("max_output_bytes", 4 * 1024 * 1024)) if ctx else 65_536
        record_limit = MAX_IMAGE_STREAM_RECORD_BYTES if image is not None else 8_388_608
        stream_limit = MAX_IMAGE_STREAM_BYTES if image is not None else limit * 2 + MAX_IMAGE_BASE64_CHARS

        text = ""
        thought_text = ""
        reasoning_state = ""
        fragmented_calls: dict[int, Json] = {}
        input_tokens: int | None = None
        cached_input_tokens: int | None = None
        output_tokens: int | None = None
        reasoning_output_tokens: int | None = None
        charged_usd: float | None = None
        charged_eur: float | None = None
        quota_used: Json = {}
        total_tokens: int | None = None
        finish_reason = ""
        request_started_at = clock()
        while True:
            text = ""
            thought_text = ""
            reasoning_state = ""
            fragmented_calls = {}
            input_tokens = None
            cached_input_tokens = None
            output_tokens = None
            reasoning_output_tokens = None
            total_tokens = None
            finish_reason = ""
            total_bytes = 0
            received = False
            accepted = False
            quota_used = {}
            if image is not None:
                image.received = []
                image.error_code = ""
            try:
                # The attempt that answers is the one that read or wrote the cache.
                request_started_at = clock()
                async with self.client.stream(
                    "POST",
                    f"{base}/chat/completions",
                    json=build_request(messages, max_tokens),
                    headers=request_headers(),
                    timeout=httpx.Timeout(300.0, connect=20.0, read=max(30.0, first_token_deadline + 15.0)),
                ) as response:
                    if response.status_code >= 400:
                        error_body = bytearray()
                        async for chunk in response.aiter_bytes():
                            error_body.extend(chunk[: max(0, 65_537 - len(error_body))])
                            if len(error_body) > 65_536:
                                break
                        code, detail_message, error_extra = _service_error(response, bytes(error_body[:65_536]))
                        if code == "invalid_token":
                            self.account.expire()
                            raise KiraCloudAuthError(detail_message)
                        if code in ("context_length_exceeded", "request_too_large"):
                            # Too long for the model, or more expensive than the plan allows for a
                            # single request: compact harder and try once more.
                            if overflow_retried or image is not None:
                                raise KiraCloudContextOverflow(detail_message)
                            overflow_retried = True
                            compacted = _compact_messages(source, max_chars=max(24_000, max_context_chars // 2))
                            messages, _ = _chat_messages(compacted, image_inputs, vision=vision)
                            request_estimate = breakdown(compacted)
                            max_tokens = min(max_tokens, 4096)
                            continue
                        if code == "invalid_request" and not param_fallback_retried and (use_cache or use_temperature):
                            param_fallback_retried = True
                            use_cache = False
                            use_temperature = False
                            continue
                        if code in _RETRYABLE_CODES and retries < len(self._backoff_delays):
                            delay = self._backoff_delays[retries]
                            retries += 1
                            if code == "too_many_concurrent" and ctx is not None and not waiting_notice_sent:
                                waiting_notice_sent = True
                                await ctx.emit("backend.notice", {"message": detail_message, "model": model_id})
                            if await _cancelable_sleep(delay, ctx):
                                continue
                        raise KiraCloudHTTPError(response, code, detail_message, error_extra)

                    accepted = True
                    # What this request took from the quota; the stream's last usage record,
                    # written once the answer is complete, has the final word.
                    quota_used = _quota_fields(response.headers, headers=True)
                    stream_started_at = time.monotonic()
                    data_lines: list[str] = []
                    async for line in response.aiter_lines():
                        if ctx is not None and ctx.cancel.is_set():
                            raise asyncio.CancelledError
                        if len(line) > record_limit or len(line.encode("utf-8")) > record_limit:
                            raise StreamError("Kira Cloud stream record exceeds size limit")
                        if line.startswith(":"):
                            # Keep-alive while the model prepares its answer: bound the wait.
                            if not received and time.monotonic() - stream_started_at >= first_token_deadline:
                                raise _FirstTokenStall("first token deadline exceeded")
                            continue
                        if line.startswith("data:"):
                            data_lines.append(line[5:].lstrip())
                            continue
                        if line or not data_lines:
                            continue
                        raw = "\n".join(data_lines)
                        data_lines.clear()
                        if raw.strip() == "[DONE]":
                            break
                        total_bytes += len(raw.encode("utf-8"))
                        if total_bytes > stream_limit:
                            raise StreamError("Kira Cloud response exceeded configured output limit")
                        try:
                            record = json.loads(raw)
                        except ValueError as exc:
                            raise StreamError("Kira Cloud emitted an invalid stream record") from exc
                        if not isinstance(record, dict):
                            continue
                        error = record.get("error")
                        if isinstance(error, dict):
                            err_message = " ".join(str(error.get("message") or "").split())[:400] or (
                                "Kira Cloud ha interrotto la risposta. Riprova.")
                            if image is not None and isinstance(error.get("code"), str):
                                image.error_code = error["code"][:64]
                            if not received and error.get("code") in _RETRYABLE_CODES:
                                raise _FirstTokenStall(err_message)
                            raise StreamError(err_message)

                        usage = record.get("usage")
                        if isinstance(usage, dict):
                            if isinstance(usage.get("prompt_tokens"), int):
                                input_tokens = usage["prompt_tokens"]
                            if isinstance(usage.get("completion_tokens"), int):
                                output_tokens = usage["completion_tokens"]
                            if isinstance(usage.get("total_tokens"), int):
                                total_tokens = usage["total_tokens"]
                            reported = usage.get("cost_usd")
                            if isinstance(reported, (int, float)) and not isinstance(reported, bool) and reported >= 0:
                                charged_usd = float(reported)
                            reported_eur = usage.get("cost_eur")
                            if (isinstance(reported_eur, (int, float)) and not isinstance(reported_eur, bool)
                                    and reported_eur >= 0):
                                charged_eur = float(reported_eur)
                            quota_used.update(_quota_fields(usage, headers=False))
                            prompt_details = usage.get("prompt_tokens_details")
                            if isinstance(prompt_details, dict) and isinstance(prompt_details.get("cached_tokens"), int):
                                cached_input_tokens = prompt_details["cached_tokens"]
                            completion_details = usage.get("completion_tokens_details")
                            if isinstance(completion_details, dict) and isinstance(
                                    completion_details.get("reasoning_tokens"), int):
                                reasoning_output_tokens = completion_details["reasoning_tokens"]

                        choices = record.get("choices")
                        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                            continue
                        choice = choices[0]
                        if isinstance(choice.get("finish_reason"), str) and choice["finish_reason"]:
                            finish_reason = choice["finish_reason"]
                        delta = choice.get("delta")
                        if not isinstance(delta, dict):
                            continue
                        if isinstance(delta.get("reasoning_state"), str) and delta["reasoning_state"]:
                            reasoning_state = delta["reasoning_state"]

                        reasoning_delta = delta.get("reasoning")
                        if isinstance(reasoning_delta, str) and reasoning_delta:
                            received = True
                            thought_text += reasoning_delta
                            if ctx and summary_item_id:
                                if not summary_status_emitted:
                                    summary_status_emitted = True
                                    await ctx.emit("reasoning.summary.status", {
                                        "source": "provider_summary", "provider": BACKEND, "status": "requested"})
                                await ctx.emit("reasoning.summary.delta", {
                                    "source": "provider_summary", "provider": BACKEND,
                                    "item_id": summary_item_id, "content": reasoning_delta})

                        content_delta = delta.get("content")
                        if isinstance(content_delta, str) and content_delta:
                            received = True
                            text += content_delta
                            if ctx:
                                await ctx.emit("message.delta", {"content": content_delta, "item_id": item_id})

                        image_deltas = delta.get("images")
                        if image is not None and isinstance(image_deltas, list) and image_deltas:
                            received = True
                            for entry in image_deltas:
                                url = _mapping(_mapping(entry).get("image_url")).get("url")
                                if isinstance(url, str) and url:
                                    image.received.append(url)

                        call_deltas = delta.get("tool_calls")
                        if isinstance(call_deltas, list) and call_deltas:
                            received = True
                            for call in call_deltas:
                                if not isinstance(call, dict):
                                    continue
                                index = call.get("index", 0)
                                if not isinstance(index, int):
                                    index = 0
                                entry = fragmented_calls.setdefault(index, {
                                    "id": f"kira-{index}", "type": "function",
                                    "function": {"name": "", "arguments": ""}})
                                if isinstance(call.get("id"), str) and call["id"]:
                                    entry["id"] = call["id"]
                                fn_delta = call.get("function")
                                if isinstance(fn_delta, dict):
                                    if isinstance(fn_delta.get("name"), str) and fn_delta["name"]:
                                        entry["function"]["name"] += fn_delta["name"]
                                    if isinstance(fn_delta.get("arguments"), str) and fn_delta["arguments"]:
                                        entry["function"]["arguments"] += fn_delta["arguments"]
                    break
            except (_FirstTokenStall, httpx.TimeoutException, httpx.TransportError) as stall:
                reported = isinstance(stall, _FirstTokenStall) and str(stall) != "first token deadline exceeded"
                # A picture is prepared and charged as a whole. Once the service has accepted the
                # request, silence does not prove that nothing was made: only a failure the service
                # reports itself is sent again.
                resend = image is None or not accepted or reported
                if not received and resend and retries < len(self._backoff_delays):
                    delay = self._backoff_delays[retries]
                    retries += 1
                    if await _cancelable_sleep(delay, ctx):
                        continue
                if reported:
                    raise StreamError(str(stall)) from stall
                raise StreamError(
                    f"Il modello {model_id} su Kira Cloud non ha risposto in tempo. Riprova tra poco."
                ) from stall

        if ctx and summary_item_id and thought_text:
            await ctx.emit("reasoning.summary.completed", {
                "source": "provider_summary", "provider": BACKEND,
                "item_id": summary_item_id, "content": thought_text})

        tool_calls: list[Json] = []
        incomplete_tool_input = False
        for index in sorted(fragmented_calls):
            raw_call = fragmented_calls[index]
            fn_name = raw_call["function"].get("name", "")
            raw_args = raw_call["function"].get("arguments", "")
            if not fn_name:
                continue
            if finish_reason == "length":
                incomplete_tool_input = True
                continue
            parsed_args: Any = {}
            if raw_args.strip():
                try:
                    parsed_args = json.loads(raw_args)
                except ValueError:
                    incomplete_tool_input = True
                    continue
            if not isinstance(parsed_args, dict):
                incomplete_tool_input = True
                continue
            tool_calls.append({"id": raw_call["id"], "type": "function",
                               "function": {"name": fn_name, "arguments": parsed_args}})
        if incomplete_tool_input:
            tool_calls.clear()

        # Some models occasionally write a tool call into the visible text instead of returning it
        # as a structured call. Recover it when it names an offered tool; otherwise report the turn
        # as incomplete rather than presenting the markup as a finished answer.
        if not tool_calls and not incomplete_tool_input and _LEAKED_ARG.search(text):
            offered = {str(_mapping(tool.get("function")).get("name") or "")
                       for tool in body.get("tools", []) if isinstance(tool, dict)}
            text, recovered = _recover_leaked_tool_calls(text, offered)
            if recovered:
                tool_calls.extend(recovered)
            else:
                incomplete_tool_input = True

        if (not text.strip() and not tool_calls and thought_text.strip()
                and not (image is not None and image.received)):
            text = thought_text.strip()
            if ctx:
                await ctx.emit("message.delta", {"content": text, "item_id": item_id})

        message: Json = {"role": "assistant", "content": text}
        if tool_calls:
            message["tool_calls"] = tool_calls
        if reasoning_state:
            message["reasoning_state"] = reasoning_state

        # The balance changed: refresh it in the background, at most once per interval.
        refresh = asyncio.get_running_loop().create_task(self.account.refresh_if_stale())
        refresh.add_done_callback(lambda task: task.cancelled() or task.exception())

        done_reason = (
            "tool_use" if tool_calls
            else "tool_input_incomplete" if incomplete_tool_input
            else "length" if finish_reason == "length"
            else finish_reason or "stop"
        )
        terminal: Json = {
            "done": True,
            "done_reason": done_reason,
            "prompt_eval_count": input_tokens,
            "cached_input_tokens": cached_input_tokens,
            "eval_count": output_tokens,
            "reasoning_output_tokens": reasoning_output_tokens,
            "total_tokens": total_tokens,
            "max_output_tokens": max_tokens,
            "tool_input_incomplete": incomplete_tool_input,
            "request_started_at": request_started_at,
        }
        if cache_ttl:
            terminal["cache_ttl"] = cache_ttl
        # A picture request sends a brief, not the conversation: nothing to break down. The
        # estimate always describes the request this count belongs to (a retry that compacts
        # re-measures it), so the provider's count of that one request goes with it.
        terminal["request_estimate"] = counted_by_provider(request_estimate, input_tokens) or {}
        if charged_usd is not None:
            # The service reports what it actually charged; the UI shows this, not an estimate.
            terminal["charged_usd"] = charged_usd
        if charged_eur is not None and self._account_currency() == "EUR":
            # Shown as the chat's cost in euro, the currency of the account's balance.
            terminal["charged_eur"] = charged_eur
        # An account counted by quota: what the request took, in percent, shown instead of euro.
        terminal.update(quota_used)
        return message, terminal
