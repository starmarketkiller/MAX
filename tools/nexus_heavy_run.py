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
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MIN_AVAILABLE_MIB = 1500
MAX_COMMIT_PERCENT = 92.0
LOCK_PATH = Path(os.environ.get("NEXUS_HEAVY_LOCK", Path(tempfile.gettempdir()) / "nexus_heavy_run.lock"))
LEASE_TOKEN = None   # F07: token del lease di QUESTO processo (nel lock si scrive solo lo SHA-256); passato al figlio via env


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


def _pid_ctime(pid: int):
    """Istante di creazione del processo (identita' stabile insieme al PID: un PID riusato ha un'altra creazione).
    None se non leggibile. Windows: FILETIME 64 bit; Linux: starttime da /proc."""
    if pid <= 0:
        return None
    if os.name == "nt":
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k.GetProcessTimes.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = k.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        ok = k.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user))
        k.CloseHandle(handle)
        return ((created.dwHighDateTime << 32) | created.dwLowDateTime) if ok else None
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8") as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _owner_alive(held: dict):
    """(vivo, motivo). Il titolare e' vivo solo se il PID esiste E, quando registrata, la creazione coincide."""
    pid = int(held.get("pid", 0))
    if not _pid_alive(pid):
        return False, None
    recorded = held.get("pid_ctime")
    if _is_int(recorded):
        actual = _pid_ctime(pid)
        if actual is not None and actual != recorded:
            return False, "PID_REUSED_CREATION_TIME_MISMATCH"
    return True, None


def _held_status(held: dict) -> str:
    alive, reason = _owner_alive(held)
    if alive:
        return "BUSY_OWNER_%s_PID_%s" % (held.get("owner"), held.get("pid"))
    return "STALE_LOCK_OWNER_GONE_PID_%s%s_REMOVE_MANUALLY_AFTER_CHECKING" % (held.get("pid"), "_" + reason if reason else "")


def _busy_reason():
    """None se nessun lock; altrimenti il motivo per cui il lease non e' libero (vivo, orfano o illeggibile)."""
    if not LOCK_PATH.exists():
        return None
    try:
        held = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
        return _held_status(held)
    except (OSError, ValueError, TypeError, AttributeError):
        return "LOCK_UNREADABLE"


def acquire(owner: str) -> tuple[bool, str]:
    """Creazione ATOMICA con contenuto completo: il lock e' scritto in un file temporaneo e pubblicato con un hard link
    (fallisce se esiste gia'), quindi nessun lettore vede mai un lock vuoto o parziale, e una morte a meta' acquisizione non
    lascia un lock illeggibile. Un lock con titolare vivo blocca; un titolare morto e' riportato e NON rilevato in automatico."""
    global LEASE_TOKEN
    token = secrets.token_hex(16)
    body = {"version": 2, "pid": os.getpid(), "pid_ctime": _pid_ctime(os.getpid()), "owner": owner,
            "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "started_epoch": int(time.time()),
            "token_sha256": hashlib.sha256(token.encode("utf-8")).hexdigest()}
    tmp = LOCK_PATH.with_name("%s.%d.%s.tmp" % (LOCK_PATH.name, os.getpid(), secrets.token_hex(4)))
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(body, handle)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(tmp, LOCK_PATH)
        except FileExistsError:
            try:
                held = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
                return False, _held_status(held)
            except (OSError, ValueError, TypeError, AttributeError):
                return False, "LOCK_UNREADABLE"
        except OSError as exc:      # filesystem senza hard link: fail-closed, non si degrada a una creazione non atomica
            return False, "LOCK_ATOMIC_CREATE_UNAVAILABLE_%s" % type(exc).__name__
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    LEASE_TOKEN = token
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
        if int(held.get("pid", -1)) != os.getpid():
            return
        recorded = held.get("pid_ctime")
        if _is_int(recorded) and _pid_ctime(os.getpid()) not in (None, recorded):
            return                                   # stesso PID ma un altro processo: non e' il nostro lock
        digest = held.get("token_sha256")
        if digest is not None and not (LEASE_TOKEN and hashlib.sha256(LEASE_TOKEN.encode("utf-8")).hexdigest() == digest):
            return                                   # lock di un altro titolare (token diverso)
        for _ in range(40):                          # Windows: un lettore concorrente puo' tenere il file aperto per un attimo
            try:
                LOCK_PATH.unlink()
                break
            except FileNotFoundError:
                break
            except PermissionError:
                time.sleep(0.05)
    except (OSError, ValueError, TypeError, AttributeError):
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
    if not command and not check:
        print("usage: nexus_heavy_run.py [--wait S] [--check] -- command...", file=sys.stderr)
        return 2
    deadline = time.time() + wait
    while True:
        snapshot = measure()
        ok, why = admission(snapshot)
        if ok and check:
            busy = _busy_reason()          # F07: "admitted" solo se il lease e' davvero libero
            if busy is None:
                print(json.dumps({"admitted": True, "snapshot": snapshot}))
                return 0
            why = busy
        elif ok:
            got, lock_why = acquire(" ".join(command)[:80])
            if got:
                # F07: la memoria puo' essere cambiata tra la misura e l'acquisizione: rimisurare con il lease in mano.
                snapshot = measure()
                ok2, why2 = admission(snapshot)
                if ok2:
                    break
                release()
                why = "RECHECK_AFTER_ACQUIRE_" + why2
            else:
                why = lock_why
        if time.time() >= deadline:
            print(json.dumps({"admitted": False, "reason": why, "snapshot": snapshot}))
            return 78 if "UNKNOWN_MEASUREMENT" in why else 75
        time.sleep(10)
    try:
        if release_models:
            print(json.dumps({"released_models": release_resident_models()}))
        return subprocess.run(command, env={**os.environ, "NEXUS_HEAVY_LEASE_PID": str(os.getpid()),
                                            "NEXUS_HEAVY_LEASE_TOKEN": LEASE_TOKEN or ""}).returncode
    finally:
        release()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
