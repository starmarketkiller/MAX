"""Lettura del lease di risorse pesanti (MASTER-UNIFICATION-01, PC-OPT-01/02).

Il lease e' il file di lock scritto da tools/nexus_heavy_run.py (pid, owner, started): nessun nuovo
registro. Questo modulo lo LEGGE soltanto, per impedire a un altro componente (gateway, Jarvis, Ollama
worker) di caricare un modello mentre una missione pesante e' in corso.

Regole (dal piano PC-OPT-01):
  * lease con proprietario vivo  -> ACTIVE: i consumatori NON caricano modelli, salvo il titolare
    e i suoi discendenti (variabile NEXUS_HEAVY_LEASE_PID uguale al pid del lock);
  * lease con proprietario assente -> STALE: non blocca, ma e' riportato; NON equivale a STOP_CONFIRMED;
  * lease illeggibile -> UNREADABLE: fail-closed per il caricamento di modelli (non si assume libero);
  * nessun file -> FREE.
Non sostituisce i gate specifici dei modelli (resource_plan: floor + dimensione modello).
"""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import tempfile
import time
from pathlib import Path

HOLDER_ENV = "NEXUS_HEAVY_LEASE_PID"
TOKEN_ENV = "NEXUS_HEAVY_LEASE_TOKEN"   # F07: il titolare presenta anche il token (nel lock c'e' solo il suo SHA-256)
MAX_LEASE_AGE_SECONDS = 12 * 3600   # un pid riusato non blocca per sempre; oltre e' STALE


def lease_path() -> Path:
    return Path(os.environ.get("NEXUS_HEAVY_LOCK", Path(tempfile.gettempdir()) / "nexus_heavy_run.lock"))


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259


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


def lease_state(path: Path | None = None, now: float | None = None) -> dict:
    p = Path(path) if path else lease_path()
    if not p.exists():
        return {"state": "FREE"}
    try:
        held = json.loads(p.read_text(encoding="utf-8"))
        pid = int(held.get("pid", 0))
        t = now if now is not None else time.time()
        # F07: la scadenza parte dall'istante di avvio REGISTRATO nel lock, non dall'mtime (alterabile da chiunque tocchi il file).
        # Per i lock legacy senza started_epoch si ricade sull'mtime.
        started = held.get("started_epoch")
        age = t - started if _is_int(started) else t - p.stat().st_mtime
    except (OSError, ValueError, TypeError, AttributeError):
        return {"state": "UNREADABLE"}
    info = {"pid": pid, "owner": held.get("owner"), "started": held.get("started"), "age_seconds": int(age),
            "token_sha256": held.get("token_sha256")}
    alive, reason = _owner_alive(held)
    if alive and age <= MAX_LEASE_AGE_SECONDS:
        return {"state": "ACTIVE", **info}
    return {"state": "STALE", **info, **({"reason": reason} if reason else {})}


def model_load_allowed(path: Path | None = None) -> tuple[bool, str]:
    """(allowed, reason). Il titolare del lease (o un suo discendente via env) puo' sempre caricare."""
    if os.environ.get("NEXUS_RESOURCE_LEASE_DISABLED", "") == "1":
        # ROLLBACK esplicito dell'operatore: disattiva il coordinamento (nessun blocco). Non e' il default.
        return True, "LEASE_DISABLED_BY_OPERATOR"
    state = lease_state(path)
    if state["state"] == "FREE":
        return True, "LEASE_FREE"
    if state["state"] == "STALE":
        return True, "LEASE_STALE_OWNER_GONE_NOT_A_CONFIRMED_STOP"
    if state["state"] == "UNREADABLE":
        return False, "LEASE_UNREADABLE_FAIL_CLOSED"
    if os.environ.get(HOLDER_ENV, "") == str(state["pid"]):
        expected = state.get("token_sha256")
        if not expected:
            return True, "LEASE_HOLDER"           # lock legacy senza token: solo PID (compatibilita')
        presented = os.environ.get(TOKEN_ENV, "")
        if presented and hmac.compare_digest(hashlib.sha256(presented.encode("utf-8")).hexdigest(), str(expected)):
            return True, "LEASE_HOLDER"
    return False, "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_%s" % state["pid"]
