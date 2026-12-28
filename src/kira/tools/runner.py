"""Explicit argv execution in a Kira-owned process group, with bounded capture."""

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from kira.domain import oom
from kira.domain.contracts import KiraError
from kira.tools import sandbox
from kira.tools.sandbox import SANDBOX_MODES, sandbox_tmpdir

# Commands create project files (git clone, package managers, build output) with
# the conventional user default, independent of the umask of the service that
# starts them (the packaged systemd unit uses UMask=0077 for Kira's own data).
COMMAND_UMASK = 0o022
STREAM_LIMIT = 64 * 1024


def command_preexec(confine: Callable[[], None] | None = None) -> Callable[[], None] | None:
    """What a command's child does before exec on Linux: a higher memory score, then its confinement.

    The higher score makes the kernel end the command, not Kira's service, when
    the computer runs out of memory; the programs the command starts inherit it.
    """
    if not sys.platform.startswith("linux"):
        return confine

    def setup() -> None:
        oom.raise_own_score()
        if confine is not None:
            confine()

    return setup


def out_of_memory_record(before: int | None, after: int | None, returncode: int | None, *,
                         stopped_by_kira: bool) -> dict[str, str] | None:
    """The receipt's note when the system ended the command for lack of memory.

    The command (or, for a shell, the program it waited for) ended with SIGKILL,
    Kira did not send it, and the kernel's count of processes ended for lack of
    memory grew while it ran.
    """
    if (stopped_by_kira or before is None or after is None or after <= before
            or returncode not in {-signal.SIGKILL, 128 + signal.SIGKILL}):
        return None
    return {"code": "command_out_of_memory",
            "message": "The system ended this command because the computer ran out of memory"}


def command_environment() -> dict[str, str]:
    allowed = {"PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "USER", "LOGNAME"}
    if sys.platform == "win32":
        win_allowed = allowed | {
            "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
            "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "COMMONPROGRAMFILES",
            "COMMONPROGRAMFILES(X86)", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
        }
        result = {key: value for key, value in os.environ.items() if key.upper() in win_allowed}
        extra_paths: list[str] = []
        py_dir = str(Path(sys.executable).resolve().parent)
        if py_dir:
            extra_paths.append(py_dir)
            scripts_dir = str(Path(py_dir) / "Scripts")
            if Path(scripts_dir).is_dir():
                extra_paths.append(scripts_dir)
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        for rel in (r"Git\cmd", r"Git\bin", r"Git\usr\bin"):
            candidate = Path(prog_files) / rel
            if candidate.is_dir():
                extra_paths.append(str(candidate))
        current_path = result.get("PATH") or result.get("Path") or ""
        result["PATH"] = os.pathsep.join([*extra_paths, current_path]) if current_path else os.pathsep.join(extra_paths)
        result.setdefault("HOME", os.environ.get("USERPROFILE", str(Path.home())))
    else:
        result = {key: value for key, value in os.environ.items() if key in allowed}
        result.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    result["PYTHONUNBUFFERED"] = "1"
    return result


class CommandRunner:
    def __init__(self, *, max_output_bytes: int = 1_048_576, timeout: float = 120) -> None:
        self.max_output_bytes = max_output_bytes
        self.timeout = timeout

    async def run(self, root: Path, args: dict[str, Any], cancel: asyncio.Event,
                  *, sandbox_mode: str = "unrestricted") -> dict[str, Any]:
        if sandbox_mode not in SANDBOX_MODES:
            raise KiraError("INVALID_ARGUMENT", f"Unsupported sandbox mode: {sandbox_mode}")
        argv = args.get("argv")
        requested = args.get("timeout", self.timeout)
        if (not isinstance(argv, list) or not argv or len(argv) > 256
                or any(not isinstance(item, str) or "\0" in item for item in argv)
                or sum(len(item) for item in argv) > 131072 or not argv[0]):
            raise KiraError("INVALID_ARGUMENT", "argv must be a nonempty bounded list of strings")
        if (isinstance(requested, bool) or not isinstance(requested, (int, float))
                or not 0 < requested <= 86400):
            raise KiraError("INVALID_ARGUMENT", "timeout must be between 0 and 86400 seconds")
        # A requested timeout can shorten the user's configured tool timeout, never extend it.
        timeout = min(float(requested), float(self.timeout))
        if cancel.is_set():
            return {"ok": False, "cancelled": True, "exit_code": None, "stdout": "", "stderr": ""}
        started = time.monotonic()
        loop = asyncio.get_running_loop()
        # Decided once, so the result states exactly what this process got.
        applied = sandbox.confinement(sandbox_mode)
        confine = sandbox.sandbox_preexec(root, sandbox_mode) if applied == "landlock" else None
        exec_argv = list(argv)
        env = command_environment()
        if confine is not None:
            env["TMPDIR"] = str(sandbox_tmpdir(root))
        preexec = command_preexec(confine)
        if sys.platform == "win32" and exec_argv:
            cmd0 = exec_argv[0]
            if cmd0 in {"python3", "python"}:
                resolved_py = shutil.which("python", path=env.get("PATH"))
                exec_argv[0] = resolved_py if (resolved_py and "WindowsApps" not in resolved_py) else sys.executable
            else:
                resolved_cmd = shutil.which(cmd0, path=env.get("PATH"))
                if resolved_cmd:
                    exec_argv[0] = resolved_cmd
        oom_kills_before = oom.oom_kill_count()
        # The transport is kept so the pipes can be closed even when a process
        # outside the owned group still holds their write ends.
        try:
            with ExitStack() as opened:
                options: dict[str, Any] = {}
                cwd = root
                if applied == "bwrap":
                    root_fd = opened.enter_context(sandbox.open_project_root(root))
                    exec_argv = sandbox.wrap_bwrap_argv(exec_argv, root, sandbox_mode, root_fd)
                    options["pass_fds"] = (root_fd,)
                    cwd = Path(f"/proc/self/fd/{root_fd}")
                transport, protocol = await loop.subprocess_exec(
                    lambda: asyncio.subprocess.SubprocessStreamProtocol(limit=STREAM_LIMIT, loop=loop),
                    *exec_argv, cwd=cwd, env=env, start_new_session=True,
                    umask=COMMAND_UMASK, preexec_fn=preexec, stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, **options)
        except subprocess.SubprocessError as exc:
            # The confinement could not be enforced in the child: nothing ran.
            raise KiraError("SANDBOX_FAILED", "The write confinement could not be applied; "
                            "the command was not run") from exc
        proc = asyncio.subprocess.Process(transport, protocol, loop)
        chunks: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
        total = 0
        discarded = 0

        async def drain(stream: asyncio.StreamReader | None, name: str) -> None:
            nonlocal total, discarded
            assert stream is not None
            while chunk := await stream.read(16384):
                keep = min(len(chunk), max(0, self.max_output_bytes - total))
                chunks[name].extend(chunk[:keep])
                total += keep
                discarded += len(chunk) - keep

        drains = [asyncio.create_task(drain(proc.stdout, "stdout")),
                  asyncio.create_task(drain(proc.stderr, "stderr"))]
        waiter = asyncio.create_task(proc.wait())
        async def direct_exit() -> None:
            # asyncio Process.wait() can include pipe closure; inherited pipes must
            # not turn an already-exited parent into a whole tool-timeout wait.
            while proc.returncode is None:
                await asyncio.sleep(0.02)

        exited = asyncio.create_task(direct_exit())
        cancellation = asyncio.create_task(cancel.wait())
        timed_out = False
        cancelled = False
        background_terminated = False
        detached = False

        async def drained(seconds: float) -> bool:
            _, pending = await asyncio.wait(drains, timeout=seconds)
            return not pending

        async def terminate() -> bool:
            """Signal the owned process group; report whether it still existed."""
            # This process group was created by this invocation and remains owned until
            # its streams close. Never reload arbitrary persisted PIDs after a restart.
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                return False
            await asyncio.wait({waiter}, timeout=0.6)
            await asyncio.wait(drains, timeout=0.3)
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            return True

        try:
            done, _ = await asyncio.wait({exited, cancellation}, timeout=timeout,
                                         return_when=asyncio.FIRST_COMPLETED)
            cancelled = cancel.is_set()
            timed_out = not done
            if cancelled or timed_out:
                await terminate()
            # An exited parent can leave children holding pipes: terminate its owned group.
            if not await drained(0.5):
                signalled = await terminate()
                background_terminated = signalled and not (cancelled or timed_out)
                if not await drained(2):
                    # A descendant that left the process group (for example with
                    # setsid) still holds the pipes. Stop reading and close them:
                    # the captured output and exit status are reported as they are.
                    detached = True
                    transport.close()
                    await drained(1)
                    await asyncio.wait({waiter}, timeout=2)
            if not detached:
                await waiter
        except asyncio.CancelledError:
            # Cleanup is bounded and never replaces the cancellation itself.
            try:
                await terminate()
                await asyncio.wait({*drains, waiter}, timeout=3)
            finally:
                transport.close()
            raise
        finally:
            cancellation.cancel()
            exited.cancel()
            for task in (*drains, waiter):
                if not task.done():
                    task.cancel()
            await asyncio.gather(cancellation, exited, *drains, waiter, return_exceptions=True)
            transport.close()
        result = {
            "ok": (proc.returncode == 0 and not timed_out and not cancelled
                   and not background_terminated and not detached),
            "argv": argv, "cwd": str(root), "exit_code": proc.returncode,
            "signal": -proc.returncode if proc.returncode is not None and proc.returncode < 0 else None,
            "stdout": chunks["stdout"].decode("utf-8", "replace"),
            "stderr": chunks["stderr"].decode("utf-8", "replace"),
            "truncated": discarded > 0, "discarded_bytes": discarded,
            "timeout": timed_out, "timeout_seconds": timeout, "cancelled": cancelled,
            "background_processes_terminated": background_terminated,
            "duration_seconds": round(time.monotonic() - started, 4),
            "write_confinement": sandbox.confinement_record(sandbox_mode, applied),
        }
        if detached:
            result["detached_pipe_holder"] = True
        memory = out_of_memory_record(oom_kills_before, oom.oom_kill_count(), proc.returncode,
                                      stopped_by_kira=timed_out or cancelled or background_terminated)
        if memory is not None:
            result["out_of_memory"] = memory
        return result
