"""Read macOS process identities without shell commands or a Linux /proc mount.

Darwin has one PID space per boot. The boot session UUID and the kernel's
microsecond creation time distinguish old records from a reused PID. This
module only observes processes. It never gives permission to signal by PID.
"""

from __future__ import annotations

import ctypes as ct
import errno
from functools import lru_cache
import os
from uuid import UUID

from kira.domain.contracts import Json

# Darwin <sys/proc_info.h> and <sys/proc.h>.
_PROC_UID_ONLY = 4
_PROC_PIDTBSDINFO = 3
_SZOMB = 5
_STATES = {1: "I", 2: "R", 3: "S", 4: "T"}


class _BSDInfo(ct.Structure):
    """Layout of struct proc_bsdinfo in the macOS SDK (MAXCOMLEN is 16)."""

    _fields_ = [
        ("flags", ct.c_uint32), ("status", ct.c_uint32), ("xstatus", ct.c_uint32),
        ("pid", ct.c_uint32), ("ppid", ct.c_uint32),
        ("uid", ct.c_uint32), ("gid", ct.c_uint32), ("ruid", ct.c_uint32),
        ("rgid", ct.c_uint32), ("svuid", ct.c_uint32), ("svgid", ct.c_uint32),
        ("reserved", ct.c_uint32), ("comm", ct.c_char * 16), ("name", ct.c_char * 32),
        ("nfiles", ct.c_uint32), ("pgid", ct.c_uint32), ("pjobc", ct.c_uint32),
        ("tdev", ct.c_uint32), ("tpgid", ct.c_uint32), ("nice", ct.c_int32),
        ("start_sec", ct.c_uint64), ("start_usec", ct.c_uint64),
    ]


@lru_cache(maxsize=1)
def _libproc() -> ct.CDLL:
    lib = ct.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    lib.proc_pidinfo.argtypes = [ct.c_int, ct.c_int, ct.c_uint64, ct.c_void_p, ct.c_int]
    lib.proc_pidinfo.restype = ct.c_int
    lib.proc_listpids.argtypes = [ct.c_uint32, ct.c_uint32, ct.c_void_p, ct.c_int]
    lib.proc_listpids.restype = ct.c_int
    return lib


@lru_cache(maxsize=1)
def boot_id() -> str:
    """Use a stable boot identifier, independent of wall clock corrections."""
    query = ct.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).sysctlbyname
    query.argtypes = [ct.c_char_p, ct.c_void_p, ct.POINTER(ct.c_size_t), ct.c_void_p, ct.c_size_t]
    query.restype = ct.c_int
    buf = ct.create_string_buffer(64)
    size = ct.c_size_t(ct.sizeof(buf))
    if query(b"kern.bootsessionuuid", buf, ct.byref(size), None, 0) != 0:
        raise OSError(ct.get_errno(), "Cannot read the macOS boot session")
    return "darwin-" + UUID(buf.value.decode("ascii")).hex


def pid_namespace() -> dict[str, int]:
    # The registry also checks boot_id separately, including during recovery.
    return {"device": 0, "inode": 1}


def _read(pid: int) -> _BSDInfo | None:
    if type(pid) is not int or not 0 < pid < 2**31:
        raise ValueError("Invalid process ID")
    info = _BSDInfo()
    ct.set_errno(0)
    count = _libproc().proc_pidinfo(pid, _PROC_PIDTBSDINFO, 0, ct.byref(info), ct.sizeof(info))
    if count <= 0:
        error = ct.get_errno()
        if error == errno.ESRCH:
            return None
        # An inaccessible process is not proof of exit.
        raise OSError(error or errno.EIO, "Cannot inspect macOS process")
    if (count != ct.sizeof(info) or info.pid != pid
            or not info.start_sec or info.start_usec >= 1_000_000):
        raise OSError(errno.EIO, "Incomplete macOS process identity")
    return None if info.status == _SZOMB else info


def _started(info: _BSDInfo) -> str:
    return str(info.start_sec * 1_000_000 + info.start_usec)


def process_started(pid: int) -> str | None:
    info = _read(pid)
    return _started(info) if info is not None else None


def identity(pid: int) -> Json | None:
    info = _read(pid)
    if info is None:
        return None
    try:
        sid = os.getsid(pid)
    except ProcessLookupError:
        return None
    # getsid is a separate syscall. Reject a mixed snapshot if the PID was
    # recycled or group membership changed across the two reads.
    after = _read(pid)
    if after is None:
        return None
    if (info.start_sec, info.start_usec, info.uid, info.pgid) != (
            after.start_sec, after.start_usec, after.uid, after.pgid):
        raise OSError(errno.EAGAIN, "macOS process identity changed during inspection")
    return {
        "pid": pid, "uid": info.uid, "boot_id": boot_id(), "state": _STATES.get(after.status, "?"),
        "ppid": after.ppid, "pgid": info.pgid, "sid": sid,
        "start_ticks": _started(info),
        "pid_namespace": pid_namespace(),
    }


def processes() -> list[Json]:
    """Take a bounded, complete snapshot of the current user's process IDs."""
    try:
        return _snapshot()
    except BlockingIOError as exc:
        # A short-lived child may change session during enumeration. Retry
        # once, but never treat an incomplete process list as proof of exit.
        if exc.errno != errno.EAGAIN:
            raise
        return _snapshot()


def _snapshot() -> list[Json]:
    listpids = _libproc().proc_listpids
    uid = os.getuid()
    capacity = 256
    for _ in range(10):
        ids = (ct.c_int * capacity)()
        size = ct.sizeof(ids)
        ct.set_errno(0)
        count = listpids(_PROC_UID_ONLY, uid, ids, size)
        if count <= 0 or count % ct.sizeof(ct.c_int):
            raise OSError(ct.get_errno() or errno.EIO, "Cannot list macOS processes")
        if count < size:
            result = []
            for pid in ids[:count // ct.sizeof(ct.c_int)]:
                if pid > 0:
                    row = identity(pid)
                    if row is not None:
                        result.append(row)
            return result
        capacity *= 2
    raise OSError(errno.EAGAIN, "Incomplete macOS process list")
