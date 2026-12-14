"""Memory exhaustion on Linux: who the kernel ends first, and whether it ended something.

When the computer runs out of memory, the kernel ends the process with the
highest score. The commands that Kira runs for the model raise their own score
(``oom_score_adj``) above the service's, so the kernel picks a command that uses
too much memory and not the service that runs the chat. A process may always
raise its score; lowering it needs privileges, so the service cannot protect
itself any other way.

The kernel counts the processes it ended in the control group's
``memory.events`` (``oom_kill``) and, for the whole system, in ``/proc/vmstat``.
Comparing the count before and after a command tells whether the kernel ended
something meanwhile.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: How much a command raises its score above the service's (the kernel's range is -1000..1000).
COMMAND_SCORE_STEP = 300
MAX_SCORE = 1000
_SCORE_FILE = b"/proc/self/oom_score_adj"


def raise_own_score(step: int = COMMAND_SCORE_STEP) -> None:
    """Make the calling process the kernel's earlier choice when memory runs out.

    Runs in a child between fork and exec, so it uses system calls only and never
    fails: a system without the file (or that refuses) keeps the inherited score.
    """
    try:
        descriptor = os.open(_SCORE_FILE, os.O_RDWR)
    except OSError:
        return
    try:
        current = int(os.read(descriptor, 16).strip() or b"0")
        wanted = min(MAX_SCORE, current + step)
        if wanted > current:
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.write(descriptor, str(wanted).encode())
    except (OSError, ValueError):
        pass
    finally:
        os.close(descriptor)


def own_score(pid: int | str = "self") -> int | None:
    try:
        return int((Path("/proc") / str(pid) / "oom_score_adj").read_text().strip())
    except (OSError, ValueError):
        return None


def cgroup_directory(proc: Path = Path("/proc/self/cgroup"), root: Path = Path("/sys/fs/cgroup")) -> Path | None:
    """This process's cgroup v2 directory, when the unified hierarchy is mounted."""
    try:
        for line in proc.read_text().splitlines():
            if line.startswith("0::"):
                relative = line[3:].strip().lstrip("/")
                directory = root / relative if relative else root
                return directory if (directory / "memory.events").is_file() else None
    except OSError:
        return None
    return None


def _counter(path: Path, name: str) -> int | None:
    try:
        for line in path.read_text().splitlines():
            key, _, value = line.partition(" ")
            if key == name:
                return int(value.strip())
    except (OSError, ValueError):
        return None
    return None


def cgroup_oom_kills(directory: Path | None = None) -> int | None:
    """Processes the kernel ended for lack of memory in this cgroup (and below) since it was made."""
    directory = directory if directory is not None else cgroup_directory()
    return None if directory is None else _counter(directory / "memory.events", "oom_kill")


def oom_kill_count() -> int | None:
    """A counter that grows whenever the kernel ends a process that concerns Kira for lack of memory.

    The service's own cgroup when there is one (the systemd unit), otherwise the
    whole system's count. None where neither exists (Windows, macOS, old kernels).
    """
    if not sys.platform.startswith("linux"):
        return None
    count = cgroup_oom_kills()
    return count if count is not None else _counter(Path("/proc/vmstat"), "oom_kill")
