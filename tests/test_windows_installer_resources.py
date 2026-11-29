"""The Windows installer is built as x64 with an asInvoker manifest, and the build checks it."""

from __future__ import annotations

import importlib.util
import os
import shutil
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def build_windows():
    spec = importlib.util.spec_from_file_location("kira_build_windows_resources",
                                                  ROOT / "scripts/build_windows.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def res_entries(data: bytes) -> list[tuple[int, int, bytes]]:
    """(type, name, data) of every ordinal entry in a .res file."""
    entries, offset = [], 0
    while offset < len(data):
        size, header = struct.unpack_from("<II", data, offset)
        _, kind, _, name = struct.unpack_from("<HHHH", data, offset + 8)
        entries.append((kind, name, data[offset + header:offset + header + size]))
        offset += header + size + (-size % 4)
    return entries


def synthetic_pe(machine: int, plus: bool, resources: dict[int, bytes]) -> bytes:
    """A minimal PE image with one .rsrc section holding ``resources`` (type -> data)."""
    rva = 0x1000
    tree = bytearray()
    count = len(resources)
    tree += struct.pack("<IIHHHH", 0, 0, 0, 0, 0, count)
    leaf_dirs, data_entries = [], []
    for index, kind in enumerate(sorted(resources)):
        tree += struct.pack("<II", kind, 0)
        leaf_dirs.append((len(tree) - 4, kind))
    blobs = bytearray()
    for slot, kind in leaf_dirs:
        name_dir = len(tree)
        struct.pack_into("<I", tree, slot, 0x80000000 | name_dir)
        tree += struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1) + struct.pack("<II", 1, 0)
        lang_dir = len(tree)
        struct.pack_into("<I", tree, name_dir + 16 + 4, 0x80000000 | lang_dir)
        tree += struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1) + struct.pack("<II", 0, 0)
        data_entries.append((lang_dir + 16 + 4, len(tree), kind))
        tree += struct.pack("<IIII", 0, 0, 0, 0)
    for slot, entry, kind in data_entries:
        struct.pack_into("<I", tree, slot, entry)
        blob = resources[kind]
        struct.pack_into("<II", tree, entry, 0, len(blob))
        blobs_offset = len(blobs)
        blobs += blob + b"\0" * (-len(blob) % 4)
        data_entries[data_entries.index((slot, entry, kind))] = (blobs_offset, entry, kind)
    for blobs_offset, entry, _kind in data_entries:
        struct.pack_into("<I", tree, entry, rva + len(tree) + blobs_offset)
    section = bytes(tree + blobs)
    optional_size = 240 if plus else 224
    optional = bytearray(optional_size)
    struct.pack_into("<H", optional, 0, 0x20B if plus else 0x10B)
    directories = 112 if plus else 96
    struct.pack_into("<II", optional, directories + 16, rva, len(section))
    coff = struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, optional_size, 0x22)
    table = struct.pack("<8sIIIIIIHHI", b".rsrc", len(section), rva, len(section), 0x400,
                        0, 0, 0, 0, 0x40000040)
    headers = b"MZ" + b"\0" * 58 + struct.pack("<I", 0x40) + b"PE\0\0" + coff + bytes(optional) + table
    return headers.ljust(0x400, b"\0") + section


def test_resources_carry_icon_version_and_as_invoker_manifest(build_windows, tmp_path):
    icon = tmp_path / "kira.ico"
    build_windows._write_ico_from_png(build_windows.ICON_PNG, icon)
    entries = res_entries(build_windows._installer_resources(icon, "0.32.2", "setup.exe"))
    kinds = [kind for kind, _, _ in entries]
    assert kinds[0] == 0 and entries[0][2] == b""  # The empty header entry of every .res file.
    assert {build_windows.RT_ICON, build_windows.RT_GROUP_ICON, build_windows.RT_VERSION,
            build_windows.RT_MANIFEST} <= set(kinds)
    manifest = next(data for kind, _, data in entries if kind == build_windows.RT_MANIFEST)
    assert b'level="asInvoker"' in manifest and b'uiAccess="false"' in manifest
    version = next(data for kind, _, data in entries if kind == build_windows.RT_VERSION)
    assert "0.32.2.0".encode("utf-16-le") in version and "setup.exe".encode("utf-16-le") in version
    assert struct.unpack_from("<H", version, 0)[0] == len(version)


def test_build_refuses_an_installer_without_manifest_or_not_x64(build_windows, tmp_path):
    manifest = build_windows.INSTALLER_MANIFEST
    good = {build_windows.RT_GROUP_ICON: b"\0" * 20, build_windows.RT_VERSION: b"\0" * 8,
            build_windows.RT_MANIFEST: manifest}
    cases = {
        "good": (0x8664, True, good),
        "no-manifest": (0x8664, True, {k: v for k, v in good.items()
                                       if k != build_windows.RT_MANIFEST}),
        "requires-admin": (0x8664, True, {**good, build_windows.RT_MANIFEST:
                                          manifest.replace(b"asInvoker", b"requireAdministrator")}),
        "32-bit": (0x14C, False, good),
    }
    for name, (machine, plus, resources) in cases.items():
        path = tmp_path / f"{name}.exe"
        path.write_bytes(synthetic_pe(machine, plus, resources))
        if name == "good":
            build_windows.verify_installer(path)
            assert build_windows.installer_properties(path)["resource_types"] == sorted(good)
        else:
            with pytest.raises(RuntimeError, match="not releasable"):
                build_windows.verify_installer(path)


def test_both_compilers_build_x64_from_the_same_resources(build_windows):
    source = (ROOT / "scripts/build_windows.py").read_text()
    assert source.count("/platform:x64") == 1 and source.count("-platform:x64") == 1
    assert "/win32res:" in source and "-win32res:" in source and "win32icon" not in source
    assert "verify_installer(output_exe)" in source


@pytest.mark.skipif(os.environ.get("KIRA_TEST_INSTALLER_BUILD") != "1" or not (
    shutil.which("mcs") or Path("/mnt/c/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe").is_file()),
    reason="builds the real installer: set KIRA_TEST_INSTALLER_BUILD=1 with mono-mcs or csc.exe")
def test_real_installer_build_passes_its_own_check(build_windows, tmp_path):
    output = build_windows._build_windows_installer(tmp_path / "kira-desktop_windows_amd64_setup.exe")
    properties = build_windows.installer_properties(output)
    assert properties["machine"] == 0x8664 and properties["pe32_plus"]
    assert 'level="asInvoker"' in properties["manifest"]
