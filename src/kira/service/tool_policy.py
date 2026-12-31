"""Effective Kira tool availability shared by service-owned callbacks."""

from kira.service import openai_media
from kira.domain.contracts import Json
from kira.domain.providers import effective_tools


def kira_tools_enabled(session: Json) -> bool:
    """Match the effective setting used by the run, including persisted legacy chats."""
    if openai_media.kind(session):
        return False
    return effective_tools(session.get("backend", ""), session.get("settings", {}).get("tools", True) is not False)
