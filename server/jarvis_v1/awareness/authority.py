"""Decide whether a registry file is an authority this process cannot forge.

A directory of its own is not that authority. The current token, the file
owner, and every SID on the token — including groups held only for deny —
are compared with the allow ACEs. A process that can write, delete, or
change the DACL, or that shares an account which can, does not get to
treat the file as an attestation.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

_ALTER = 0x0002 | 0x0004 | 0x0100 | 0x00010000 | 0x00040000 | 0x00080000
_OWNER = 0x1
_DACL = 0x4
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_TOKEN_GROUPS = 2
_ACCESS_ALLOWED = 0
_INVALID = ctypes.c_void_p(-1).value


def external_verifier_available() -> bool:
    """No signing key is held outside the token that reads reports."""
    return False


def registry_control(path: Path) -> str:
    if not path.is_file():
        return "REGISTRY_ABSENT"
    shared = _shared_privilege(path)
    if shared is None:
        return "AUTHORITY_UNVERIFIED"
    if shared:
        return "AUTHORITY_NOT_SEPARATED"
    if not external_verifier_available():
        return "ATTESTATION_KEY_ABSENT"
    return "SEPARATED"


def _shared_privilege(path: Path) -> bool | None:
    if os.name != "nt":
        try:
            return os.access(path, os.W_OK) or path.stat().st_uid == os.getuid()
        except OSError:
            return None
    try:
        if _can_open(path, _ALTER):
            return True
        user, groups = _token_sids()
        owner, allow = _acl(path)
        if owner is None:
            return None
        if _equal(owner, user):
            return True
        parent_owner, parent_allow = _acl(path.parent)
        if parent_owner is not None and _equal(parent_owner, user):
            return True
        ours = [user, *groups]
        for sid in allow + parent_allow:
            if any(_equal(sid, item) for item in ours):
                return True
        return False
    except OSError:
        return None


def _can_open(path: Path, access: int) -> bool:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(path), access, 0, None, 3, 0x80, None)
    if not handle or handle == _INVALID:
        return False
    kernel.CloseHandle(handle)
    return True


class _SidAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


def _token_sids() -> tuple[ctypes.c_void_p, list]:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise OSError("TOKEN_UNREADABLE")
    try:
        user = _info(advapi, token, _TOKEN_USER)
        groups = _info(advapi, token, _TOKEN_GROUPS)
    finally:
        kernel.CloseHandle(token)
    user_sid = ctypes.c_void_p(_SidAttributes.from_buffer(user).Sid)
    count = ctypes.cast(groups, ctypes.POINTER(wintypes.DWORD)).contents.value
    align = ctypes.alignment(_SidAttributes)
    start = (ctypes.sizeof(wintypes.DWORD) + align - 1) & ~(align - 1)
    step = ctypes.sizeof(_SidAttributes)
    found = [ctypes.c_void_p(_SidAttributes.from_buffer(groups, start + index * step).Sid) for index in range(count)]
    _token_sids.keep = (user, groups)
    return user_sid, found


def _info(advapi, token, kind: int):
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    needed = wintypes.DWORD()
    advapi.GetTokenInformation(token, kind, None, 0, ctypes.byref(needed))
    buffer = ctypes.create_string_buffer(needed.value)
    if not advapi.GetTokenInformation(token, kind, buffer, needed, ctypes.byref(needed)):
        raise OSError("TOKEN_UNREADABLE")
    return buffer


def _acl(path: Path) -> tuple[ctypes.c_void_p | None, list]:
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    status = advapi.GetNamedSecurityInfoW(
        str(path), 1, _OWNER | _DACL, ctypes.byref(owner), None,
        ctypes.byref(dacl), None, ctypes.byref(descriptor),
    )
    if status != 0:
        return None, []
    _acl.keep = getattr(_acl, "keep", [])
    _acl.keep.append(descriptor)
    allow = []
    if dacl.value:
        header = ctypes.string_at(dacl.value, 8)
        count = int.from_bytes(header[4:6], "little")
        advapi.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        for index in range(count):
            ace = ctypes.c_void_p()
            if not advapi.GetAce(dacl, index, ctypes.byref(ace)):
                continue
            raw = ctypes.string_at(ace.value, 8)
            if raw[0] != _ACCESS_ALLOWED:
                continue
            mask = int.from_bytes(raw[4:8], "little")
            if mask & _ALTER:
                allow.append(ctypes.c_void_p(ace.value + 8))
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    return owner, allow


def _equal(left, right) -> bool:
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    advapi.EqualSid.restype = wintypes.BOOL
    return bool(advapi.EqualSid(left, right))
