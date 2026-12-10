"""Kira Local downloads its pinned engine gently, verifies it first and extracts it safely."""

from dataclasses import replace
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import stat
import tarfile
import threading
import zipfile

import pytest

from kira.domain.paths import Paths
from kira.local_engine import LocalEngineError, install
from kira.local_engine.builds import LLAMA_CPP_BUILD, VARIANTS, Asset, Variant
from kira.local_engine.hardware import GpuProbe, choose_variant, cuda_driver_ok
from kira.local_engine.install import (InstallCancelled, WriteSettings, _Writer, install_engine, installed_engine)


class _Files(BaseHTTPRequestHandler):
    files: dict[str, bytes] = {}
    redirects: dict[str, str] = {}

    def do_GET(self):  # noqa: N802 - http.server API
        if self.path in self.redirects:
            self.send_response(302)
            self.send_header("Location", self.redirects[self.path])
            self.end_headers()
            return
        data = self.files.get(self.path)
        if data is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    handler = type("Files", (_Files,), {"files": {}, "redirects": {}})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield httpd, handler, f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(5)


def _paths(tmp_path: Path) -> Paths:
    return Paths(*(tmp_path / "kira" / part for part in ("config", "data", "state", "runtime")))


def _zip(entries: dict[str, bytes], links: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
        for name, target in (links or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, target)
    return buffer.getvalue()


def _tar(entries: list[tuple[str, str, bytes | str]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, kind, payload in entries:
            info = tarfile.TarInfo(name)
            if kind == "file":
                assert isinstance(payload, bytes)
                info.size, info.mode = len(payload), 0o755
                archive.addfile(info, io.BytesIO(payload))
            elif kind == "dir":
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                archive.addfile(info)
            else:
                info.type = tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE
                info.linkname = str(payload)
                archive.addfile(info)
    return buffer.getvalue()


def _variant(handler, base: str, archives: dict[str, bytes], *, system="windows", build=LLAMA_CPP_BUILD,
             variant_id="windows-test-x64") -> Variant:
    assets = []
    for name, data in archives.items():
        handler.files[f"/{name}"] = data
        assets.append(Asset(name, f"{base}/{name}", len(data), hashlib.sha256(data).hexdigest()))
    return Variant(variant_id, system, "cpu", tuple(assets), build)


FAST = WriteSettings(bytes_per_second=None, sync_every=1024, chunk_size=7)


def test_pinned_build_lists_every_required_variant_with_digests():
    assert set(VARIANTS) == {"windows-cuda-12.4-x64", "windows-vulkan-x64", "windows-cpu-x64",
                             "linux-vulkan-x64", "linux-cpu-x64"}
    for variant in VARIANTS.values():
        assert variant.assets and variant.server_name.startswith("llama-server")
        for asset in variant.assets:
            assert asset.url == f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_CPP_BUILD}/{asset.name}"
            assert re.fullmatch(r"[0-9a-f]{64}", asset.sha256) and asset.size > 1024 * 1024
    assert [asset.name for asset in VARIANTS["windows-cuda-12.4-x64"].assets][1].startswith("cudart-")


@pytest.mark.parametrize("probe, system, expected", [
    (GpuProbe(("NVIDIA GeForce RTX 3060",), "610.88", True), "windows", "windows-cuda-12.4-x64"),
    (GpuProbe(("NVIDIA GeForce GTX 1060",), "531.18", True), "windows", "windows-vulkan-x64"),
    (GpuProbe((), None, True), "windows", "windows-vulkan-x64"),
    (GpuProbe(), "windows", "windows-cpu-x64"),
    (GpuProbe(("NVIDIA GeForce RTX 3060",), "610.88", True), "linux", "linux-vulkan-x64"),
    (GpuProbe(), "linux", "linux-cpu-x64"),
])
def test_variant_choice_prefers_cuda_then_vulkan_then_cpu(probe, system, expected):
    assert choose_variant(probe, system, x64=True).id == expected


def test_variant_choice_refuses_unsupported_machines():
    assert cuda_driver_ok("windows", "551.61") and not cuda_driver_ok("windows", "garbage")
    with pytest.raises(LocalEngineError):
        choose_variant(GpuProbe(), "linux", x64=False)
    with pytest.raises(LocalEngineError):
        choose_variant(GpuProbe(), "darwin", x64=True)


def test_install_downloads_verifies_and_swaps_in_the_versioned_folder(tmp_path, server):
    _, handler, base = server
    paths = _paths(tmp_path)
    old = install.engine_dir(paths) / "b1-windows-old-x64"
    old.mkdir(parents=True)
    (old / "llama-server.exe").write_bytes(b"old")
    variant = _variant(handler, base, {
        "llama-bin.zip": _zip({"llama-server.exe": b"MZ server", "ggml.dll": b"dll" * 100}),
        "cudart.zip": _zip({"cudart64_12.dll": b"cuda" * 50}),
    })
    events = []
    engine = install_engine(paths, variant, progress=events.append, settings=FAST)
    assert engine.directory == install.engine_dir(paths) / f"{LLAMA_CPP_BUILD}-windows-test-x64"
    assert engine.server("windows").read_bytes() == b"MZ server"
    assert (engine.directory / "cudart64_12.dll").read_bytes() == b"cuda" * 50
    assert installed_engine(paths) == engine
    assert json.loads((install.engine_dir(paths) / "current.json").read_text())["variant"] == "windows-test-x64"
    assert sorted(entry.name for entry in install.engine_dir(paths).iterdir()) == [
        "b13120-windows-test-x64", "current.json"]
    phases = [event.phase for event in events]
    assert phases[0] == "download" and "extract" in phases and phases[-1] == "done"
    assert events[-2].phase == "extract" and events[-2].done == events[-2].total
    # Same build and variant: nothing is downloaded again.
    handler.files.clear()
    assert install_engine(paths, variant, settings=FAST) == engine


def test_a_wrong_checksum_is_rejected_before_extraction(tmp_path, server):
    _, handler, base = server
    paths = _paths(tmp_path)
    variant = _variant(handler, base, {"llama-bin.zip": _zip({"llama-server.exe": b"MZ"})})
    tampered = replace(variant.assets[0], sha256="0" * 64)
    with pytest.raises(LocalEngineError) as error:
        install_engine(paths, replace(variant, assets=(tampered,)), settings=FAST)
    assert error.value.code == "LOCAL_ENGINE_CHECKSUM"
    assert [entry.name for entry in install.engine_dir(paths).iterdir()] == []
    assert installed_engine(paths) is None


def test_a_longer_download_than_pinned_is_rejected(tmp_path, server):
    _, handler, base = server
    variant = _variant(handler, base, {"llama-bin.zip": _zip({"llama-server.exe": b"MZ"})})
    handler.files["/llama-bin.zip"] += b"extra"
    with pytest.raises(LocalEngineError) as error:
        install_engine(_paths(tmp_path), variant, settings=FAST)
    assert error.value.code == "LOCAL_ENGINE_CHECKSUM"


@pytest.mark.parametrize("archive", [
    _zip({"llama-server.exe": b"MZ", "../evil.dll": b"x"}),
    _zip({"llama-server.exe": b"MZ", "/abs/evil.dll": b"x"}),
    _zip({"llama-server.exe": b"MZ", "C:/evil.dll": b"x"}),
    _zip({"llama-server.exe": b"MZ", "sub\\..\\..\\evil.dll": b"x"}),
    _zip({"llama-server.exe": b"MZ"}, links={"link.dll": "../../outside"}),
    _zip({"llama-server.exe": b"MZ", "LLAMA-SERVER.EXE": b"other"}),
], ids=["dotdot", "absolute", "drive", "backslash", "symlink", "case-duplicate"])
def test_malicious_zip_archives_are_refused_and_leave_nothing(tmp_path, server, archive):
    _, handler, base = server
    paths = _paths(tmp_path)
    with pytest.raises(LocalEngineError) as error:
        install_engine(paths, _variant(handler, base, {"evil.zip": archive}), settings=FAST)
    assert error.value.code == "LOCAL_ENGINE_ARCHIVE"
    assert list(install.engine_dir(paths).iterdir()) == []
    assert not list(tmp_path.rglob("evil.dll"))


def test_linux_archive_top_folder_is_stripped_and_library_aliases_become_copies(tmp_path, server):
    _, handler, base = server
    archive = _tar([
        ("llama-b13120/", "dir", b""),
        ("llama-b13120/llama-server", "file", b"\x7fELF server"),
        ("llama-b13120/libllama.so.1.1.1", "file", b"library"),
        ("llama-b13120/libllama.so.1", "sym", "libllama.so.1.1.1"),
        ("llama-b13120/libllama.so", "sym", "libllama.so.1"),
    ])
    engine = install_engine(_paths(tmp_path), _variant(handler, base, {"llama.tar.gz": archive}, system="linux",
                                                       variant_id="linux-test-x64"), settings=FAST)
    server_path = engine.server("linux")
    assert server_path.read_bytes() == b"\x7fELF server" and server_path.stat().st_mode & 0o100
    for alias in ("libllama.so.1", "libllama.so"):
        assert not (engine.directory / alias).is_symlink()
        assert (engine.directory / alias).read_bytes() == b"library"


@pytest.mark.parametrize("entries", [
    [("llama-server", "file", b"x"), ("evil", "sym", "../../etc/passwd")],
    [("llama-server", "file", b"x"), ("evil", "sym", "/etc/passwd")],
    [("llama-server", "file", b"x"), ("evil", "sym", "missing.so")],
    [("llama-server", "file", b"x"), ("evil", "hard", "llama-server")],
    [("llama-server", "file", b"x"), ("../evil", "file", b"x")],
    [("llama-server", "file", b"x"), ("/tmp/evil", "file", b"x")],
], ids=["link-dotdot", "link-absolute", "link-dangling", "hardlink", "dotdot", "absolute"])
def test_malicious_tar_archives_are_refused(tmp_path, server, entries):
    _, handler, base = server
    paths = _paths(tmp_path)
    with pytest.raises(LocalEngineError) as error:
        install_engine(paths, _variant(handler, base, {"evil.tar.gz": _tar(entries)}, system="linux"), settings=FAST)
    assert error.value.code == "LOCAL_ENGINE_ARCHIVE"
    assert list(install.engine_dir(paths).iterdir()) == []


def test_an_archive_without_llama_server_is_refused(tmp_path, server):
    _, handler, base = server
    with pytest.raises(LocalEngineError) as error:
        install_engine(_paths(tmp_path), _variant(handler, base, {"a.zip": _zip({"other.exe": b"MZ"})}),
                       settings=FAST)
    assert "llama-server.exe" in str(error.value)


def test_cancelling_stops_the_download_and_removes_partial_files(tmp_path, server):
    _, handler, base = server
    paths = _paths(tmp_path)
    cancel = threading.Event()

    def progress(event):
        if event.phase == "download" and event.done > 50:
            cancel.set()

    variant = _variant(handler, base, {"llama-bin.zip": _zip({"llama-server.exe": b"MZ" * 500})})
    with pytest.raises(InstallCancelled):
        install_engine(paths, variant, progress=progress, cancel=cancel, settings=FAST)
    assert list(install.engine_dir(paths).iterdir()) == []


def test_not_enough_disk_space_is_reported_before_downloading(tmp_path, server, monkeypatch):
    httpd, handler, base = server
    monkeypatch.setattr(install, "_free_space", lambda path: 1024)
    variant = _variant(handler, base, {"llama-bin.zip": _zip({"llama-server.exe": b"MZ"})})
    handler.files.clear()  # a request would fail with 404, not with the disk message
    with pytest.raises(LocalEngineError) as error:
        install_engine(_paths(tmp_path), variant, settings=FAST)
    assert error.value.code == "LOCAL_ENGINE_DISK_SPACE"


def test_redirects_to_insecure_addresses_are_refused(tmp_path, server):
    _, handler, base = server
    variant = _variant(handler, base, {"llama-bin.zip": _zip({"llama-server.exe": b"MZ"})})
    handler.redirects["/llama-bin.zip"] = "http://example.invalid/llama-bin.zip"
    with pytest.raises(LocalEngineError) as error:
        install_engine(_paths(tmp_path), variant, settings=FAST)
    assert error.value.code == "LOCAL_ENGINE_DOWNLOAD"


def test_writes_are_rate_limited_and_flushed_in_moderate_blocks(tmp_path):
    waits = []

    class Recorder(threading.Event):
        def wait(self, timeout=None):
            waits.append(timeout)
            return False

    now = [0.0]
    writer = _Writer(WriteSettings(bytes_per_second=1000, sync_every=1500, chunk_size=500), Recorder(),
                     clock=lambda: now[0])
    syncs = []
    with open(tmp_path / "out", "wb") as stream:
        original = writer.sync
        writer.sync = lambda s: (syncs.append(writer.written), original(s))
        for _ in range(4):
            writer.write(stream, b"x" * 500)
    assert waits == [0.5, 1.0, 1.5, 2.0]
    assert syncs == [1500]
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(InstallCancelled), open(tmp_path / "other", "wb") as stream:
        _Writer(WriteSettings(), cancelled).write(stream, b"x")


def test_the_installed_files_are_recorded_and_any_change_is_refused(tmp_path, server):
    _, handler, base = server
    paths = _paths(tmp_path)
    variant = _variant(handler, base, {"llama-bin.zip": _zip({"llama-server.exe": b"MZ server",
                                                              "ggml.dll": b"dll" * 100})})
    engine = install_engine(paths, variant, settings=FAST)
    record = json.loads((install.engine_dir(paths) / "current.json").read_text())
    assert record["files"] == {"ggml.dll": hashlib.sha256(b"dll" * 100).hexdigest(),
                               "llama-server.exe": hashlib.sha256(b"MZ server").hexdigest()}
    install.verify_engine(paths, engine)

    def refused(change):
        change()
        with pytest.raises(LocalEngineError) as error:
            install.verify_engine(paths, engine)
        assert error.value.code == "LOCAL_ENGINE_MODIFIED" and "Reinstall" in str(error.value)
        return str(error.value)

    assert "ggml.dll was changed" in refused(lambda: (engine.directory / "ggml.dll").write_bytes(b"evil"))
    (engine.directory / "ggml.dll").write_bytes(b"dll" * 100)
    assert "version.dll was added" in refused(lambda: (engine.directory / "version.dll").write_bytes(b"x"))
    (engine.directory / "version.dll").unlink()
    install.verify_engine(paths, engine)
    assert "is missing" in refused(lambda: (engine.directory / "ggml.dll").unlink())
    # An engine without a record (installed by an older Kira) is refused as well.
    (install.engine_dir(paths) / "current.json").write_text(json.dumps(
        {"build": record["build"], "variant": record["variant"], "folder": record["folder"]}))
    assert "no record" in refused(lambda: None)
    # Reinstalling starts from nothing: the next use downloads the engine again.
    assert install.remove_engine(paths) and installed_engine(paths) is None
    assert list(install.engine_dir(paths).iterdir()) == []
