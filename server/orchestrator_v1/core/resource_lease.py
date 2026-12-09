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
import json
import os
import tempfile
import time
from pathlib import Path

HOLDER_ENV = "NEXUS_HEAVY_LEASE_PID"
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


def lease_state(path: Path | None = None, now: float | None = None) -> dict:
    p = Path(path) if path else lease_path()
    if not p.exists():
        return {"state": "FREE"}
    try:
        held = json.loads(p.read_text(encoding="utf-8"))
        pid = int(held.get("pid", 0))
    except (OSError, ValueError, TypeError):
        return {"state": "UNREADABLE"}
    age = (now if now is not None else time.time()) - p.stat().st_mtime
    info = {"pid": pid, "owner": held.get("owner"), "started": held.get("started"), "age_seconds": int(age)}
    if _pid_alive(pid) and age <= MAX_LEASE_AGE_SECONDS:
        return {"state": "ACTIVE", **info}
    return {"state": "STALE", **info}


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
        return True, "LEASE_HOLDER"
    return False, "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_%s" % state["pid"]
