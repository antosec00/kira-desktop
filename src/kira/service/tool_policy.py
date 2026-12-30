"""Effective Kira tool availability shared by service-owned callbacks."""

from kira.domain.contracts import Json
from kira.domain.providers import effective_tools


def kira_tools_enabled(session: Json) -> bool:
    """Match the effective setting used by the run, including persisted legacy chats."""
    return effective_tools(session.get("backend", ""), session.get("settings", {}).get("tools", True) is not False)
