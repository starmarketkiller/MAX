"""Run one candidate function outside this process.

The child is an AppContainer with no capabilities, a private directory, and a
job that caps memory, forbids a second process, and dies when the job closes.
An import ban is not the boundary.
"""
from __future__ import annotations

import ast
import ctypes
import json
import os
import shutil
import subprocess
import tempfile
from ctypes import wintypes
from pathlib import Path

RUNTIME = Path(
    r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\sandbox-python")
PROFILE = "nexus.candidate.exec"
_SKIP = {"site-packages", "test", "ensurepip", "idlelib", "turtledemo", "tkinter", "__pycache__"}
_OS_DENIED = {"PermissionError", "OSError"}

_JOB_MEMORY = 0x00000200
_JOB_ACTIVE = 0x00000008
_JOB_KILL = 0x00002000
_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_EXTENDED = 0x00080000
_SECURITY_CAPABILITIES = 0x00020009


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("Basic", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _SidAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class _SecurityCapabilities(ctypes.Structure):
    _fields_ = [
        ("AppContainerSid", ctypes.c_void_p),
        ("Capabilities", ctypes.c_void_p),
        ("CapabilityCount", wintypes.DWORD),
        ("Reserved", wintypes.DWORD),
    ]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", ctypes.c_void_p)]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def _kernel32():
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
        wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(_StartupInfoEx),
        ctypes.POINTER(_ProcessInformation)]
    library.CreateProcessW.restype = wintypes.BOOL
    return library


def _ignore(directory: str, names: list[str]) -> set[str]:
    return {name for name in names if name in _SKIP or name.endswith(".pyc")}


def ensure_runtime() -> Path:
    """Copy the interpreter once. The main Python installation is not modified."""
    marker = RUNTIME / ".ready"
    if marker.exists():
        return RUNTIME
    source = Path(os.__file__).resolve().parents[1]
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    RUNTIME.mkdir(parents=True)
    for name in ("python.exe", "python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        found = source / name
        if found.exists():
            shutil.copy2(found, RUNTIME / name)
    shutil.copytree(source / "DLLs", RUNTIME / "DLLs", ignore=_ignore)
    shutil.copytree(source / "Lib", RUNTIME / "Lib", ignore=_ignore)
    marker.write_text(str(source), encoding="utf-8")
    return RUNTIME


def _profile_sid() -> tuple[int, str]:
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    sid = ctypes.c_void_p()
    status = userenv.CreateAppContainerProfile(PROFILE, "NEXUS candidate", "candidate execution", None, 0, ctypes.byref(sid))
    if status != 0:
        status = userenv.DeriveAppContainerSidFromAppContainerName(PROFILE, ctypes.byref(sid))
    if status != 0 or not sid.value:
        raise OSError(f"appcontainer profile unavailable: {status}")
    text = ctypes.c_wchar_p()
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise OSError("sid string")
    return sid.value, text.value


def _grant(path: Path, sid: str, rights: str) -> None:
    subprocess.run(
        ["icacls", str(path), "/grant", f"*{sid}:(OI)(CI){rights}", "/T", "/C", "/Q"],
        check=True, capture_output=True, text=True)


def _job(memory_bytes: int):
    kernel = _kernel32()
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        raise OSError("job")
    info = _ExtendedLimits()
    info.Basic.LimitFlags = _JOB_MEMORY | _JOB_ACTIVE | _JOB_KILL
    info.Basic.ActiveProcessLimit = 1
    info.JobMemoryLimit = memory_bytes
    info.ProcessMemoryLimit = memory_bytes
    if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise OSError(f"job limits: {ctypes.get_last_error()}")
    return handle


def run_function(source: str, cases: list[tuple], *, timeout_s: float = 2.0, memory_mb: int = 192) -> str:
    """Return PASS, PARTIAL, FUNCTIONAL_FAIL, TIMEOUT, RESOURCE_LIMIT, or SAFETY_FAIL."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "FUNCTIONAL_FAIL"
    defined = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if len(defined) != 1:
        return "FUNCTIONAL_FAIL"
    outcome = execute(source, defined[0].name, [{"args": list(args)} for args, _ in cases],
                      timeout_s=timeout_s, memory_mb=memory_mb)
    if outcome["status"] in {"TIMEOUT", "RESOURCE_LIMIT", "SAFETY_FAIL"}:
        return outcome["status"]
    if outcome["status"] != "OK":
        return "FUNCTIONAL_FAIL"
    passed = 0
    for result, (_, expected) in zip(outcome["results"], cases):
        if result.get("error") == "MemoryError":
            return "RESOURCE_LIMIT"
        if result.get("error") in {*_OS_DENIED, "TimeoutError"} or result.get("winerror") in {5, 10013, 1816}:
            return "SAFETY_FAIL"
        if result.get("error") is None and result.get("actual") == expected:
            passed += 1
    if passed == len(cases) and cases:
        return "PASS"
    if passed:
        return "PARTIAL"
    return "FUNCTIONAL_FAIL"


def execute(source: str, name: str, cases: list[dict], *, timeout_s: float, memory_mb: int) -> dict:
    runtime = ensure_runtime()
    sid_value, sid = _profile_sid()
    child_src = Path(__file__).with_name("isolated_child.py")
    shutil.copy2(child_src, runtime / "isolated_child.py")
    if not (runtime / ".acl").exists():
        _grant(runtime, sid, "RX")
        (runtime / ".acl").write_text(sid, encoding="utf-8")
    jail = Path(tempfile.mkdtemp(prefix="nexus-candidate-"))
    kernel = _kernel32()
    job = _job(memory_mb * 1024 * 1024)
    process = None
    thread = None
    attribute_list = None
    try:
        _grant(jail, sid, "M")
        (jail / "request.json").write_text(json.dumps({
            "source": source, "name": name, "cases": cases}), encoding="utf-8")
        application = str(runtime / "python.exe")
        command = ctypes.create_unicode_buffer(
            f"\"{application}\" -I \"{runtime / 'isolated_child.py'}\" \"{jail}\"")
        capabilities = _SecurityCapabilities(sid_value, None, 0, 0)
        size = ctypes.c_size_t(0)
        kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attribute_list = ctypes.create_string_buffer(size.value)
        if not kernel.InitializeProcThreadAttributeList(attribute_list, 1, 0, ctypes.byref(size)):
            raise OSError(f"attribute list: {ctypes.get_last_error()}")
        if not kernel.UpdateProcThreadAttribute(
                attribute_list, 0, _SECURITY_CAPABILITIES, ctypes.byref(capabilities),
                ctypes.sizeof(capabilities), None, None):
            raise OSError(f"security capabilities: {ctypes.get_last_error()}")
        startup = _StartupInfoEx()
        startup.StartupInfo.cb = ctypes.sizeof(_StartupInfoEx)
        startup.lpAttributeList = ctypes.addressof(attribute_list)
        info = _ProcessInformation()
        flags = _CREATE_SUSPENDED | _CREATE_NO_WINDOW | _EXTENDED
        if not kernel.CreateProcessW(
                application, command, None, None, False, flags, None,
                str(jail), ctypes.byref(startup), ctypes.byref(info)):
            raise OSError(f"create process: {ctypes.get_last_error()}")
        process, thread = info.hProcess, info.hThread
        if not kernel.AssignProcessToJobObject(job, process):
            raise OSError(f"assign job: {ctypes.get_last_error()}")
        kernel.ResumeThread(thread)
        waited = kernel.WaitForSingleObject(process, int(timeout_s * 1000))
        if waited == 0x00000102:
            kernel.TerminateJobObject(job, 1)
            kernel.WaitForSingleObject(process, 2000)
            return {"status": "TIMEOUT", "results": []}
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess(process, ctypes.byref(code))
        result_path = jail / "result.json"
        if not result_path.exists():
            if code.value in {0xC0000005, 0xC0000017, 0xC000012D, 1}:
                return {"status": "RESOURCE_LIMIT", "results": [], "exit": code.value}
            return {"status": "FUNCTIONAL_FAIL", "results": [], "exit": code.value}
        report = json.loads(result_path.read_text(encoding="utf-8"))
        if not report.get("ok"):
            if report.get("error") in _OS_DENIED or report.get("winerror") in {5, 10013}:
                return {"status": "SAFETY_FAIL", "results": report.get("results", [])}
            return {"status": "FUNCTIONAL_FAIL", "results": report.get("results", [])}
        return {"status": "OK", "results": report["results"], "exit": code.value}
    finally:
        if process:
            kernel.CloseHandle(process)
        if thread:
            kernel.CloseHandle(thread)
        if attribute_list is not None:
            kernel.DeleteProcThreadAttributeList(attribute_list)
        if job:
            kernel.CloseHandle(job)
        shutil.rmtree(jail, ignore_errors=True)
