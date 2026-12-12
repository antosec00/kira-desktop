"""Windows programs of the package: x64 with an asInvoker manifest, checked by the build; Kira's branded Python."""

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
    struct.pack_into("<II", optional, 32, 0x1000, 0x200)  # section and file alignment
    struct.pack_into("<I", optional, 60, 0x400)  # size of the headers
    directories = 112 if plus else 96
    struct.pack_into("<II", optional, directories + 16, rva, len(section))
    coff = struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, optional_size, 0x22)
    raw_size = (len(section) + 0x1FF) // 0x200 * 0x200
    table = struct.pack("<8sIIIIIIHHI", b".rsrc", len(section), rva, raw_size, 0x400,
                        0, 0, 0, 0, 0x40000040)
    headers = b"MZ" + b"\0" * 58 + struct.pack("<I", 0x40) + b"PE\0\0" + coff + bytes(optional) + table
    return headers.ljust(0x400, b"\0") + section.ljust(raw_size, b"\0")


MANIFEST = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><assembly xmlns="urn:schemas-microsoft-com:asm.v1" '
            b'manifestVersion="1.0"><trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>'
            b'<requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security></trustInfo>'
            b'</assembly>')


def test_build_refuses_a_program_without_manifest_or_not_x64(build_windows, tmp_path):
    good = {build_windows.RT_GROUP_ICON: b"\0" * 20, build_windows.RT_VERSION: b"\0" * 8,
            build_windows.RT_MANIFEST: MANIFEST}
    cases = {
        "good": (0x8664, True, good),
        "no-manifest": (0x8664, True, {k: v for k, v in good.items()
                                       if k != build_windows.RT_MANIFEST}),
        "requires-admin": (0x8664, True, {**good, build_windows.RT_MANIFEST:
                                          MANIFEST.replace(b"asInvoker", b"requireAdministrator")}),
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


def test_kira_executable_gets_icon_and_version_and_keeps_the_manifest(build_windows, tmp_path):
    source = tmp_path / "pythonw.exe"
    source.write_bytes(synthetic_pe(0x8664, True, {build_windows.RT_GROUP_ICON: b"\0" * 20,
                                                   build_windows.RT_VERSION: b"\0" * 8,
                                                   build_windows.RT_MANIFEST: MANIFEST}))
    target = tmp_path / "KiraDesktop.exe"
    build_windows.brand_executable(source, target, build_windows.WINDOWS_ICON,
                                   {"FileDescription": "Kira Desktop", "ProductVersion": "1.2.3"},
                                   "3.12.15", "1.2.3")
    resources = build_windows.pe_resources(target.read_bytes())
    icon = build_windows.WINDOWS_ICON.read_bytes()
    frames = struct.unpack_from("<HHH", icon, 0)[2]
    assert len(resources[build_windows.RT_ICON]) == frames
    # Every frame of the icon, byte for byte, in the order of the .ico file.
    ico_frames = []
    for index in range(frames):
        size, offset = struct.unpack_from("<II", icon, 6 + 16 * index + 8)
        ico_frames.append(icon[offset:offset + size])
    assert [data for _id, _language, data in resources[build_windows.RT_ICON]] == ico_frames
    group = resources[build_windows.RT_GROUP_ICON][0][2]
    assert struct.unpack_from("<HHH", group, 0) == (0, 1, frames)
    version = resources[build_windows.RT_VERSION][0][2]
    assert "Kira Desktop".encode("utf-16-le") in version and "1.2.3".encode("utf-16-le") in version
    assert resources[build_windows.RT_MANIFEST][0][2] == MANIFEST
    build_windows.verify_installer(target)
    # The program code is the same bytes: only a resource section is added.
    original = source.read_bytes()
    assert target.read_bytes()[0x400:len(original)] == original[0x400:]


def test_branding_refuses_signed_or_32_bit_programs(build_windows, tmp_path):
    resources = {build_windows.RT_MANIFEST: MANIFEST}
    program = tmp_path / "x86.exe"
    program.write_bytes(synthetic_pe(0x14C, False, resources))
    with pytest.raises(RuntimeError, match="not an x64 program"):
        build_windows.brand_executable(program, tmp_path / "out.exe", build_windows.WINDOWS_ICON, {}, "1", "1")
    data = bytearray(synthetic_pe(0x8664, True, resources))
    layout = build_windows._pe_layout(data)
    struct.pack_into("<II", data, layout["directories"] + 4 * 8, 0x2000, 16)
    program.write_bytes(bytes(data))
    with pytest.raises(RuntimeError, match="is signed"):
        build_windows.brand_executable(program, tmp_path / "out.exe", build_windows.WINDOWS_ICON, {}, "1", "1")


def test_resource_section_round_trips(build_windows):
    resources = {3: [(1, 1033, b"icon-one"), (2, 1033, b"icon-two")], 24: [(1, 1033, b"<manifest/>")]}
    section = build_windows.resource_section(resources, 0x1000)
    data = synthetic_pe(0x8664, True, {})
    layout = build_windows._pe_layout(data)
    rebuilt = bytearray(data[:0x400]) + section
    struct.pack_into("<II", rebuilt, layout["directories"] + 2 * 8, 0x1000, len(section))
    struct.pack_into("<IIII", rebuilt, layout["table"] + 8, len(section), 0x1000, len(section), 0x400)
    assert build_windows.pe_resources(rebuilt) == resources


@pytest.mark.skipif(os.environ.get("KIRA_TEST_INSTALLER_BUILD") != "1" or not (
    shutil.which("makensis") or os.environ.get("MAKENSIS")),
    reason="builds the real installer: set KIRA_TEST_INSTALLER_BUILD=1 with NSIS installed")
def test_real_installer_build_passes_its_own_check(build_windows, tmp_path):
    output = build_windows._build_windows_installer(tmp_path / "kira-desktop_windows_amd64_setup.exe")
    properties = build_windows.installer_properties(output)
    assert properties["machine"] == 0x8664 and properties["pe32_plus"]
    assert 'level="asInvoker"' in properties["manifest"]
    uninstaller = ROOT / "build/windows-installer/uninstaller/Uninstall Kira Desktop.exe"
    assert build_windows.installer_properties(uninstaller)["pe32_plus"]
