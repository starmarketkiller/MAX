"""Heavy-work admission guard (PC-OPT-01/02 proposal, minimal form).

One heavy activity at a time on this host, and only when memory is measurably sufficient:
  commit charge < 92 %  and  available RAM >= 1500 MiB  (the PC-OPT observer thresholds, not changed here).
Unknown measurement -> no start (UNKNOWN never counts as green). A lock file records PID + process creation
time; a lock whose owner is gone is reported, never silently assumed to be a confirmed stop.
This is not an orchestrator and does not queue work: it admits, runs one command, releases.

The lock file is also the resource LEASE: while its owner is alive, server/orchestrator_v1/core/resource_lease.py makes
other components (gateway, Jarvis, Ollama worker) refuse to load a model. The child inherits NEXUS_HEAVY_LEASE_PID so it
(and only it) may still use the local model. --release-models unloads the models currently resident (explicit, opt-in).

Usage:  python tools/nexus_heavy_run.py [--wait SECONDS] [--check] [--release-models] -- <command> [args...]
Exit codes: 0 ok / child code, 75 busy or memory insufficient (retry later), 78 cannot measure.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MIN_AVAILABLE_MIB = 1500
MAX_COMMIT_PERCENT = 92.0
LOCK_PATH = Path(os.environ.get("NEXUS_HEAVY_LOCK", Path(tempfile.gettempdir()) / "nexus_heavy_run.lock"))


class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def measure() -> dict | None:
    """Fresh snapshot; None when it cannot be measured (non-Windows or API failure)."""
    if os.name != "nt":
        return None
    status = _MemStatus()
    status.dwLength = ctypes.sizeof(_MemStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    commit = 100.0 * (status.ullTotalPageFile - status.ullAvailPageFile) / max(status.ullTotalPageFile, 1)
    return {"available_mib": status.ullAvailPhys // (1024 * 1024), "commit_percent": round(commit, 1)}


def admission(snapshot: dict | None) -> tuple[bool, str]:
    if snapshot is None:
        return False, "UNKNOWN_MEASUREMENT"
    if snapshot["commit_percent"] >= MAX_COMMIT_PERCENT:
        return False, "COMMIT_%s_PERCENT_AT_OR_ABOVE_%s" % (snapshot["commit_percent"], MAX_COMMIT_PERCENT)
    if snapshot["available_mib"] < MIN_AVAILABLE_MIB:
        return False, "AVAILABLE_%s_MIB_BELOW_%s" % (snapshot["available_mib"], MIN_AVAILABLE_MIB)
    return True, "OK"


def _pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def acquire(owner: str) -> tuple[bool, str]:
    """Atomic create. An existing lock with a live owner blocks; a dead owner is reported and NOT taken over automatically."""
    try:
        fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            held = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False, "LOCK_UNREADABLE"
        if _pid_alive(int(held.get("pid", 0))):
            return False, "BUSY_OWNER_%s_PID_%s" % (held.get("owner"), held.get("pid"))
        return False, "STALE_LOCK_OWNER_GONE_PID_%s_REMOVE_MANUALLY_AFTER_CHECKING" % held.get("pid")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"pid": os.getpid(), "owner": owner, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}, handle)
    return True, "ACQUIRED"


def release_resident_models() -> list[dict]:
    """Opt-in controlled unload: models listed by Ollama /api/ps get keep_alive 0. Never starts or kills a process."""
    import urllib.request
    out = []
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as resp:
            names = [m.get("name") for m in json.loads(resp.read().decode("utf-8")).get("models", []) if m.get("name")]
    except Exception as exc:  # noqa: BLE001
        return [{"error": "PS_UNAVAILABLE_%s" % type(exc).__name__}]
    for name in names:
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/generate", method="POST",
                                         data=json.dumps({"model": name, "keep_alive": 0}).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
            out.append({"model": name, "released": True})
        except Exception as exc:  # noqa: BLE001
            out.append({"model": name, "released": False, "error": type(exc).__name__})
    return out


def release() -> None:
    try:
        held = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
        if int(held.get("pid", -1)) == os.getpid():
            LOCK_PATH.unlink()
    except (OSError, ValueError):
        pass


def main(argv: list[str]) -> int:
    wait = 0
    check = False
    release_models = False
    args = list(argv)
    while args and args[0] != "--":
        flag = args.pop(0)
        if flag == "--wait":
            wait = int(args.pop(0))
        elif flag == "--check":
            check = True
        elif flag == "--release-models":
            release_models = True
        else:
            print("usage: nexus_heavy_run.py [--wait S] [--check] -- command...", file=sys.stderr)
            return 2
    command = args[1:] if args and args[0] == "--" else []
    deadline = time.time() + wait
    while True:
        snapshot = measure()
        ok, why = admission(snapshot)
        if ok and check:
            print(json.dumps({"admitted": True, "snapshot": snapshot}))
            return 0
        if ok:
            got, lock_why = acquire(" ".join(command)[:80])
            if got:
                break
            why = lock_why
        if time.time() >= deadline:
            print(json.dumps({"admitted": False, "reason": why, "snapshot": snapshot}))
            return 78 if why == "UNKNOWN_MEASUREMENT" else 75
        time.sleep(10)
    try:
        if release_models:
            print(json.dumps({"released_models": release_resident_models()}))
        return subprocess.run(command, env={**os.environ, "NEXUS_HEAVY_LEASE_PID": str(os.getpid())}).returncode
    finally:
        release()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
