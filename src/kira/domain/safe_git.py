"""Run Git on a project without letting the project's Git configuration run programs.

A project folder can carry Git configuration that nobody reviewed: a
downloaded archive, a shared folder, or a folder that Git takes for a bare
repository because it holds ``HEAD``, ``objects`` and ``refs``. Git runs
programs named there: a file system monitor, hooks, clean and smudge filters,
diff converters and external diff tools, a pager, signature verifiers and the
transport of a lazy fetch. Every Git command Kira starts on a project goes
through :func:`run`, which

- finds ``git`` only in absolute ``PATH`` entries, never in the current folder;
- drops inherited ``GIT_*`` variables and the pager variables;
- sets, as command-line configuration (which outranks every configuration
  file), each of those settings to a value that runs nothing, refuses bare
  repositories found by discovery and forbids every transport;
- empties every clean/smudge filter driver that any configuration names;
- passes ``--no-ext-diff --no-textconv`` to every command that renders a diff;
- bounds time and output and returns no standard error.

``isolated`` additionally ignores the user's global and system configuration
and attributes: for Kira's own repositories, which need nothing from them.

Git older than ``MIN_VERSION`` does not know every setting used here, so it is
treated as unavailable rather than run with weaker protection.
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

WINDOWS = sys.platform == "win32"
# safe.bareRepository needs 2.38; GIT_CONFIG_COUNT needs 2.31.
MIN_VERSION = (2, 38)
DEFAULT_TIMEOUT = 5.0
DEFAULT_MAXIMUM = 1_000_000
# A path below a file: no hook can exist there on any system.
NO_HOOKS = "/dev/null/kira-no-hooks"
# Transports a lazy fetch of a partial clone (or any other command) could
# start, including "ext::", which runs a command. Per-protocol keys outrank
# protocol.allow, so each one is closed explicitly.
PROTOCOLS = ("file", "ext", "fd", "git", "ssh", "http", "https", "ftp", "ftps")
SAFE_CONFIG: tuple[tuple[str, str], ...] = (
    ("core.fsmonitor", "false"),
    ("core.hooksPath", NO_HOOKS),
    ("core.untrackedCache", "false"),
    ("core.quotePath", "false"),
    ("diff.external", ""),
    ("log.showSignature", "false"),
    ("status.submoduleSummary", "false"),
    ("diff.ignoreSubmodules", "all"),
    ("submodule.recurse", "false"),
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
    ("safe.bareRepository", "explicit"),
    ("protocol.allow", "never"),
    *((f"protocol.{name}.allow", "never") for name in PROTOCOLS),
)
DIFF_COMMANDS = frozenset({"diff", "log", "show", "diff-tree", "diff-index", "diff-files"})
DROPPED_VARIABLES = frozenset({"PAGER", "SSH_ASKPASS", "OPENAI_API_KEY"})
_VERSION = re.compile(rb"git version (\d+)\.(\d+)")


def _absolute_path_entries(path: str | None) -> list[str]:
    return [entry for entry in (path or "").split(os.pathsep) if entry and os.path.isabs(entry)]


@lru_cache(maxsize=8)
def _find(path: str | None) -> str | None:
    names = ("git.exe",) if WINDOWS else ("git",)
    for entry in _absolute_path_entries(path):
        for name in names:
            candidate = os.path.join(entry, name)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return os.path.abspath(candidate)
    return None


def find_git() -> str | None:
    """The Git executable in an absolute PATH entry; None when there is none."""
    return _find(os.environ.get("PATH"))


@lru_cache(maxsize=8)
def _version(binary: str) -> tuple[int, int] | None:
    try:
        completed = subprocess.run(
            [binary, "--version"], cwd=tempfile.gettempdir(), env=environment(),
            stdin=subprocess.DEVNULL, capture_output=True, timeout=DEFAULT_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    match = _VERSION.match(completed.stdout)
    return (int(match.group(1)), int(match.group(2))) if match else None


def usable_git() -> str | None:
    """A Git executable recent enough for every protection here, or None."""
    binary = find_git()
    if binary is None:
        return None
    version = _version(binary)
    return binary if version is not None and version >= MIN_VERSION else None


def environment(*, isolated: bool = False, extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment of a Git child: nothing Git-specific is inherited."""
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("GIT_") and key.upper() not in DROPPED_VARIABLES}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
               GIT_PROTOCOL_FROM_USER="0", LC_ALL="C")
    if isolated:
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1")
    if extra:
        env.update(extra)
    return env


def command(binary: str, args: Sequence[str], *, literal_pathspecs: bool = True,
            isolated: bool = False, prefix: Sequence[str] = ()) -> list[str]:
    """The full argument vector for one Git subcommand with every protection."""
    if not args:
        raise ValueError("A Git subcommand is required")
    argv = [binary, "--no-pager", *prefix]
    if literal_pathspecs:
        argv.append("--literal-pathspecs")
    settings = list(SAFE_CONFIG)
    if isolated:
        settings.append(("core.attributesFile", os.devnull))
    for key, value in settings:
        argv.extend(("-c", f"{key}={value}"))
    subcommand, *rest = args
    argv.append(subcommand)
    if subcommand in DIFF_COMMANDS:
        argv.extend(("--no-ext-diff", "--no-textconv"))
    argv.extend(rest)
    return argv


def _filter_overrides(binary: str, cwd: Path, env: dict[str, str], *, isolated: bool,
                      prefix: Sequence[str]) -> dict[str, str] | None:
    """Empty every configured clean/smudge filter driver; None when unknown.

    Reading configuration runs no project code; running a filter does. The
    overrides travel as environment-scoped configuration, which needs no
    quoting even for unusual driver names.
    """
    argv = command(binary, ["config", "--includes", "--null", "--name-only", "--get-regexp",
                            r"^filter\."], literal_pathspecs=False, isolated=isolated,
                   prefix=prefix)
    try:
        listing = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                 capture_output=True, timeout=DEFAULT_TIMEOUT, check=False,
                                 start_new_session=not WINDOWS)
    except (OSError, subprocess.SubprocessError):
        return None
    if listing.returncode == 1 and not listing.stdout:
        drivers: set[str] = set()
    elif listing.returncode:
        return None
    else:
        drivers = set()
        for raw in listing.stdout.split(b"\0"):
            name = raw.decode("utf-8", "surrogateescape")
            if name.count(".") >= 2:
                drivers.add(name[len("filter."):].rsplit(".", 1)[0])
    overrides = [(f"filter.{driver}.{key}", value) for driver in sorted(drivers)
                 for key, value in (("clean", ""), ("smudge", ""), ("process", ""),
                                    ("required", "false"))]
    result = {"GIT_CONFIG_COUNT": str(len(overrides))}
    for index, (key, value) in enumerate(overrides):
        result[f"GIT_CONFIG_KEY_{index}"] = key
        result[f"GIT_CONFIG_VALUE_{index}"] = value
    return result


def _stop(process: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, OSError):
        if WINDOWS:
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)


def run(cwd: Path, args: Sequence[str], *, input_data: bytes = b"",
        maximum: int = DEFAULT_MAXIMUM, timeout: float = DEFAULT_TIMEOUT,
        literal_pathspecs: bool = True, isolated: bool = False,
        env: dict[str, str] | None = None, prefix: Sequence[str] = ()) -> tuple[int, bytes, bool]:
    """Run one Git subcommand in ``cwd``: (exit code, bounded stdout, truncated).

    127 means that no usable Git exists, 128 that the filters could not be
    listed safely; neither runs the requested command. ``env`` adds variables
    (for example ``GIT_DIR`` of a Kira-owned repository); ``prefix`` adds
    global options such as ``--work-tree``.
    """
    binary = usable_git()
    if binary is None:
        return 127, b"", False
    child_env = environment(isolated=isolated, extra=env)
    overrides = _filter_overrides(binary, cwd, child_env, isolated=isolated, prefix=prefix)
    if overrides is None:
        return 128, b"", False
    child_env.update(overrides)
    argv = command(binary, args, literal_pathspecs=literal_pathspecs, isolated=isolated,
                   prefix=prefix)
    with tempfile.TemporaryFile() as source:
        source.write(input_data)
        source.seek(0)
        try:
            process = subprocess.Popen(argv, cwd=cwd, env=child_env, stdin=source,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       start_new_session=not WINDOWS)
        except OSError:
            return 127, b"", False
        assert process.stdout is not None
        stream = process.stdout
        output = bytearray()
        overflow = threading.Event()

        def read() -> None:
            # A reader thread works with pipes on every platform; select() on a
            # pipe does not exist on Windows.
            with contextlib.suppress(OSError, ValueError):
                while chunk := os.read(stream.fileno(), 65_536):
                    room = maximum - len(output)
                    output.extend(chunk[:room])
                    if len(chunk) > room:
                        overflow.set()
                        _stop(process)
                        return

        reader = threading.Thread(target=read, name="kira-git-output", daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout
        truncated = False
        try:
            try:
                process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                truncated = True
                _stop(process)
                process.wait()
            reader.join(timeout=1)
        except BaseException:
            _stop(process)
            process.wait()
            raise
        finally:
            stream.close()
        return process.returncode, bytes(output), truncated or overflow.is_set()
