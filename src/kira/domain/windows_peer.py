"""Check which Windows account owns the other end of a connected IPv4 loopback socket."""

from __future__ import annotations

import ctypes
import os
import socket
import struct
from ctypes import wintypes


def _peer_pid(table: bytes, client_port: int, service_port: int) -> int:
    # MIB_TCPTABLE_OWNER_PID contains a DWORD count followed by rows of six DWORDs.
    row = struct.Struct("<6I")
    if len(table) < 4:
        return 0
    count, = struct.unpack_from("<I", table)
    if count > (len(table) - 4) // row.size:
        return 0
    loopback = int.from_bytes(socket.inet_aton("127.0.0.1"), "little")
    for offset in range(4, 4 + count * row.size, row.size):
        state, local_ip, local, remote_ip, remote, pid = row.unpack_from(table, offset)
        if (state == 5 and local_ip == remote_ip == loopback
                and socket.ntohs(local & 0xFFFF) == service_port
                and socket.ntohs(remote & 0xFFFF) == client_port):
            return pid
    return 0


def same_user_peer(client_port: int, service_port: int) -> bool:
    """Compare process-token user SIDs for the established connection, before sending any IPC."""
    if not (0 < client_port <= 65535 and 0 < service_port <= 65535):
        return False
    # Imported lazily, only by the native Windows transport.
    dll = ctypes.WinDLL  # type: ignore[attr-defined]
    tcp = dll("iphlpapi", winmode=0x800).GetExtendedTcpTable
    tcp.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
                    wintypes.DWORD, ctypes.c_int, wintypes.DWORD]
    tcp.restype = wintypes.DWORD
    size = wintypes.DWORD()
    # AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS. The table can grow between calls.
    buf = None
    for _ in range(4):
        rc = tcp(buf, ctypes.byref(size), False, socket.AF_INET, 4, 0)
        if rc == 0 and buf is not None:
            break
        if rc != 122 or not 4 <= size.value <= 16 * 1024 * 1024:
            return False
        buf = ctypes.create_string_buffer(size.value)
    else:
        return False
    if buf is None:
        return False
    pid = _peer_pid(buf.raw[:size.value], client_port, service_port)
    if not pid:
        return False
    if pid == os.getpid():
        return True

    kernel = dll("kernel32", winmode=0x800)
    security = dll("advapi32", winmode=0x800)
    handle = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = handle
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = handle
    kernel.CloseHandle.argtypes = [handle]
    security.OpenProcessToken.argtypes = [handle, wintypes.DWORD, ctypes.POINTER(handle)]
    security.GetTokenInformation.argtypes = [handle, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
    security.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    def token_user(process: int) -> ctypes.Array[ctypes.c_char] | None:
        token = handle()
        if not security.OpenProcessToken(process, 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return None
        try:
            needed = wintypes.DWORD()
            security.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))  # TokenUser
            if not ctypes.sizeof(ctypes.c_void_p) <= needed.value <= 65536:
                return None
            user = ctypes.create_string_buffer(needed.value)
            return user if security.GetTokenInformation(token, 1, user, len(user), ctypes.byref(needed)) else None
        finally:
            kernel.CloseHandle(token)

    peer = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not peer:
        return False
    try:
        local_user, remote_user = token_user(kernel.GetCurrentProcess()), token_user(peer)
        # TOKEN_USER begins with the SID pointer; both backing buffers stay alive through EqualSid.
        return (local_user is not None and remote_user is not None
                and bool(security.EqualSid(ctypes.c_void_p.from_buffer(local_user),
                                           ctypes.c_void_p.from_buffer(remote_user))))
    finally:
        kernel.CloseHandle(peer)
