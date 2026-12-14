"""Kira Terminal: Kira in the terminal, the same chats, projects and accounts as the window.

This package never imports Qt or the window: it talks to the Kira service like the
window does, and needs only prompt_toolkit and Rich besides Kira's own Qt-free modules.
Importing it loads nothing heavy; :func:`main` does the work.
"""

from __future__ import annotations


def main(*, continue_last: bool = False, prompt: str | None = None, as_json: bool = False,
         allow: bool = False, model: str = "") -> int:
    """Run Kira Terminal: interactive, or one request with ``prompt`` (script mode)."""
    from kira.terminal.text_language import apply_language

    apply_language()
    if prompt is not None:
        from kira.terminal import script

        return script.main(prompt, as_json=as_json, allow=allow, continue_last=continue_last, model=model)
    from kira.terminal import start

    return start.main(continue_last=continue_last)
