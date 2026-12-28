"""Read the product and version from an update package without running its code."""

import ctypes
from ctypes import wintypes
from pathlib import Path
import struct
import subprocess


def _windows_identity(path: Path) -> tuple[str, str]:
    api = ctypes.WinDLL("version.dll", winmode=0x800)  # type: ignore[attr-defined]
    dword = wintypes.DWORD
    pointer = ctypes.c_void_p
    api.GetFileVersionInfoSizeExW.argtypes = [dword, wintypes.LPCWSTR, ctypes.POINTER(dword)]
    api.GetFileVersionInfoSizeExW.restype = dword
    api.GetFileVersionInfoExW.argtypes = [dword, wintypes.LPCWSTR, dword, dword, pointer]
    api.VerQueryValueW.argtypes = [pointer, wintypes.LPCWSTR, ctypes.POINTER(pointer), ctypes.POINTER(wintypes.UINT)]
    # FILE_VER_GET_NEUTRAL selects the resource in the installer itself.
    neutral = 0x2
    length = api.GetFileVersionInfoSizeExW(neutral, str(path), None)
    if not 0 < length <= 1024 * 1024:
        raise ValueError("Missing or oversized Windows version resource")
    resource = ctypes.create_string_buffer(length)
    if not api.GetFileVersionInfoExW(neutral, str(path), 0, length, resource):
        raise ValueError("Invalid Windows version resource")

    def field(name: str, *, wide: bool = False) -> bytes:
        address, size = pointer(), wintypes.UINT()
        if not api.VerQueryValueW(resource, name, ctypes.byref(address), ctypes.byref(size)) or not address.value:
            return b""
        count = size.value * 2 if wide else size.value
        start = ctypes.addressof(resource)
        if address.value < start or address.value + count > start + length:
            raise ValueError("Invalid Windows version field")
        return ctypes.string_at(address.value, count)

    translations = field(r"\VarFileInfo\Translation")
    if len(translations) % 4:
        raise ValueError("Invalid Windows version translations")
    for language, codepage in struct.iter_unpack("<HH", translations):
        table = f"\\StringFileInfo\\{language:04x}{codepage:04x}\\"
        product = field(table + "ProductName", wide=True).decode("utf-16-le").rstrip("\0")
        version = field(table + "ProductVersion", wide=True).decode("utf-16-le").rstrip("\0")
        if product and version:
            return product, version
    raise ValueError("Missing Windows package identity")


def package_identity(path: Path, *, windows: bool) -> tuple[str, str]:
    if windows:
        return _windows_identity(path)
    result = subprocess.run(
        ["/usr/bin/dpkg-deb", "--show", "--showformat=${Package}\\n${Version}\\n", str(path)],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        encoding="utf-8", timeout=30,
    )
    product, version = result.stdout.splitlines()
    return product, version
