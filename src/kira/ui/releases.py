"""Kira's releases without Qt: the latest release, this system's file, a verified download.

The window's updater (:mod:`kira.ui.updates`) and Kira Terminal (``kira update``) share
this module. A package install follows the public releases: the file for this system and
this edition is downloaded, the signature of SHA256SUMS is checked with the key built into
Kira, then its checksum. Kira Desktop only ever takes ``kira-desktop_…`` files and Kira
Terminal alone only ``kira-terminal_…`` files. The telemetry ping, the diagnostic reports
and the feedback of the window are here too, for the same reason: no Qt.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import ipaddress
import json
import lzma
import math
import os
import re
import shutil
import subprocess
import sys
import uuid
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

import kira
from kira import __version__
from kira.domain import edition as editions
from kira.domain import windows_delta
from kira.domain.edition import DESKTOP, TERMINAL
from kira.domain.package_identity import package_identity
from kira.domain.paths import Paths
from kira.service.redaction import Redactor
from kira.ui.presentation import tr

Json = dict[str, Any]
REPOSITORY = "antosec00/kira-desktop"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
TELEMETRY_BASE_URL = "https://kira-desktop-telemetry.kiradesktop.workers.dev"
# The public half of the release signing key; the private half signs SHA256SUMS
# in the release workflow. packaging/release-signing-key.pub.pem holds the same key.
RELEASE_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEA+ZJge2G6enp6/wEHzfYJFwB3tW6aeHHpBvdt3Sh3PxY=
-----END PUBLIC KEY-----
"""
#: Kira Desktop's file in a release, by system (the key of ubuntu_version()).
PACKAGE_ASSETS = {
    "24.04": "kira-desktop_ubuntu24.04_amd64.deb",
    "26.04": "kira-desktop_ubuntu26.04_amd64.deb",
    "windows": "kira-desktop_windows_amd64_setup.exe",
}
#: Kira Terminal alone's files, by system: the names published, without the version like
#: Kira Desktop's (a name of a file not published is never accepted).
TERMINAL_ASSETS = {
    "24.04": ("kira-terminal_ubuntu24.04_amd64.deb",),
    "26.04": ("kira-terminal_ubuntu26.04_amd64.deb",),
    "windows": ("kira-terminal_windows_amd64_setup.exe",),
}
#: The first part of every file name of an edition: a file of the other edition is never taken.
EDITION_PREFIX = {DESKTOP: "kira-desktop_", TERMINAL: "kira-terminal_"}
# The Python each Ubuntu package is built for: the fallback on other Debian-based systems.
PYTHON_PACKAGES = {(3, 12): "24.04", (3, 14): "26.04"}
MAX_PACKAGE_BYTES = 512 * 1024 * 1024
MAX_RELEASE_BYTES = 1024 * 1024
MAX_SMALL_BYTES = 64 * 1024
_HTTP_CHUNK_BYTES = 64 * 1024
MAX_NOTES_CHARS = 4000


class UpdateError(Exception):
    """A failed update step; the message is shown to the user."""


def parse_version(text: Any) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", str(text or "").strip())
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def install_kind(module_file: Path | None = None) -> tuple[str, Path | None]:
    """'package' for an installation (its folder: the launcher's), 'source' in a git checkout, else 'other'."""
    if module_file is None and getattr(sys, "frozen", False):
        return "package", Path(sys.executable).resolve().parent
    package_dir = Path(module_file or kira.__file__).resolve().parent
    root, installed, _launcher = editions._locate(package_dir)
    if installed:
        return "package", root
    for root in package_dir.parents:
        pyproject = root / "pyproject.toml"
        if pyproject.is_file() and (root / ".git").exists():
            try:
                if 'name = "kira-desktop"' in pyproject.read_text(encoding="utf-8"):
                    return "source", root
            except (OSError, UnicodeError):
                pass
            break
    return "other", None


def macos_package(kind: str | None = None) -> bool:
    """The macOS preview bundle has no automatic update channel. Source checkouts keep git."""
    return sys.platform == "darwin" and (kind if kind is not None else install_kind()[0]) == "package"


def ubuntu_version(os_release: Path = Path("/etc/os-release"),
                   python: tuple[int, int] | None = None) -> str:
    """The key of this system's package in PACKAGE_ASSETS, or a value that names none.

    A supported Ubuntu release names its package directly. Any other system where the
    package is installed (Debian, Kali, Mint and similar) gets the package built for the
    Python that runs Kira, the requirement each package declares; apt still refuses the
    installation when another declared dependency is missing.
    """
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        # A private Python 3.12 or 3.14 does not imply a compatible Ubuntu package.
        return "macos"
    fields: dict[str, str] = {}
    try:
        for line in os_release.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip().strip('"')
    except (OSError, UnicodeError):
        pass
    version = ""
    if fields.get("ID") == "ubuntu" or "ubuntu" in fields.get("ID_LIKE", "").split():
        version = fields.get("VERSION_ID", "")
    if version in PACKAGE_ASSETS:
        return version
    running = python if python is not None else (sys.version_info[0], sys.version_info[1])
    return PYTHON_PACKAGES.get(running, version)


def verified_checksums(sums: bytes, signature: bytes, public_key_pem: str | None = None) -> dict[str, str]:
    """The checksums of a release, only when their signature is valid."""
    key = load_pem_public_key((public_key_pem or RELEASE_PUBLIC_KEY).encode())
    if not isinstance(key, Ed25519PublicKey):
        raise UpdateError(tr("La chiave di verifica degli aggiornamenti non è valida."))
    try:
        key.verify(signature, sums)
    except InvalidSignature as error:
        raise UpdateError(tr("La firma dell'aggiornamento non è valida: non installo nulla.")) from error
    result: dict[str, str] = {}
    for line in sums.decode("utf-8", "replace").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})\s+\*?(\S+)", line.strip())
        if match:
            result[match[2]] = match[1]
    return result


def plain_notes(markdown: str) -> str:
    """Release notes as readable plain text: no heading marks, link targets or emphasis."""
    lines = []
    for line in markdown.replace("\r\n", "\n").splitlines():
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", line)
        line = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"(\*\*|__|`)", "", line)
        lines.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:MAX_NOTES_CHARS]


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


#: ``KIRA_NETWORK=local`` keeps Kira's releases, ping and reports on this computer (the tests set it).
NETWORK_ENV = "KIRA_NETWORK"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def local_network_only() -> bool:
    """True with ``KIRA_NETWORK=local``: the one place that reads it.

    Then :func:`http_client` refuses every host that is not this computer, and the automatic
    checks (the window's ping and update check, the terminal's daily notice) do not start.
    """
    return os.environ.get(NETWORK_ENV, "").strip().casefold() == "local"


def _loopback(host: str) -> bool:
    host = host.strip("[]").casefold()
    if host in _LOCAL_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _LocalOnlyTransport(httpx.HTTPTransport):
    """Refuses, before any lookup or connection, a request for a host that is not this computer."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if not _loopback(request.url.host):
            raise httpx.ConnectError(f"KIRA_NETWORK=local: no connection to {request.url.host}", request=request)
        return super().handle_request(request)


def http_client(*, timeout: float | None = None) -> httpx.Client:
    """Kira's client for releases, downloads, the ping and the reports: the only way they reach the network.

    ``timeout`` bounds every phase of a request (connection, each read) for a quick check.
    """
    limits = httpx.Timeout(timeout) if timeout is not None else httpx.Timeout(30.0, connect=10.0)
    transport = _LocalOnlyTransport() if local_network_only() else None
    return httpx.Client(timeout=limits, follow_redirects=True, transport=transport,
                        headers={"User-Agent": f"Kira-Desktop/{__version__}",
                                 "Accept": "application/vnd.github+json"})


def releases_url() -> str:
    """GitHub, or a test or mirror release endpoint; the built-in key still decides what installs."""
    return os.environ.get("KIRA_UPDATE_RELEASE_URL") or RELEASES_API


def telemetry_base_url() -> str:
    """Privacy-first Cloudflare Worker endpoint for anonymous version ping and 1-click crash reports."""
    return (os.environ.get("KIRA_TELEMETRY_URL") or TELEMETRY_BASE_URL).rstrip("/")


def detect_os_platform(osrelease: Path = Path("/proc/sys/kernel/osrelease")) -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if os.environ.get("WSL_DISTRO_NAME"):
        return "wsl2"
    try:
        if "microsoft" in osrelease.read_text(encoding="utf-8", errors="ignore").lower():
            return "wsl2"
    except OSError:
        pass
    return "linux"


def installation_id(data_dir: Path) -> str:
    """A random local UUIDv4 stored privately (0600) in data_dir/installation_id."""
    path = data_dir / "installation_id"
    try:
        if path.is_file() and not path.is_symlink():
            existing = path.read_text(encoding="utf-8").strip().lower()
            parsed = uuid.UUID(existing, version=4)
            if str(parsed) == existing:
                return existing
    except (OSError, ValueError):
        pass
    generated = str(uuid.uuid4())
    try:
        data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(generated + "\n")
    except OSError:
        pass
    return generated


def ping_telemetry(data_dir: Path, kind: str, *, client: httpx.Client | None = None) -> bool:
    """Send an anonymous daily installation ping (UUIDv4, version, OS, install kind)."""
    url = f"{telemetry_base_url()}/v1/releases/latest"
    params = {
        "id": installation_id(data_dir),
        "v": __version__,
        "os": detect_os_platform(),
        "kind": kind if kind in {"package", "source"} else "other",
    }
    try:
        with contextlib.nullcontext(client) if client is not None else http_client() as sender:
            with sender.stream("GET", url, params=params, timeout=6.0, follow_redirects=False) as response:
                return response.is_success
    except Exception:
        return False


# One rule for user names in paths, the same as the telemetry service's
# USER_PATH_RULES (kira-telemetry-worker/src/worker.js). A name ends at the first
# separator (backslash or slash), at the end of a line or at a character that
# cannot be part of a Windows folder name. JSON "\u00e9" escapes belong to the
# name, so a JSON-encoded "Jos\u00e9" leaves nothing behind. On Windows and WSL a
# name may contain spaces and accents ("Mario Rossi", "José"); on macOS and Linux
# it also ends at a space.
_USER_PATH_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # C:\Users\<name>, C:/Users/<name>, C:\\Users\\<name> (JSON), any letter case
    (re.compile(r"([A-Za-z]:)([\\/]+)(Users)([\\/]+)(?:\\u[0-9A-Fa-f]{4}|[^\\/\r\n\t\"'<>|:*?])+",
                re.IGNORECASE), r"\1\2\3\4[USER]"),
    # /mnt/c/Users/<name> (WSL)
    (re.compile(r"(/mnt/[A-Za-z])(/+)(Users)(/+)(?:\\u[0-9A-Fa-f]{4}|[^\\/\r\n\t\"'<>|:*?])+",
                re.IGNORECASE), r"\1\2\3\4[USER]"),
    # /Users/<name> (macOS), not inside another folder name
    (re.compile(r"(^|[^A-Za-z0-9_.\-])(/Users/+)(?:\\u[0-9A-Fa-f]{4}|[^\\/\s\"'<>|:*?])+"), r"\1\2[USER]"),
    # /home/<name> (Linux, also /var/home and \\wsl$\Ubuntu\home\<name>)
    (re.compile(r"([\\/])home([\\/]+)(?:\\u[0-9A-Fa-f]{4}|[^\\/\s\"'<>|:*?])+"), r"\1home\2[USER]"),
)
# Tokens with a known prefix need a long enough body, so a bare prefix in prose
# ("kira_usr_…", "ghp_ or github_pat_") stays readable. A prefix may follow a "_"
# ("GH_TOKEN_ghp_…", "x_kira_usr_…"), where \b would not see a word boundary.
_START = r"(?<![A-Za-z0-9])"
_SECRET_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(_START + r"sk-[A-Za-z0-9_\-]{12,}"), "[REDACTED]"),
    # Kira Cloud
    (re.compile(_START + r"kira_usr_[A-Za-z0-9]{16,}"), "[REDACTED]"),
    # GitHub (classic and fine-grained) and GitLab
    (re.compile(_START + r"gh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED]"),
    (re.compile(_START + r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED]"),
    (re.compile(_START + r"glpat-[A-Za-z0-9_\-]{20,}"), "[REDACTED]"),
    # Google API keys and OAuth access tokens
    (re.compile(_START + r"AIza[A-Za-z0-9_\-]{30,}"), "[REDACTED]"),
    (re.compile(_START + r"ya29\.[A-Za-z0-9_\-.]{20,}"), "[REDACTED]"),
    # AWS access key ids (long-term and temporary)
    (re.compile(_START + r"(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"), "[REDACTED]"),
    # Slack (bot, user and other tokens, and app-level tokens)
    (re.compile(_START + r"xox[abprs]-[A-Za-z0-9\-]{10,}"), "[REDACTED]"),
    (re.compile(_START + r"xapp-[A-Za-z0-9\-]{10,}"), "[REDACTED]"),
    # A shell prompt or a remote path names the user and the machine:
    # mario@pc-di-mario:~/progetto$, ssh://mario@nas:/srv. Not a package with its version
    # («@types/node@20:/x», «@scope/pkg@1.2.3:/dist», «b@v1.2.3-beta.1:/x») or its tag
    # («pkg@latest:/x», «create-app@next:/tmp»): a «host» of one to three numbers, with an
    # optional «v» and «-label», is a version (an IP address has four); the four npm tags
    # below are not machine names. Anything longer («latest-box», «v1.example») is a host.
    (re.compile(r"(?<![A-Za-z0-9_.@\-])[A-Za-z_][A-Za-z0-9_.\-]*@"
                r"(?!(?:v?\d+(?:\.\d+){0,2}(?:-[A-Za-z][A-Za-z0-9.]*)?|latest|next|canary|nightly):)"
                r"[A-Za-z0-9][A-Za-z0-9.\-]*:(?=[~/])"),
     "[USER]@[HOST]:"),
    # The Fedora and Red Hat prompt: [mario@fedora ~]$
    (re.compile(r"(?<=\[)[A-Za-z_][A-Za-z0-9_.\-]*@[A-Za-z0-9][A-Za-z0-9.\-]*(?= [^\]\s]*\][$#])"),
     "[USER]@[HOST]"),
)
# Email addresses in technical blocks (reports, feedback details); never in the
# text a person writes or in the reply address they choose to give. The parts have a
# length limit (64 for the name, 63 for each part of the domain, as in RFC 5321):
# without it the rule went back over the whole text at every letter, and a long text
# without «@» took tens of seconds.
_EMAIL_RULE = (re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]{1,63}(?:\.[A-Za-z0-9\-]{1,63})*\.[A-Za-z]{2,63}"),
               "[EMAIL]")


def _apply_rules(text: str, rules: tuple[tuple[re.Pattern[str], str], ...]) -> str:
    for pattern, replacement in rules:
        text = pattern.sub(replacement, text)
    return text


def redact_user_text(text: str) -> str:
    """Text a person writes: credentials, keys and personal paths, but not email addresses."""
    redacted = Redactor().text(str(text or ""))
    return _apply_rules(_apply_rules(redacted, _USER_PATH_RULES), _SECRET_RULES)


def redact_report_text(text: str) -> str:
    """Technical blocks (error reports, feedback details): also email addresses."""
    return _apply_rules(redact_user_text(text), (_EMAIL_RULE,))


RECEIPT_CODE = re.compile(r"[A-Z]{2,8}-[0-9A-Z]{4,16}")


def _json_object(raw: bytes) -> Json:
    """The JSON object of a reply, or {} for anything else (HTML, text, a list)."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _post_receipt(client: httpx.Client | None, url: str, content: bytes,
                  headers: dict[str, str]) -> tuple[httpx.Response, Json]:
    """Keep the submission on its configured service and bound the receipt or error reply."""
    headers = {**headers, "Content-Type": "application/json", "Accept-Encoding": "identity"}
    with contextlib.nullcontext(client) if client is not None else http_client() as sender:
        with sender.stream("POST", url, content=content, headers=headers,
                           timeout=15.0, follow_redirects=False) as response:
            if response.is_redirect:
                return response, {}
            try:
                return response, _json_object(b"".join(_bounded_body(response, MAX_SMALL_BYTES)))
            except (UpdateError, httpx.DecodingError):
                return response, {}


def submit_diagnostic_report(
    *,
    payload_text: str,
    summary: str = "",
    error_code: str = "MANUAL_REPORT",
    provider: str = "",
    source_kind: str = "diagnostics_dialog",
    kind: str | None = None,
    installation_id_value: str = "",
    data_dir: Path | None = None,
    client: httpx.Client | None = None,
) -> str:
    """Redact and submit a 1-click diagnostic/error report, returning the receipt code (e.g. KIRA-A1B2C3)."""
    redacted_payload = redact_report_text(payload_text).strip()
    if not redacted_payload:
        raise UpdateError(tr("Il rapporto diagnostico è vuoto."))
    redacted_summary = redact_report_text(summary or "Segnalazione diagnostica").strip()[:280]
    resolved_kind = kind or install_kind()[0]
    resolved_install_id = str(installation_id_value or "").strip().lower()
    if not resolved_install_id and data_dir is not None:
        resolved_install_id = installation_id(data_dir)
    if not resolved_install_id:
        with contextlib.suppress(Exception):
            resolved_install_id = installation_id(Paths.from_env().data)
    body = {
        "installation_id": resolved_install_id,
        "version": __version__,
        "os": detect_os_platform(),
        "install_kind": resolved_kind,
        "source_kind": source_kind,
        "error_code": error_code or "MANUAL_REPORT",
        "provider": provider or "",
        "summary": redacted_summary,
        "redacted_payload": redacted_payload,
    }
    url = f"{telemetry_base_url()}/v1/diagnostics"
    extra_headers = {"X-Kira-Install-Id": resolved_install_id} if resolved_install_id else {}
    try:
        response, data = _post_receipt(client, url, feedback_body_bytes(body), extra_headers)
    except httpx.HTTPError as error:
        raise UpdateError(tr("Invio del report non riuscito: verifica la connessione.")) from error
    if response.status_code == 429:
        raise UpdateError(tr("Limite orario di segnalazioni raggiunto. Riprova più tardi."))
    if response.status_code == 503:
        # The service answers 503 when it could not save the report: no receipt exists.
        raise UpdateError(tr("Il server diagnostico non ha salvato il report. Riprova più tardi."))
    if not response.is_success:
        raise UpdateError(tr("Il server diagnostico ha risposto con HTTP {status}.", status=response.status_code))
    report_id = data.get("report_id")
    # A receipt code is shown only when the service says the report was saved.
    if data.get("ok") is not True or not isinstance(report_id, str) or not RECEIPT_CODE.fullmatch(report_id):
        raise UpdateError(tr("Risposta non valida dal server diagnostico."))
    return report_id


# In-app feedback (POST /v1/feedback). The service is the contract: see
# kira-telemetry-worker/README.md, "Feedback dall'app".
FEEDBACK_ID = re.compile(r"FB-[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{8}")
FEEDBACK_MAX_BODY_BYTES = 24 * 1024


class FeedbackError(UpdateError):
    """A feedback that did not arrive; the text stays in the window for another try."""

    def __init__(self, message: str, reason: str, *, retry_after: int = 0) -> None:
        super().__init__(message)
        self.reason = reason
        self.retry_after = retry_after


def feedback_body_bytes(body: Json) -> bytes:
    """The exact bytes sent: compact UTF-8 JSON, measured against the service limit."""
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _retry_minutes(response: httpx.Response, data: Json) -> int:
    seconds = data.get("retry_after")
    if type(seconds) is not int or seconds <= 0:
        try:
            seconds = int(response.headers.get("Retry-After", "0"))
        except ValueError:
            seconds = 0
    return max(1, math.ceil(max(0, seconds) / 60)) if seconds > 0 else 0


def submit_feedback(body: Json, *, client: httpx.Client | None = None) -> str:
    """Send one feedback exactly as built and shown; return its FB-… code.

    No retry, no queue and no installation ping: the person presses the button again.
    """
    content = feedback_body_bytes(body)
    install_id = str(body.get("installation_id") or "")
    headers = {}
    if install_id:
        headers["X-Kira-Install-Id"] = install_id
    url = f"{telemetry_base_url()}/v1/feedback"
    try:
        response, data = _post_receipt(client, url, content, headers)
    except httpx.HTTPError as error:
        raise FeedbackError(tr("Invio non riuscito: verifica la connessione. Il testo resta qui, puoi riprovare."),
                            "network") from error
    error_code = data.get("error") if isinstance(data.get("error"), str) else ""
    status = response.status_code
    if status == 429:
        minutes = _retry_minutes(response, data)
        message = (tr("Hai inviato diversi feedback in poco tempo. Riprova tra {minutes} minuti.", minutes=minutes)
                   if minutes > 1 else tr("Hai inviato diversi feedback in poco tempo. Riprova tra un minuto."))
        raise FeedbackError(message, "rate_limited", retry_after=minutes * 60)
    if status == 503 and error_code == "feedback_closed":
        raise FeedbackError(tr("Il feedback dall'app è momentaneamente chiuso. Puoi scriverci a info@kiradesktop.com."),
                            "closed")
    if status == 503 and error_code == "storage_unavailable":
        raise FeedbackError(tr("Il servizio non è riuscito a salvare il feedback. Il testo resta qui, puoi riprovare."),
                            "storage")
    if status == 413:
        raise FeedbackError(tr("Il feedback è troppo grande per il servizio. Accorcia il messaggio "
                               "o togli la spunta ai dettagli tecnici."), "too_large")
    if status == 400 and error_code == "invalid_email":
        raise FeedbackError(tr("Il servizio non ha accettato l'indirizzo email. Controllalo e riprova."),
                            "invalid_email")
    if status == 400 and error_code in {"message_too_short", "message_too_long"}:
        raise FeedbackError(tr("Il messaggio deve avere da 10 a 4.000 caratteri."), "invalid_message")
    if status in {404, 405} or (status < 400 and "ok" not in data):
        # An older service answers unknown addresses with its name and no "ok".
        raise FeedbackError(tr("Il servizio di feedback non è ancora disponibile. "
                               "Riprova più tardi o scrivi a info@kiradesktop.com."), "unavailable")
    if status >= 400:
        raise FeedbackError(tr("Il servizio ha risposto con un errore (HTTP {status}). "
                               "Il testo resta qui, puoi riprovare.", status=status), "http")
    feedback_id = data.get("feedback_id")
    if data.get("ok") is not True or not isinstance(feedback_id, str) or not FEEDBACK_ID.fullmatch(feedback_id):
        raise FeedbackError(tr("Il servizio di feedback non è ancora disponibile. "
                               "Riprova più tardi o scrivi a info@kiradesktop.com."), "unavailable")
    return feedback_id


@contextlib.contextmanager
def _release_get(client: httpx.Client, url: str) -> Iterator[httpx.Response]:
    """Follow asset and metadata redirects without HTTPX buffering intermediate bodies."""
    request = client.build_request("GET", url, headers={"Accept-Encoding": "identity"})
    for redirects in range(client.max_redirects + 1):
        response = client.send(request, stream=True, follow_redirects=False,
                               auth=client.auth if not redirects else None)
        try:
            if response.next_request is None:
                yield response
                return
            # HTTPX prepares the next hop, including removing credentials across origins.
            request = response.next_request
        finally:
            response.close()
    raise httpx.TooManyRedirects("Too many release redirects", request=request)


def _bounded_body(response: httpx.Response, limit: int) -> Iterator[bytes]:
    """Cap bytes on the wire and after decoding, yielding disk-sized chunks for packages."""
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in {"", "identity", "gzip", "deflate"}:
        raise httpx.DecodingError("Unsupported response content encoding", request=response.request)
    buffered = response.is_stream_consumed  # In-memory transports may return HTTPX-decoded content.
    compressed = not buffered and encoding in {"gzip", "deflate"}
    window = 16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS
    decoder = zlib.decompressobj(window) if compressed else None
    wire = expanded = 0
    chunks = response.iter_bytes(chunk_size=_HTTP_CHUNK_BYTES) if buffered else response.iter_raw()
    for raw in chunks:
        wire += len(raw)
        if wire > limit:
            raise UpdateError(tr("Il file scaricato è più grande del previsto: non installo nulla."))
        if decoder is None:
            yield raw
            continue
        while raw:
            if decoder.eof:
                if encoding != "gzip":
                    raise httpx.DecodingError("Trailing compressed response data", request=response.request)
                decoder = zlib.decompressobj(window)  # gzip also permits consecutive members.
            try:
                chunk = decoder.decompress(raw, min(_HTTP_CHUNK_BYTES, limit - expanded + 1))
            except zlib.error as exc:
                raise httpx.DecodingError("Invalid compressed response", request=response.request) from exc
            expanded += len(chunk)
            if expanded > limit:
                raise UpdateError(tr("Il file scaricato è più grande del previsto: non installo nulla."))
            raw = decoder.unused_data if decoder.eof else decoder.unconsumed_tail
            if chunk:
                yield chunk
    if decoder is not None and not decoder.eof:
        raise httpx.DecodingError("Incomplete compressed response", request=response.request)


def latest_release(client: httpx.Client) -> Json:
    with _release_get(client, releases_url()) as response:
        if response.status_code == 404:
            raise UpdateError(tr("Non ci sono ancora release pubblicate."))
        if not response.is_success:
            raise UpdateError(tr("GitHub ha risposto con l'errore HTTP {status}.", status=response.status_code))
        data = _json_object(b"".join(_bounded_body(response, MAX_RELEASE_BYTES)))
    return _release_metadata(data)


def _release_metadata(data: Json, *, beta: bool = False) -> Json:
    version = parse_version(data.get("tag_name"))
    if version is None or data.get("draft") or data.get("prerelease", False) is not beta:
        raise UpdateError(tr("L'ultima release non ha un numero di versione valido."))
    assets = {asset["name"]: {"url": asset["browser_download_url"], "size": int(asset.get("size") or 0)}
              for asset in data.get("assets") or [] if isinstance(asset, dict)
              and isinstance(asset.get("name"), str) and isinstance(asset.get("browser_download_url"), str)
              and asset.get("state", "uploaded") == "uploaded"}
    return {"version": ".".join(map(str, version)), "notes": plain_notes(str(data.get("body") or "")[:4 * MAX_NOTES_CHARS]),
            "url": str(data.get("html_url") or f"https://github.com/{REPOSITORY}/releases"), "assets": assets,
            "prerelease": beta}


def channel_release(client: httpx.Client, channel: str, edition: str, system: str,
                    skipped_beta: str = "") -> Json:
    """Stable keeps the original single-request path. Beta can also take a newer stable.

    Numeric versions are unique across channels. The prerelease flag comes from
    GitHub; the signed index must cover the selected edition before a preview can
    displace stable. Installation still authenticates the file and its identity.
    """
    if channel != "beta":
        return latest_release(client)
    stable = None
    try:
        stable = latest_release(client)
    except (httpx.HTTPError, UpdateError, ValueError, TypeError):
        pass  # There may only be prereleases on the configured mirror.
    latest = httpx.URL(releases_url())
    url = latest.copy_with(path=latest.path.rstrip("/").removesuffix("/latest") or "/").copy_set_param(
        "per_page", "100")
    try:
        raw = download(client, str(url), 8 * MAX_RELEASE_BYTES)
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError
    except (httpx.HTTPError, UpdateError, ValueError, RecursionError):
        if stable is not None:
            return stable
        raise UpdateError(tr("Impossibile leggere il canale beta.")) from None

    # Ignore drafts, invalid tags and incomplete packages. Bound the number
    # of manifest requests even if a mirror lists many broken previews.
    candidates: list[tuple[tuple[int, int, int], bool, Json]] = []
    floor = parse_version(__version__) or (0, 0, 0)
    current: Json | None = None
    if stable is not None and release_asset(stable, system, edition):
        floor = max(floor, parse_version(stable["version"]) or floor)
    for row in rows:
        if not isinstance(row, dict) or row.get("draft") is not False or type(row.get("prerelease")) is not bool:
            continue
        version = parse_version(row.get("tag_name"))
        if not version or version < floor:
            continue
        try:
            candidate = _release_metadata(row, beta=row["prerelease"])
        except (ValueError, TypeError, UpdateError, OverflowError):
            continue
        if version == floor:
            current = candidate
            continue
        if row["prerelease"] and candidate["version"] == skipped_beta:
            continue
        if release_asset(candidate, system, edition):
            candidates.append((version, not row["prerelease"], candidate))
    for _, _, candidate in sorted(candidates, key=lambda x: x[:2], reverse=True)[:5]:
        assets = candidate["assets"]
        name = release_asset(candidate, system, edition)
        if not all(assets.get(key, {}).get("url") and assets[key]["size"] > 0
                   for key in (name, "SHA256SUMS", "SHA256SUMS.sig")):
            continue
        try:
            sums = download(client, assets["SHA256SUMS"]["url"], MAX_SMALL_BYTES)
            signature = download(client, assets["SHA256SUMS.sig"]["url"], MAX_SMALL_BYTES)
            if name in verified_checksums(sums, signature):
                return candidate
        except (httpx.HTTPError, httpx.InvalidURL, UpdateError, ValueError):
            continue
    if stable is not None:
        return stable
    if current is not None:
        return current
    raise UpdateError(tr("Nessuna versione compatibile verificabile nel canale beta."))


def private_folder(folder: Path) -> Path:
    """``folder``, created if needed and made private (0700) also when it already existed."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if folder.is_symlink() or not folder.is_dir():
        raise UpdateError(tr("La cartella degli aggiornamenti non è una cartella privata: non installo nulla."))
    folder.chmod(0o700)
    return folder


def download(client: httpx.Client, url: str, limit: int, destination: Path | None = None,
             *, verify: Callable[[Path], None] | None = None) -> bytes:
    """Stream bounded bytes and verify a file in its private partial path before publishing it."""
    with _release_get(client, url) as response:
        if not response.is_success:
            raise UpdateError(tr("Download non riuscito: HTTP {status}.", status=response.status_code))
        chunks = _bounded_body(response, limit)
        if destination is None:
            return b"".join(chunks)
        private_folder(destination.parent)
        # A forced stop can leave this file. First-start detection and update cleanup recognize this name.
        temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.part")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        descriptor = os.open(temporary, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                for chunk in chunks:
                    handle.write(chunk)
            if verify is not None:
                verify(temporary)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    return b""


def still_verified(package: Path, digest: str) -> None:
    """Check the verified file again right before it is installed: it must not have changed."""
    try:
        same = package.is_file() and not package.is_symlink() and file_sha256(package) == digest
    except OSError:
        same = False
    if not same:
        raise UpdateError(tr("Il file verificato è cambiato prima dell'installazione: non installo nulla."))


def asset_names(version_id: str, edition: str, version: str) -> tuple[str, ...]:
    """The names this system's file of ``edition`` may have in a release, in order of preference."""
    if edition == TERMINAL:
        names = tuple(name.format(version=version) for name in TERMINAL_ASSETS.get(version_id, ()))
    else:
        names = (PACKAGE_ASSETS[version_id],) if version_id in PACKAGE_ASSETS else ()
    prefix = EDITION_PREFIX.get(edition, EDITION_PREFIX[DESKTOP])
    # Never another edition's file, whatever the tables say.
    return tuple(name for name in names if name.startswith(prefix))


def release_asset(release: Json, version_id: str, edition: str = DESKTOP) -> str:
    """The name of this system's file of ``edition`` in ``release``, or ""."""
    return next((name for name in asset_names(version_id, edition, str(release.get("version") or ""))
                 if name in release.get("assets", {})), "")


class Prepared(NamedTuple):
    """A downloaded file and the checksum its signed SHA256SUMS gives for it."""

    path: Path
    digest: str


class _Delta(NamedTuple):
    name: str
    patch_digest: str
    image_digest: str


def _delta_offer(root: Path, edition: str, version: str, assets: Json, full: str,
                 checksums: dict[str, str]) -> _Delta | None:
    try:
        prefix = windows_delta.prefix(edition, version, root)
    except (OSError, ValueError):
        return None
    for name, digest in checksums.items():
        match = re.fullmatch(re.escape(prefix) + r"([a-f0-9]{64})\.kdelta", name)
        if match and name in assets and 0 < assets[name]["size"] < assets[full]["size"]:
            return _Delta(name, digest, match[1])
    return None


def _reconstruct(client: httpx.Client, assets: Json, offer: _Delta, root: Path,
                 target: Path, verify: Callable[[Path], str]) -> Prepared | None:
    # Each attempt owns its two partial files. Nothing in the application
    # directory is written; a failed reconstruction never replaces the cache.
    patch = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
    image = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
    try:
        private_folder(target.parent)
        size = assets[offer.name]["size"]
        if (size > windows_delta.MAX_PATCH or
                shutil.disk_usage(target.parent).free < 2 * windows_delta.MAX_IMAGE + size):
            return None
        download(client, assets[offer.name]["url"], size, patch)
        windows_delta.rebuild(patch, root, image, offer.patch_digest, offer.image_digest, verify_image=verify)
        digest = offer.image_digest
        os.replace(image, target)
        return Prepared(target, digest)
    except (OSError, ValueError, EOFError, lzma.LZMAError, httpx.HTTPError, UpdateError):
        # Only the independently signed full installer is eligible as fallback.
        return None
    finally:
        for partial in (patch, image):
            with contextlib.suppress(OSError):
                partial.unlink(missing_ok=True)


def prepare_package(client: httpx.Client, release: Json, version_id: str, cache: Path,
                    edition: str = DESKTOP, *, background: bool = False, cached_only: bool = False,
                    delta_root: Path | None = None) -> Prepared:
    """Download this system's file of ``edition``; accept it only with a valid signature and checksum.

    The signed checksum comes back with the file: :func:`still_verified` compares the file
    with that one right before it is installed, never with a checksum read again later."""
    parsed = parse_version(release.get("version"))
    if parsed is None:
        raise UpdateError(tr("L'ultima release non ha un numero di versione valido."))
    version = ".".join(map(str, parsed))
    if not asset_names(version_id, edition, version):
        raise UpdateError(tr("Non c'è un pacchetto di Kira per questo sistema."))
    assets = release["assets"]
    name = release_asset(release, version_id, edition)
    if not name or "SHA256SUMS" not in assets:
        raise UpdateError(tr("La release non contiene il pacchetto per questo sistema."))
    if "SHA256SUMS.sig" not in assets:
        raise UpdateError(tr("La release non è firmata: per sicurezza non la installo da Kira."))
    sums = download(client, assets["SHA256SUMS"]["url"], MAX_SMALL_BYTES)
    signature = download(client, assets["SHA256SUMS.sig"]["url"], MAX_SMALL_BYTES)
    checksums = verified_checksums(sums, signature)
    expected = checksums.get(name)
    if expected is None:
        raise UpdateError(tr("Le impronte firmate non comprendono il pacchetto per questo sistema."))
    prefix = EDITION_PREFIX.get(edition, EDITION_PREFIX[DESKTOP])
    windows = version_id == "windows"
    if windows:
        target = cache / f"{prefix}{version}_windows_amd64_setup.exe"
        product = "Kira Terminal" if edition == TERMINAL else "Kira Desktop"
    else:
        target = cache / f"{prefix}{version}_ubuntu{version_id}_amd64.deb"
        product = f"kira-{edition}"
    offer = (_delta_offer(delta_root, edition, version, assets, name, checksums)
             if windows and delta_root is not None else None)

    def verify(partial: Path) -> str:
        digest = file_sha256(partial)
        if digest != expected and (offer is None or digest != offer.image_digest):
            raise UpdateError(tr("L'impronta del pacchetto scaricato non corrisponde: non installo nulla."))
        try:
            identity = package_identity(partial, windows=windows)
        except (OSError, ValueError, subprocess.SubprocessError):
            identity = ("", "")
        if identity != (product, version):
            raise UpdateError(tr("Il pacchetto non corrisponde alla versione e all'edizione richieste."))

        return digest

    # A previous download is only a candidate. The signed manifest above is
    # fetched again, and the cached package must pass the same identity checks.
    private_folder(cache)
    staged = cache / "automatic" / target.name
    for candidate in (target, staged):
        try:
            if (candidate.parent.is_symlink() or candidate.is_symlink() or not candidate.is_file()
                    or candidate.stat().st_size > (windows_delta.MAX_IMAGE if offer else MAX_PACKAGE_BYTES)):
                continue
            digest = verify(candidate)
            if background:
                return Prepared(candidate, digest)
            if candidate != target:
                os.replace(candidate, target)
            return Prepared(target, digest)
        except (OSError, UpdateError):
            continue  # Replace a damaged copy only after verifying the fresh download.
    if cached_only:
        raise UpdateError(tr("Il pacchetto verificato non è più disponibile."))
    if background:
        target = staged
    if offer is not None and delta_root is not None:
        rebuilt = _reconstruct(client, assets, offer, delta_root, target, verify)
        if rebuilt is not None:
            return rebuilt

    def verify_full(path: Path) -> None:
        if verify(path) != expected:
            raise UpdateError(tr("Il pacchetto verificato non è più disponibile."))

    download(client, assets[name]["url"], MAX_PACKAGE_BYTES, target, verify=verify_full)
    return Prepared(target, expected)


def windows_installer_command(package: Path, pid: int, *, on_exit: bool = False) -> list[str]:
    """Wait for this Kira to close. Manual updates show progress and relaunch the app."""
    # /S retains existing choices and waits for the PID without relaunching Kira.
    return [str(package), "/S" if on_exit else "/UPDATE", f"/WAITPID={pid}"]


def start_windows_installer(package: Path, *, on_exit: bool = False) -> int:
    """Start the verified installer, detached; its process identifier."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    process = subprocess.Popen(windows_installer_command(package, os.getpid(), on_exit=on_exit), stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                               creationflags=flags)
    return int(process.pid)


def run(command: list[str], *, cwd: Path | None = None, timeout: int = 120) -> str:
    # No credential or passphrase prompt can appear from a background check.
    environment = {"GIT_SSH_COMMAND": "ssh -o BatchMode=yes", **os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        completed = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, text=True,
                                   timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise UpdateError(tr("Il comando {command} non è riuscito: {error}", command=command[0],
                             error=type(error).__name__)) from error
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()[-1:] or [""]
        raise UpdateError(tr("Il comando {command} non è riuscito: {error}", command=" ".join(command[:2]),
                             error=detail[0][:200]))
    return completed.stdout.strip()


def source_status(root: Path) -> Json:
    """New commits on this checkout's upstream branch, and whether they can be applied."""
    if shutil.which("git") is None:
        raise UpdateError(tr("git non è disponibile."))
    run(["git", "fetch", "--quiet"], cwd=root, timeout=120)
    try:
        upstream = run(["git", "rev-parse", "--abbrev-ref", "@{upstream}"], cwd=root)
    except UpdateError as error:
        raise UpdateError(tr("Questa cartella non segue un ramo remoto: aggiornala con git.")) from error
    behind = int(run(["git", "rev-list", "--count", "HEAD..@{upstream}"], cwd=root) or "0")
    version = __version__
    if behind:
        source = run(["git", "show", "@{upstream}:src/kira/__init__.py"], cwd=root)
        match = re.search(r'__version__ = "([^"]+)"', source)
        version = match[1] if match else __version__
    subjects = run(["git", "log", "--format=%s", "-20", "HEAD..@{upstream}"], cwd=root) if behind else ""
    dirty = bool(run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root))
    try:
        run(["git", "merge-base", "--is-ancestor", "HEAD", "@{upstream}"], cwd=root)
        fast_forward = True
    except UpdateError:
        fast_forward = False
    return {"upstream": upstream, "behind": behind, "version": version, "notes": subjects,
            "dirty": dirty, "fast_forward": fast_forward}


def source_extras() -> list[str]:
    """Keep the optional extras that are installed, so the update does not remove them."""
    return ["claude-code"] if importlib.util.find_spec("claude_agent_sdk") is not None else []


def apply_source(root: Path, extras: list[str]) -> None:
    """Fast-forward and sync; on a failed sync go back to the previous commit and environment."""
    if shutil.which("uv") is None:
        raise UpdateError(tr("uv non è disponibile."))
    status = source_status(root)
    if status["dirty"]:
        raise UpdateError(tr("Ci sono modifiche non salvate nella cartella dei sorgenti: non aggiorno."))
    if not status["fast_forward"]:
        raise UpdateError(tr("Il ramo locale si è separato da quello remoto: aggiornalo con git."))
    previous = run(["git", "rev-parse", "HEAD"], cwd=root)
    sync = ["uv", "sync", "--frozen", *[part for extra in extras for part in ("--extra", extra)]]
    run(["git", "merge", "--ff-only", "--quiet", "@{upstream}"], cwd=root)
    try:
        run(sync, cwd=root, timeout=900)
    except UpdateError as error:
        run(["git", "reset", "--keep", previous], cwd=root)
        try:
            run(sync, cwd=root, timeout=900)
        except UpdateError:
            pass
        raise UpdateError(tr("Aggiornamento delle dipendenze non riuscito; ho ripristinato la versione precedente. {error}",
                             error=str(error))) from error
