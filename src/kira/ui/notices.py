"""Which service notices a chat shows: shared by the window and Kira Terminal (no Qt)."""

from typing import Any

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
