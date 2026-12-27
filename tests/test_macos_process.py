"""Darwin process records and native registration, with no external providers."""

import ctypes as ct
import errno
import os
import subprocess
import sys
from unittest.mock import Mock

import pytest

from kira.domain import macos_process as mac
from kira.domain import service_process, updating
from kira.domain.paths import Paths
from kira.service import processes as registry


def _sample(**changes):
    values = dict(pid=77, ppid=22, uid=501, pgid=77, status=2,
                  start_sec=1_700_000_000, start_usec=15)
    return mac._BSDInfo(**{**values, **changes})


def test_macos_record_and_session(monkeypatch):
    assert ct.sizeof(mac._BSDInfo) == 136
    assert mac._BSDInfo.start_sec.offset == 120
    monkeypatch.setattr(mac, "_read", lambda pid: _sample())
    monkeypatch.setattr(mac, "boot_id", lambda: "fixture-boot")
    monkeypatch.setattr(os, "getsid", lambda pid: 77, raising=False)
    info = mac.identity(77)
    assert info and registry.complete_identity(info)
    assert info["pid"] == info["pgid"] == info["sid"] == 77
    assert info["ppid"] == 22 and info["uid"] == 501
    assert info["start_ticks"] == "1700000000000015"
    assert not registry.same_process(info, {**info, "boot_id": "other-boot"})
    assert not registry.same_process(info, {**info, "start_ticks": "1700000000000016"})


def test_macos_recycled_pid_during_session_query(monkeypatch):
    rows = iter([_sample(), _sample(start_usec=16)])
    monkeypatch.setattr(mac, "_read", lambda pid: next(rows))
    monkeypatch.setattr(os, "getsid", lambda pid: 77, raising=False)
    with pytest.raises(OSError) as exc:
        mac.identity(77)
    assert exc.value.errno == errno.EAGAIN


def test_macos_inspection_errors_are_not_exit(monkeypatch):
    lib = Mock()
    monkeypatch.setattr(mac, "_libproc", lambda: lib)
    lib.proc_pidinfo.side_effect = lambda *args: (ct.set_errno(errno.EPERM), 0)[1]
    with pytest.raises(PermissionError):
        mac.identity(77)
    lib.proc_pidinfo.side_effect = lambda *args: (ct.set_errno(errno.ESRCH), 0)[1]
    assert mac.identity(77) is None
    lib.proc_pidinfo.side_effect = None
    lib.proc_pidinfo.return_value = 10
    with pytest.raises(OSError, match="Incomplete"):
        mac.identity(77)
    with pytest.raises(ValueError):
        mac.identity(2**32 + 77)


def test_macos_enumeration_retries_a_full_buffer(monkeypatch):
    def list_pids(kind, uid, buffer, size):
        assert kind == 4 and uid == os.getuid()
        if lib.proc_listpids.call_count == 1:
            return size
        buffer[0], buffer[1] = 77, 78
        return 2 * ct.sizeof(ct.c_int)

    lib = Mock()
    lib.proc_listpids.side_effect = list_pids
    monkeypatch.setattr(mac, "_libproc", lambda: lib)
    monkeypatch.setattr(mac, "identity", lambda pid: {"pid": 77} if pid == 77 else None)
    assert mac.processes() == [{"pid": 77}]
    assert lib.proc_listpids.call_count == 2


def test_macos_incomplete_snapshot_retried_once(monkeypatch):
    changed = BlockingIOError(errno.EAGAIN, "changed process")
    snapshot = Mock(side_effect=[changed, [{"pid": 77}], changed, changed])
    monkeypatch.setattr(mac, "_snapshot", snapshot)
    assert mac.processes() == [{"pid": 77}]
    with pytest.raises(BlockingIOError):
        mac.processes()
    assert snapshot.call_count == 4


def test_unreadable_process_does_not_release_profile_or_grant_authority(tmp_path, monkeypatch):
    paths = Paths(*(tmp_path / name for name in ("config", "data", "state", "runtime")))
    updating.begin(paths)
    denied = Mock(side_effect=PermissionError("unavailable"))
    monkeypatch.setattr(updating, "process_started", denied)
    monkeypatch.setattr(service_process, "process_started", denied)
    assert updating.active(paths)
    assert not service_process.same_process(os.getpid(), "123")
    assert not updating.active(paths, now=updating.time.time() + updating.MAX_SECONDS + 1)


@pytest.mark.skipif(sys.platform != "darwin", reason="Requires native macOS process APIs")
def test_macos_real_service_and_private_child():
    parent = os.getpid()
    me = registry.identity(parent)
    assert me and registry.complete_identity(me)
    assert me["uid"] == os.getuid() and me["boot_id"] == registry.boot_id()
    assert me["pgid"] == os.getpgrp() and me["sid"] == os.getsid(0)
    assert service_process.process_started(parent) == me["start_ticks"]
    with subprocess.Popen([sys.executable, "-I", "-c", "import sys; sys.stdin.read()"],
                          stdin=subprocess.PIPE, start_new_session=True) as child:
        try:
            row = registry.identity(child.pid)
            assert row and registry.complete_identity(row)
            assert row["ppid"] == parent and row["sid"] == row["pgid"] == child.pid
            assert registry.same_process(row, next(p for p in registry.processes() if p["pid"] == child.pid))
        finally:
            child.communicate(timeout=10)
        assert registry.observed(child.pid) is None
        assert service_process.process_started(child.pid) is None
