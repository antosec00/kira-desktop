"""Which service notices a chat shows: shared by the window and Kira Terminal (no Qt)."""

import re
from typing import Any

from kira.ui.presentation import tr

# Routine provider and service acknowledgements stay in the run's events and in
# the full export; the chat shows them only when they carry a warning or error.
ROUTINE_NOTICES = frozenset({
    "Codex session configured", "Claude Code session configured", "DeepSeek Web response received",
    "Approval decision received", "Project tool test progress",
    "Claude Code handled a queued notification before this prompt",
})


def routine_notice(message: Any) -> bool:
    if not isinstance(message, str):
        return False
    # Ollama-style tool acknowledgements carry the provider name.
    return (message in ROUTINE_NOTICES
            or message.endswith((" tool probe passed", " tool results returned to model"))
            or (message.startswith("Verifying ")
                and message.endswith(" tool calling with a side-effect-free probe")))


#: Codex's own words while it retries a dropped connection by itself («Reconnecting... 2/5»).
RECONNECTING = re.compile(r"^\s*Reconnecting\W*(\d+)\s*/\s*(\d+)", re.IGNORECASE)


def is_retry(payload: Any) -> bool:
    """A provider retrying by itself: the status line shows it, the conversation stays as it is."""
    return isinstance(payload, dict) and payload.get("will_retry") is True


def retry_text(payload: Any, provider: str) -> str:
    """The status line while ``provider`` retries: «Codex riprova a collegarsi (2/5)…»."""
    match = RECONNECTING.match(str(payload.get("message") or "")) if isinstance(payload, dict) else None
    if match:
        return str(tr("{provider} riprova a collegarsi ({attempt}/{total})…", provider=provider,
                      attempt=match.group(1), total=match.group(2)))
    return str(tr("{provider} riprova a collegarsi…", provider=provider))
