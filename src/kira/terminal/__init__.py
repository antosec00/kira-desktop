"""Kira Terminal: Kira in the terminal, the same chats, projects and accounts as the window.

This package never imports Qt or the window: it talks to the Kira service like the
window does, and needs only prompt_toolkit and Rich besides Kira's own Qt-free modules.
Importing it loads nothing heavy; :func:`main` does the work.
"""

from __future__ import annotations


def libraries_missing() -> str:
    """Why Kira Terminal cannot start here (its libraries are missing), or an empty text.

    The window never needs them, so an environment that was not updated still opens it.
    """
    import importlib.util

    from kira.terminal.text_language import apply_language
    from kira.ui.text import tr

    from kira.domain.edition import window_available

    names = [name for name in ("prompt_toolkit", "rich") if importlib.util.find_spec(name) is None]
    if not names:
        return ""
    apply_language()
    if not window_available():
        return tr("Kira Terminal non è disponibile in questa installazione: mancano le librerie {names}.",
                  names=", ".join(names))
    return tr("Kira Terminal non è disponibile in questa installazione: mancano le librerie {names}. "
              "La finestra (kira-desktop) funziona lo stesso.", names=", ".join(names))


def main(*, continue_last: bool = False, prompt: str | None = None, as_json: bool = False,
         allow: bool = False, model: str = "") -> int:
    """Run Kira Terminal: interactive, or one request with ``prompt`` (script mode)."""
    from kira.terminal import window
    from kira.terminal.text_language import apply_language

    title = window.take_window_title()  # the Start menu's console: «Kira Terminal», not python.exe
    if title and prompt is None:
        window.set_console_title(title)
    apply_language()
    if prompt is not None:
        from kira.terminal import script

        return script.main(prompt, as_json=as_json, allow=allow, continue_last=continue_last, model=model)
    from kira.terminal import start

    return start.main(continue_last=continue_last)
