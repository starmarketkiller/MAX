"""Windows ACL for the candidate bridge secret.

The file is created with an explicit DACL for the current user. A secret is
never written under the parent's inherited permissions and then tightened.
This does not stop another process running as the same user, and it does not
stop an administrator who takes ownership. Localhost is not authentication.
"""
from __future__ import annotations

import ctypes
import os
import secrets
from ctypes import wintypes
from pathlib import Path

_KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
_ADVAPI = ctypes.WinDLL("advapi32", use_last_error=True)
_KERNEL.GetCurrentProcess.restype = wintypes.HANDLE
_KERNEL.CloseHandle.argtypes = [wintypes.HANDLE]
_KERNEL.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
_KERNEL.GetFileAttributesW.restype = wintypes.DWORD
_KERNEL.CreateFileW.restype = wintypes.HANDLE
_KERNEL.WriteFile.restype = wintypes.BOOL
_ADVAPI.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
_ADVAPI.OpenProcessToken.restype = wintypes.BOOL
_ADVAPI.GetTokenInformation.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_ADVAPI.GetTokenInformation.restype = wintypes.BOOL
_ADVAPI.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
_ADVAPI.ConvertSidToStringSidW.restype = wintypes.BOOL
_ADVAPI.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_ADVAPI.ConvertStringSidToSidW.restype = wintypes.BOOL
_ADVAPI.GetLengthSid.argtypes = [ctypes.c_void_p]
_ADVAPI.GetLengthSid.restype = wintypes.DWORD
_ADVAPI.InitializeAcl.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
_ADVAPI.InitializeAcl.restype = wintypes.BOOL
_ADVAPI.AddAccessAllowedAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
_ADVAPI.AddAccessAllowedAce.restype = wintypes.BOOL
_ADVAPI.InitializeSecurityDescriptor.argtypes = [ctypes.c_void_p, wintypes.DWORD]
_ADVAPI.InitializeSecurityDescriptor.restype = wintypes.BOOL
_ADVAPI.SetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p, wintypes.BOOL]
_ADVAPI.SetSecurityDescriptorDacl.restype = wintypes.BOOL
_ADVAPI.SetSecurityDescriptorControl.argtypes = [ctypes.c_void_p, wintypes.WORD, wintypes.WORD]
_ADVAPI.SetSecurityDescriptorControl.restype = wintypes.BOOL
_ADVAPI.GetNamedSecurityInfoW.argtypes = [
    wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_ADVAPI.GetNamedSecurityInfoW.restype = wintypes.DWORD
_ADVAPI.GetSecurityDescriptorControl.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
_ADVAPI.GetSecurityDescriptorControl.restype = wintypes.BOOL
_ADVAPI.GetSecurityDescriptorDacl.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(wintypes.BOOL)]
_ADVAPI.GetSecurityDescriptorDacl.restype = wintypes.BOOL
_ADVAPI.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
_ADVAPI.GetAce.restype = wintypes.BOOL
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_ACL_REVISION = 2
_SD_REVISION = 1
_SE_DACL_PROTECTED = 0x1000
_FILE_ALL_ACCESS = 0x001F01FF
_CREATE_NEW = 1
_FILE_ATTRIBUTE_NORMAL = 0x80
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class _SecurityAttributes(ctypes.Structure):
    _fields_ = (
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    )


_KERNEL.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_SecurityAttributes),
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_KERNEL.WriteFile.argtypes = [
    wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]


class _AclSize(ctypes.Structure):
    _fields_ = (
        ("AclRevision", ctypes.c_byte),
        ("Sbz1", ctypes.c_byte),
        ("AclSize", wintypes.WORD),
        ("AceCount", wintypes.WORD),
        ("Sbz2", wintypes.WORD),
    )


class _AceHeader(ctypes.Structure):
    _fields_ = (
        ("AceType", ctypes.c_byte),
        ("AceFlags", ctypes.c_byte),
        ("AceSize", wintypes.WORD),
    )


def _check(ok, code: str):
    if not ok:
        raise PermissionError(code)
    return ok


def current_user_sid() -> str:
    token = wintypes.HANDLE()
    _check(_ADVAPI.OpenProcessToken(_KERNEL.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)),
           "ACL_UNVERIFIED")
    try:
        needed = wintypes.DWORD(0)
        _ADVAPI.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
        buffer = ctypes.create_string_buffer(needed.value)
        _check(_ADVAPI.GetTokenInformation(
            token, _TOKEN_USER, buffer, needed, ctypes.byref(needed)), "ACL_UNVERIFIED")
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        text = ctypes.c_wchar_p()
        _check(_ADVAPI.ConvertSidToStringSidW(sid, ctypes.byref(text)), "ACL_UNVERIFIED")
        try:
            return text.value
        finally:
            ctypes.windll.kernel32.LocalFree(text)
    finally:
        _KERNEL.CloseHandle(token)


def _copy_sid(sid_text: str):
    sid = ctypes.c_void_p()
    _check(_ADVAPI.ConvertStringSidToSidW(sid_text, ctypes.byref(sid)), "ACL_UNVERIFIED")
    return sid


def _descriptor(sid):
    length = _ADVAPI.GetLengthSid(sid)
    acl_size = ctypes.sizeof(_AclSize) + ctypes.sizeof(_AceHeader) + 4 + length
    acl = ctypes.create_string_buffer(acl_size)
    _check(_ADVAPI.InitializeAcl(acl, acl_size, _ACL_REVISION), "ACL_UNVERIFIED")
    _check(_ADVAPI.AddAccessAllowedAce(acl, _ACL_REVISION, _FILE_ALL_ACCESS, sid), "ACL_UNVERIFIED")
    descriptor = ctypes.create_string_buffer(48)
    _check(_ADVAPI.InitializeSecurityDescriptor(descriptor, _SD_REVISION), "ACL_UNVERIFIED")
    _check(_ADVAPI.SetSecurityDescriptorDacl(descriptor, True, acl, False), "ACL_UNVERIFIED")
    _check(_ADVAPI.SetSecurityDescriptorControl(
        descriptor, _SE_DACL_PROTECTED, _SE_DACL_PROTECTED), "ACL_UNVERIFIED")
    return descriptor, acl


def _reparse(path: Path) -> bool:
    attributes = _KERNEL.GetFileAttributesW(str(path))
    if attributes == _INVALID_FILE_ATTRIBUTES:
        return False
    return bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT)


def _reject_reparse(root: Path, target: Path) -> None:
    if _reparse(root) or root.is_symlink():
        raise PermissionError("PATH_DENIED")
    current = root
    for part in target.resolve().relative_to(root.resolve()).parts:
        current = current / part
        if current.exists() and (_reparse(current) or current.is_symlink()):
            raise PermissionError("PATH_DENIED")


def _aces(path: Path) -> list[str]:
    security = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    present = wintypes.BOOL()
    defaulted = wintypes.BOOL()
    status = _ADVAPI.GetNamedSecurityInfoW(
        str(path), 1, 0x4, None, None, ctypes.byref(dacl), None, ctypes.byref(security))
    if status != 0:
        raise PermissionError("ACL_UNVERIFIED")
    try:
        descriptor = ctypes.cast(security, ctypes.c_void_p)
        control = wintypes.WORD()
        revision = wintypes.DWORD()
        _check(_ADVAPI.GetSecurityDescriptorControl(
            descriptor, ctypes.byref(control), ctypes.byref(revision)), "ACL_UNVERIFIED")
        if not control.value & _SE_DACL_PROTECTED:
            raise PermissionError("ACL_UNVERIFIED")
        _check(_ADVAPI.GetSecurityDescriptorDacl(
            descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)),
            "ACL_UNVERIFIED")
        if not present.value or not dacl.value:
            raise PermissionError("ACL_UNVERIFIED")
        header = ctypes.cast(dacl, ctypes.POINTER(_AclSize)).contents
        found = []
        for index in range(header.AceCount):
            ace = ctypes.c_void_p()
            _check(_ADVAPI.GetAce(dacl, index, ctypes.byref(ace)), "ACL_UNVERIFIED")
            info = ctypes.cast(ace, ctypes.POINTER(_AceHeader)).contents
            if info.AceType != 0:
                raise PermissionError("ACL_UNVERIFIED")
            sid = ctypes.c_void_p(ace.value + ctypes.sizeof(_AceHeader) + 4)
            text = ctypes.c_wchar_p()
            _check(_ADVAPI.ConvertSidToStringSidW(sid, ctypes.byref(text)), "ACL_UNVERIFIED")
            try:
                found.append(text.value)
            finally:
                ctypes.windll.kernel32.LocalFree(text)
        return found
    finally:
        ctypes.windll.kernel32.LocalFree(security)


def assert_owner_only(path: Path) -> str:
    """Return the current user SID when the DACL contains that SID alone."""
    owner = current_user_sid()
    aces = _aces(path)
    if aces != [owner]:
        raise PermissionError("ACL_UNVERIFIED")
    return owner


def _create(path: Path, material: str) -> None:
    sid = _copy_sid(current_user_sid())
    try:
        descriptor, acl = _descriptor(sid)
        attributes = _SecurityAttributes()
        attributes.nLength = ctypes.sizeof(attributes)
        attributes.lpSecurityDescriptor = ctypes.addressof(descriptor)
        attributes.bInheritHandle = False
        handle = _KERNEL.CreateFileW(
            str(path), _GENERIC_READ | _GENERIC_WRITE, 0, ctypes.byref(attributes),
            _CREATE_NEW, _FILE_ATTRIBUTE_NORMAL | _FILE_FLAG_OPEN_REPARSE_POINT, None)
        if handle == _INVALID_HANDLE:
            raise PermissionError("ACL_UNVERIFIED")
        try:
            raw = ctypes.create_string_buffer(material.encode("utf-8"))
            written = wintypes.DWORD(0)
            _check(_KERNEL.WriteFile(handle, raw, len(raw) - 1, ctypes.byref(written), None)
                   and written.value == len(raw) - 1, "ACL_UNVERIFIED")
        finally:
            _KERNEL.CloseHandle(handle)
        assert_owner_only(path)
    except PermissionError:
        if path.exists() and not path.is_symlink():
            path.unlink()
        raise
    finally:
        ctypes.windll.kernel32.LocalFree(sid)


def ensure_trial_dir(path: Path) -> Path:
    """Create only the named trial directory. Refuse a reparse point."""
    path = Path(path)
    if path.exists() and (path.is_symlink() or _reparse(path)):
        raise PermissionError("PATH_DENIED")
    path.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or _reparse(path) or not path.is_dir():
        raise PermissionError("PATH_DENIED")
    return path


def load_or_create(root: Path) -> str:
    """Read a protected secret, or create one. Never replace an existing file."""
    root = Path(root)
    path = root / "bridge.secret"
    if _reparse(root) or root.is_symlink() or not root.is_dir():
        raise PermissionError("PATH_DENIED")
    if path.exists() or path.is_symlink():
        _reject_reparse(root, path)
        if path.is_symlink() or _reparse(path):
            raise PermissionError("PATH_DENIED")
        assert_owner_only(path)
        material = path.read_text(encoding="utf-8").strip()
        if len(material) < 32:
            raise PermissionError("SECRET_CORRUPT")
        return material
    material = secrets.token_hex(32)
    _create(path, material)
    return material


def rotate(root: Path) -> str:
    """Replace a protected secret. The previous file value is no longer valid."""
    root = Path(root)
    current = root / "bridge.secret"
    pending = root / "bridge.secret.pending"
    if current.is_symlink() or _reparse(current) or pending.exists() or pending.is_symlink():
        raise PermissionError("PATH_DENIED")
    assert_owner_only(current)
    previous = current.read_text(encoding="utf-8").strip()
    if len(previous) < 32:
        raise PermissionError("SECRET_CORRUPT")
    material = secrets.token_hex(32)
    replaced = False
    try:
        _create(pending, material)
        os.replace(pending, current)
        replaced = True
        assert_owner_only(current)
    except PermissionError:
        if not replaced and pending.exists() and not pending.is_symlink():
            pending.unlink()
        if replaced and current.exists() and not current.is_symlink():
            current.unlink()
        raise
    stored = current.read_text(encoding="utf-8").strip()
    if stored != material:
        raise PermissionError("ROTATION_FAILED")
    return material
