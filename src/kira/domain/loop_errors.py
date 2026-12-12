"""Keep harmless Windows socket resets out of the logs of Kira's asyncio loops.

On Windows the proactor transport shuts its socket down in
``_call_connection_lost``, after its protocol has already been told that the
connection is over. When the other side has reset or aborted the connection
first, that shutdown raises WinError 10054 (``ConnectionResetError``) or 10053
(``ConnectionAbortedError``), and asyncio prints a full traceback beginning
with "Exception in callback _ProactorBasePipeTransport._call_connection_lost".
Nothing is lost at that point, but the traceback fills the service log and
reads like a failure to whoever opens it or attaches it to a report.

Only that case is dropped, with one debug line. Any other exception, any other
callback, a report without an exception and every report on other platforms
goes to the loop's default handler, as before.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from asyncio.proactor_events import _ProactorBasePipeTransport
from typing import Any

LOGGER = logging.getLogger("kira.asyncio")

IS_WINDOWS = sys.platform == "win32"

_CLOSING_CALLBACK = "_call_connection_lost"
_RESETS = (ConnectionResetError, ConnectionAbortedError)


def _proactor_closing(handle: object) -> bool:
    """Whether the reported callback is a proactor transport finishing its close."""
    callback = getattr(handle, "_callback", None)
    return (getattr(callback, "__name__", None) == _CLOSING_CALLBACK
            and isinstance(getattr(callback, "__self__", None), _ProactorBasePipeTransport))


def harmless_pipe_reset(context: dict[str, Any]) -> bool:
    """Whether a loop error report is the harmless Windows reset at the end of a connection."""
    return (IS_WINDOWS and isinstance(context.get("exception"), _RESETS)
            and _proactor_closing(context.get("handle")))


def quiet_pipe_resets(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    """Loop exception handler: drop the harmless reset, pass every other report on."""
    if harmless_pipe_reset(context):
        LOGGER.debug("Connection already closed by the other side: %r", context["exception"])
        return
    loop.default_exception_handler(context)


def install_quiet_pipe_resets(loop: asyncio.AbstractEventLoop | None = None) -> None:
    """Install :func:`quiet_pipe_resets` on ``loop``, by default the running loop."""
    (loop or asyncio.get_running_loop()).set_exception_handler(quiet_pipe_resets)
