"""Regression checks for file references collected by Research and Workspace."""

import os
from types import SimpleNamespace

import pytest

from kira.domain.contracts import KiraError
from kira.tools import filesystem


def test_rewritten_stable_reference(tmp_path):
    target = tmp_path / "note.txt"
    tools = filesystem.FileTools(tmp_path)
    for data in (b"alpha", b"bravo", b"x" * 200_000):
        target.write_bytes(data)
        assert tools.hash_file(target.name) == {
            "path": target.name, "sha256": filesystem.digest(data), "bytes": len(data),
        }


@pytest.mark.parametrize("change", ["none", "replacement", "path_ctime", "handle_ctime"])
def test_windows_reference_compares_times_within_the_same_metadata_source(tmp_path, monkeypatch, change):
    target = tmp_path / "note.txt"
    target.write_bytes(b"alpha")
    tools = filesystem.FileTools(tmp_path)
    stat, fstat, read = os.stat, os.fstat, os.read
    reading = False

    def snapshot(info, ctime, ino):
        return SimpleNamespace(st_mode=info.st_mode, st_dev=info.st_dev, st_ino=ino,
                               st_size=info.st_size, st_mtime_ns=info.st_mtime_ns, st_ctime_ns=ctime)

    def path_stat(path, *args, **kwargs):
        info = stat(path, *args, **kwargs)
        if path != target.name:
            return info
        return snapshot(info, 1 + (reading and change == "path_ctime"),
                        info.st_ino + (reading and change == "replacement"))

    def handle_stat(fd):
        info = fstat(fd)
        return snapshot(info, 100 + (reading and change == "handle_ctime"), info.st_ino)

    def read_block(fd, count):
        nonlocal reading
        reading = True
        return read(fd, count)

    monkeypatch.setattr(filesystem, "WINDOWS", True)
    monkeypatch.setattr(os, "stat", path_stat)
    monkeypatch.setattr(os, "fstat", handle_stat)
    monkeypatch.setattr(os, "read", read_block)
    if change == "none":
        assert tools.hash_file(target.name)["sha256"] == filesystem.digest(b"alpha")
    else:
        with pytest.raises(KiraError) as error:
            tools.hash_file(target.name)
        assert error.value.code == "CONFLICT"


def test_rejects_write_during_reference_read(tmp_path, monkeypatch):
    target = tmp_path / "note.txt"
    target.write_bytes(b"alpha")
    read = os.read

    def read_block(fd, count):
        data = read(fd, count)
        if data:
            target.write_bytes(b"other content")
        return data

    monkeypatch.setattr(os, "read", read_block)
    with pytest.raises(KiraError) as error:
        filesystem.FileTools(tmp_path).hash_file(target.name)
    assert error.value.code == "CONFLICT"
