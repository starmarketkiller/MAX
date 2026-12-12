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

Decisione C (ricomposizione, Owner V1.62), fail-closed:
  * NESSUNA autenticazione col solo PID: il titolare e' chi presenta il TOKEN del lock (nel lock c'e' solo il suo SHA-256). Un lock storico
    (senza token) non da' titolarita' a nessuno, nemmeno al processo il cui PID coincide con la variabile d'ambiente: con proprietario
    ALIVE o UNKNOWN nega a tutti; un PID uguale in un ambiente costruito a mano non basta;
  * un record malformato (non-oggetto, pid assente/non intero/non positivo) e' UNREADABLE: mai equiparato a un proprietario morto;
  * ALIVE e UNKNOWN non vengono MAI rimossi automaticamente; solo un proprietario confermato DEAD puo' essere rimosso, e solo da chi
    tiene il coordinatore canonico (`migrate_legacy`), con verifica del contenuto nella stessa sezione protetta;
  * `legacy_inventory` e' in sola lettura e dice che cosa fare di un lock storico.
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


def _owner_liveness(held: dict):
    """(ALIVE|DEAD|UNKNOWN, motivo). Riusa identity_lock.owner_state (import tardivo: identity_lock importa questo modulo). UNKNOWN non e' MAI morto (F-RL-27)."""
    from . import identity_lock as _il
    return _il.owner_state(held)


def lease_state(path: Path | None = None, now: float | None = None) -> dict:
    p = Path(path) if path else lease_path()
    if not p.exists():
        return {"state": "FREE"}
    try:
        held = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(held, dict) or not _is_int(held.get("pid")) or held["pid"] <= 0:
            return {"state": "UNREADABLE"}                  # decisione C: record malformato = fail-closed, non «proprietario morto»
        pid = held["pid"]
        t = now if now is not None else time.time()
        # F07: la scadenza parte dall'istante di avvio REGISTRATO nel lock, non dall'mtime (alterabile da chiunque tocchi il file).
        # Per i lock legacy senza started_epoch si ricade sull'mtime.
        started = held.get("started_epoch")
        age = t - started if _is_int(started) else t - p.stat().st_mtime
    except (OSError, ValueError, TypeError, AttributeError):
        return {"state": "UNREADABLE"}
    info = {"pid": pid, "owner": held.get("owner"), "started": held.get("started"), "age_seconds": int(age),
            "token_sha256": held.get("token_sha256"), "legacy": not held.get("token_sha256"), "identity_recorded": _is_int(held.get("pid_ctime"))}
    liveness, reason = _owner_liveness(held)
    if liveness == "DEAD":                       # F-RL-27: STALE solo con la morte CONFERMATA (processo assente o PID riusato)
        return {"state": "STALE", **info, **({"reason": reason} if reason else {})}
    if liveness != "ALIVE":                      # vitalita' ignota: mai equiparata all'uscita del titolare
        return {"state": "UNVERIFIABLE", **info, "reason": reason or "OWNER_LIVENESS_UNKNOWN"}
    if age > MAX_LEASE_AGE_SECONDS:
        if not _is_int(held.get("pid_ctime")):   # vivo ma vecchio e senza identita' registrata: potrebbe essere un PID riusato
            return {"state": "UNVERIFIABLE", **info, "reason": "LEASE_AGE_EXCEEDED_IDENTITY_UNVERIFIABLE"}
        return {"state": "ACTIVE", **info, "over_age": True}      # stesso processo (creazione coincidente): resta il titolare
    return {"state": "ACTIVE", **info}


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
    if os.environ.get(HOLDER_ENV, "") == str(state["pid"]):      # ACTIVE o UNVERIFIABLE: il titolare (con token) e i suoi discendenti passano
        expected = state.get("token_sha256")
        if not expected:
            # Decisione C: nessuna autenticazione col solo PID. Il lock storico non ha token: nessuno e' titolare (fail-closed per tutti).
            return False, "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED_PID_%s" % state["pid"]
        presented = os.environ.get(TOKEN_ENV, "")
        if presented and hmac.compare_digest(hashlib.sha256(presented.encode("utf-8")).hexdigest(), str(expected)):
            return True, "LEASE_HOLDER"
    if state["state"] == "UNVERIFIABLE":
        return False, "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED_PID_%s" % state["pid"]
    if state.get("legacy"):                      # lock storico con proprietario vivo: nessuno e' autenticato dal solo PID
        return False, "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED_PID_%s" % state["pid"]
    return False, "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_%s" % state["pid"]


# Prefissi dei motivi di DINIEGO del lease (per i consumatori fuori da server/, es. il gateway: ogni diniego e' un rinvio, non un modello rotto).
DENIAL_PREFIXES = ("RESOURCE_LEASED_", "LEASE_OWNER_UNVERIFIABLE_", "LEASE_LEGACY_", "LEASE_UNREADABLE")


def is_denial(reason) -> bool:
    return str(reason or "").startswith(DENIAL_PREFIXES)


def legacy_inventory(path: Path | None = None) -> dict:
    """SOLA LETTURA. Classifica il lock rispetto ai lock storici (senza token) e dice che cosa fare. Non modifica nulla."""
    p = Path(path) if path else lease_path()
    state = lease_state(p)
    out = {"lock_state": state["state"], "legacy": bool(state.get("legacy")), "pid": state.get("pid")}
    if state["state"] == "FREE":
        return {**out, "classification": "NONE", "action": "NONE"}
    if state["state"] == "UNREADABLE":
        return {**out, "classification": "UNREADABLE_OR_MALFORMED", "action": "OPERATOR_REVIEW"}
    try:
        out["lock_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return {**out, "classification": "UNREADABLE_OR_MALFORMED", "action": "OPERATOR_REVIEW"}
    if not state.get("legacy"):
        return {**out, "classification": "CURRENT_FORMAT_TOKEN", "action": "NONE"}
    if state["state"] == "STALE":
        return {**out, "classification": "LEGACY_OWNER_DEAD", "action": "RECOVERABLE_BY_CANONICAL_COORDINATOR"}
    if state["state"] == "ACTIVE":
        return {**out, "classification": "LEGACY_OWNER_ALIVE", "action": "WAIT_FOR_HOLDER_EXIT_NOT_REMOVED"}
    return {**out, "classification": "LEGACY_OWNER_UNKNOWN", "action": "OPERATOR_REVIEW_NOT_REMOVED"}


def migrate_legacy(path: Path | None = None, *, coordinator_held: bool) -> dict:
    """Rimuove un lock storico SOLO se il proprietario e' confermato DEAD e il chiamante tiene il coordinatore canonico. Verifica e
    rimozione stanno nella STESSA sezione protetta, con controllo del contenuto: un lock cambiato nel frattempo non viene toccato.
    ALIVE e UNKNOWN non si rimuovono mai (decisione C)."""
    p = Path(path) if path else lease_path()
    inv = legacy_inventory(p)
    if inv["action"] != "RECOVERABLE_BY_CANONICAL_COORDINATOR":
        return {"migrated": False, "reason": "NOT_RECOVERABLE_" + inv["classification"], **inv}
    if not coordinator_held:
        return {"migrated": False, "reason": "COORDINATOR_NOT_HELD", **inv}
    from . import identity_lock as _il
    try:
        with _il.mutation_guard(p):
            if hashlib.sha256(p.read_bytes()).hexdigest() != inv["lock_sha256"]:
                return {"migrated": False, "reason": "LOCK_CHANGED_DURING_MIGRATION", **inv}
            again = legacy_inventory(p)
            if again["action"] != "RECOVERABLE_BY_CANONICAL_COORDINATOR":
                return {"migrated": False, "reason": "NO_LONGER_RECOVERABLE_" + again["classification"], **again}
            p.unlink()
    except (TimeoutError, OSError) as exc:
        return {"migrated": False, "reason": "GUARD_UNAVAILABLE_" + type(exc).__name__, **inv}
    return {"migrated": True, "reason": "LEGACY_OWNER_CONFIRMED_DEAD", **inv}
