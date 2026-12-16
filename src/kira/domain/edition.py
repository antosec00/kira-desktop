"""Which Kira this is: Kira Desktop (the window and Kira Terminal) or Kira Terminal alone.

An installation says it in the text file ``edition`` next to its launcher: ``desktop`` or
``terminal``. The installation's folder (its root) is the launcher's own: on Linux the
folder of ``launcher.py``, which puts ``lib/`` (with this package) on the path; on Windows
the folder of ``launch_kira.pyw``, which puts ``app/src`` on it. No folder is written in
the code.

Without the file (a copy of the sources, or an installation made before editions
existed) the libraries decide: Kira Desktop when the window's libraries (PySide6) and the
browser's (playwright) are there, Kira Terminal otherwise. ``KIRA_EDITION`` chooses the
edition of a copy of the sources; an installation always follows its file.

The edition is never trusted alone: whatever needs Qt or playwright also checks that the
library is really there (:func:`qt_available`, :func:`playwright_available`) and answers
with :data:`DESKTOP_ONLY` when it is not.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

import kira

DESKTOP = "desktop"
TERMINAL = "terminal"
EDITIONS = frozenset({DESKTOP, TERMINAL})
EDITION_FILE = "edition"
ENV_EDITION = "KIRA_EDITION"
#: The user unit of the Linux packages: the same name in both editions.
SYSTEMD_UNIT = Path("/usr/lib/systemd/user/kira-desktop.service")
#: Why a feature of the window answers no in Kira Terminal alone (the interfaces translate it).
DESKTOP_ONLY = "Only in Kira Desktop: Kira Terminal alone has no window, browser or Studio"
DESKTOP_ONLY_CODE = "DESKTOP_ONLY"
_MAX_FILE_BYTES = 64


@dataclass(frozen=True)
class Installation:
    """This Kira: its edition and the folder it runs from."""

    edition: str
    #: The installation's folder; in a copy of the sources, the folder that holds ``kira``.
    root: Path
    #: True for an installed package (Linux or Windows), False for a copy of the sources.
    installed: bool
    #: The Linux package's ``launcher.py`` (None elsewhere).
    launcher: Path | None
    #: Where the edition comes from: "file", "environment" or "libraries".
    source: str


def _importable(name: str) -> bool:
    """Whether a library is there, without importing it (Qt is never loaded to find out)."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def qt_available() -> bool:
    """The window's libraries: PySide6 and its shiboken6."""
    return _importable("PySide6") and _importable("shiboken6")


def playwright_available() -> bool:
    """The library that drives Kira's browser."""
    return _importable("playwright")


def _locate(package_dir: Path) -> tuple[Path, bool, Path | None]:
    """(root, installed, Linux launcher) from where this package was loaded."""
    holder = package_dir.parent
    # Linux package: <root>/launcher.py puts <root>/lib on the path.
    launcher = holder.parent / "launcher.py"
    if holder.name == "lib" and launcher.is_file():
        return holder.parent, True, launcher
    # Windows: <root>/launch_kira.pyw puts <root>/app/src on the path.
    if holder.name == "src" and holder.parent.name == "app" \
            and (holder.parent.parent / "launch_kira.pyw").is_file():
        return holder.parent.parent, True, None
    return holder, False, None


def read_edition_file(root: Path) -> str:
    """The word in ``root/edition``, or "" when the file is missing or says something else.

    Only a regular file is read, never waiting: a FIFO, a device or a folder counts as
    missing, and so does a symbolic link where the system can refuse it. A byte order mark
    (a file written by Windows PowerShell 5) is ignored.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(root / EDITION_FILE, flags)
    except OSError:
        return ""
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return ""
        raw = os.read(descriptor, _MAX_FILE_BYTES + 1)
    except OSError:
        return ""
    finally:
        os.close(descriptor)
    if len(raw) > _MAX_FILE_BYTES:
        return ""
    word = raw.decode("utf-8", "replace").lstrip("\ufeff").strip().lower()
    return word if word in EDITIONS else ""


def detect(package_dir: Path | None = None, environ: dict[str, str] | None = None) -> Installation:
    """This Kira's installation, worked out again (``installation()`` keeps the answer)."""
    environ = dict(os.environ) if environ is None else environ
    directory = (package_dir or Path(kira.__file__).parent).resolve()
    root, installed, launcher = _locate(directory)
    if installed:
        written = read_edition_file(root)
        if written:
            return Installation(written, root, True, launcher, "file")
    else:
        chosen = environ.get(ENV_EDITION, "").strip().lower()
        if chosen in EDITIONS:
            return Installation(chosen, root, False, None, "environment")
    found = DESKTOP if qt_available() and playwright_available() else TERMINAL
    return Installation(found, root, installed, launcher, "libraries")


@functools.cache
def installation() -> Installation:
    return detect()


def edition() -> str:
    return installation().edition


def is_terminal() -> bool:
    return edition() == TERMINAL


def window_available() -> bool:
    """The window, the icon next to the clock, Studio and the picture editor can run here."""
    return edition() == DESKTOP and qt_available()


def browser_available() -> bool:
    """Kira's browser, Computer and the Canvas pictures can run here (the engine may still be missing)."""
    return edition() == DESKTOP and playwright_available()


def installed_launcher(unit: Path = SYSTEMD_UNIT) -> Path | None:
    """The launcher the installed user unit starts: read from the unit, never assumed.

    The unit starts the launcher directly or through a wrapper command (such as
    ``/usr/bin/kira-desktop``) whose script names it; None when nothing is installed.
    """
    try:
        text = unit.read_text(encoding="utf-8", errors="replace")[:65536]
    except OSError:
        return None
    command = next((line.split("=", 1)[1].strip() for line in text.splitlines()
                    if line.strip().startswith("ExecStart=")), "")
    candidates = [part for part in command.split() if part.endswith("/launcher.py")]
    if not candidates and command:
        wrapper = Path(command.split()[0].lstrip("-@+!:"))
        try:
            script = wrapper.read_text(encoding="utf-8", errors="replace")[:65536] if wrapper.is_file() else ""
        except OSError:
            script = ""
        candidates = re.findall(r"(/\S+/launcher\.py)", script)
    for candidate in candidates:
        path = Path(candidate)
        if path.is_absolute() and path.is_file():
            return path
    return None


def describe() -> dict[str, str]:
    """What the service says about itself in ``hello``."""
    current = installation()
    return {"edition": current.edition, "root": str(current.root)}
