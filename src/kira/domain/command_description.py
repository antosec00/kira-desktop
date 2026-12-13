"""The optional short description a model gives a command it runs.

It is written by the model and only labels the command for the person reading the
chat: it is never evidence of what the command does, so the command is always shown
too. The service and the views clean it the same way: one line, printable characters,
about 80 characters at most.
"""

from typing import Any

MAX_DESCRIPTION_CHARS = 80


def clean_command_description(value: Any) -> str | None:
    """One printable line of at most 80 characters; None when the value is not text."""
    if not isinstance(value, str):
        return None
    # Line breaks, tabs, other control and format characters (such as bidirectional
    # overrides) become spaces, so the text cannot pose as anything but one line.
    printable = "".join(character if character.isprintable() else " " for character in value[:4096])
    text = " ".join(printable.split())
    if len(text) > MAX_DESCRIPTION_CHARS:
        text = text[:MAX_DESCRIPTION_CHARS - 1].rstrip() + "…"
    return text
