"""Read EA telemetry, reconcile it with the broker snapshot, and refuse a retry.

The EA owns signals, OrderSend and position management. A timeout is not a
failed order: until a deal or a position confirms it, the outcome stays
ambiguous and no second attempt is authorized.
"""
from __future__ import annotations

import contextlib
import json
import os
import threading
import time
import uuid
from pathlib import Path

from nexus_policy import RiskPolicyDenied, enforce_cap
# Round M F10: identita' del possessore e vitalita' del processo con il meccanismo GIA' esistente del lease delle risorse
# (PID + istante di creazione del processo): nessun secondo sistema di lease, nessuna logica PID duplicata.
from orchestrator_v1.core import resource_lease as _rl

# F10 (VEGETA 24fbb850e7): app.py crea un TradingSupervisor PER RICHIESTA, quindi un lock d'istanza non serve. Gli
# scrittori (ingest, resolve_timeout, review_*) sono serializzati da un lock di thread per percorso piu' un lockfile tra
# processi (stessa tecnica del lock di Revenue, ma separata: persistenza Trading != telemetria Revenue).
LOCK_TIMEOUT_S = 10.0
LOCK_STALE_S = 30.0       # SOLO per lockfile senza identita' leggibile (formato storico o scrittura interrotta); mai per un possessore identificato
REAPER_STALE_S = 5.0      # la sezione di recupero dura millisecondi: un `.reap` piu' vecchio e' di un recuperatore morto
_THREAD_LOCKS: dict = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: Path):
    key = str(path.resolve())
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(key, threading.RLock())


_SELF = {"pid": None, "ctime": None}
_HELD: set = set()      # lock che QUESTO processo sta tenendo ora dentro una sezione critica (protetto dal lock di thread per percorso)


def _unlink_retry(path: Path) -> bool:
    """Windows: un lettore con il lockfile aperto (senza FILE_SHARE_DELETE) fa fallire la cancellazione per qualche millisecondo."""
    for _ in range(200):
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            time.sleep(0.005)
        except OSError:
            return False
    return False


def _self_identity():
    """(pid, creazione del processo) calcolati una volta per processo (e ricalcolati dopo un fork): il costo non va nella sezione critica."""
    pid = os.getpid()
    if _SELF["pid"] != pid:
        _SELF["pid"], _SELF["ctime"] = pid, _rl._pid_ctime(pid)
    return pid, _SELF["ctime"]


def _holder(lock_path: Path):
    """Identita' scritta nel lockfile ({pid, pid_ctime, token}) oppure None se assente, vuota, illeggibile o senza pid valido."""
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and isinstance(data.get("pid"), int) and not isinstance(data.get("pid"), bool) and data["pid"] > 0 \
            and isinstance(data.get("token"), str) and data["token"]:
        return data
    return None


def _take_reaper(reap: Path) -> bool:
    """Un solo recupero alla volta: due recuperatori non devono cancellare, uno dopo l'altro, un lock appena riacquisito."""
    for _ in range(2):
        try:
            os.close(os.open(reap, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except (FileExistsError, PermissionError):
            try:
                if time.time() - reap.stat().st_mtime > REAPER_STALE_S:
                    reap.unlink()
                    continue
            except OSError:
                pass
            return False
    return False


def _recover_if_orphan(lock_path: Path) -> bool:
    """True se il lockfile e' stato rimosso o e' sparito (il chiamante riprova subito); False se e' valido e va atteso.
    Un possessore identificato si rimuove SOLO se il suo processo non esiste piu' o il PID e' stato riusato; mai per anzianita'."""
    held = _holder(lock_path)
    if held is not None:
        alive, _why = _rl._owner_alive(held)
        if alive and held["pid"] == os.getpid() and str(lock_path) not in _HELD:
            alive = False          # residuo di una NOSTRA cancellazione fallita: questo processo non lo sta tenendo (il lock di thread e' in mano a noi)
        if alive:
            return False
        seen = held["token"]
    else:
        try:
            if time.time() - lock_path.stat().st_mtime <= LOCK_STALE_S:
                return False
        except OSError:
            return True
        seen = None
    reap = lock_path.with_name(lock_path.name + ".reap")
    if not _take_reaper(reap):
        return False
    try:
        now = _holder(lock_path)
        if (now["token"] if now else None) != seen:
            return True                                    # cambiato nel frattempo: non e' piu' quello esaminato
        if seen is None:
            try:
                if time.time() - lock_path.stat().st_mtime <= LOCK_STALE_S:
                    return True                            # nel frattempo e' stato ricreato (ancora senza identita')
            except OSError:
                return True
        return _unlink_retry(lock_path)
    finally:
        _unlink_retry(reap)


def _empty():
    return {"schema": "trading-supervision-v1", "records": {}, "demo_account_verified": False,
            "live_enabled": False, "live_eligible": False, "audit": []}


class TradingSupervisor:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            with self._exclusive():            # anche la creazione iniziale e' una scrittura: niente istanze che si calpestano
                if not self.path.exists():
                    self._save(_empty())

    def _load(self):
        return _read_json(self.path)

    @contextlib.contextmanager
    def _exclusive(self):
        """Sezione critica load -> modifica -> save. Se il lock non si ottiene entro LOCK_TIMEOUT_S si solleva
        TimeoutError: l'aggiornamento non viene perso in silenzio ne' applicato a meta'."""
        lock_path = self.path.with_name(self.path.name + ".lock")
        with _thread_lock(self.path):
            deadline = time.monotonic() + LOCK_TIMEOUT_S
            fd = None
            token = uuid.uuid4().hex
            while fd is None:
                try:
                    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except (FileExistsError, PermissionError):   # Windows: PermissionError mentre il file e' in cancellazione
                    if _recover_if_orphan(lock_path):
                        continue
                    if time.monotonic() > deadline:
                        raise TimeoutError("trading state lock busy: %s" % lock_path.name)
                    time.sleep(0.005)
            try:
                pid, ctime = _self_identity()
                me = {"pid": pid, "pid_ctime": ctime, "token": token, "created_at": time.time()}
                os.write(fd, json.dumps(me).encode("utf-8"))          # nessun fsync: l'identita' e' di un processo vivo, non va resa durevole
            except BaseException:
                os.close(fd)
                try:
                    lock_path.unlink()
                except OSError:
                    pass
                raise
            _HELD.add(str(lock_path))
            try:
                yield
            finally:
                os.close(fd)
                _HELD.discard(str(lock_path))
                # rilascio legato all'identita': si cancella SOLO il lock con il proprio token (se e' stato sostituito, non e' piu' nostro)
                mine = _holder(lock_path)
                if mine is not None and mine["token"] == token:
                    _unlink_retry(lock_path)

    def _save(self, state):
        # temporaneo UNICO per scrittura (prima: solo il PID, quindi due thread si calpestavano il .tmp)
        temp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
        with temp.open("w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(300):
            try:
                os.replace(temp, self.path)
                return
            except PermissionError:           # Windows: un lettore ha il file aperto per un istante
                if attempt == 299:
                    try:
                        temp.unlink()
                    except OSError:
                        pass
                    raise
                time.sleep(0.01)

    def ingest(self, event):
        with self._exclusive():
            return self._ingest_unlocked(event)

    def _ingest_unlocked(self, event):
        """Store an EA report. Never turns a signal into an order."""
        kind = event.get("kind")
        client_id = str(event.get("client_id") or "")
        if kind not in {"SIGNAL", "ORDER_REPORT", "DEAL", "POSITION"} or not client_id:
            raise ValueError("EA event needs kind and client_id")
        state = self._load()
        record = state["records"].get(client_id, {"client_id": client_id, "retry_allowed": False})
        record["strategy_id"] = event.get("strategy_id")
        record["last_kind"] = kind
        if kind == "SIGNAL":
            record["state"] = record.get("state") or "SIGNAL_ONLY"
        elif kind == "ORDER_REPORT" and event.get("ticket") and event.get("retcode") == 10009:
            record["state"] = "CONFIRMED"
            record["ticket"] = event["ticket"]
        elif kind in {"DEAL", "POSITION"} and (event.get("ticket") or event.get("position_id")):
            record["state"] = "CONFIRMED"
            record["ticket"] = event.get("ticket")
            record["position_id"] = event.get("position_id")
        else:
            record["state"] = "REPORTED"
        record["retry_allowed"] = False
        state["records"][client_id] = record
        state["audit"].append({"kind": kind, "client_id": client_id})
        self._save(state)
        return record

    def resolve_timeout(self, client_id, snapshot):
        with self._exclusive():
            return self._resolve_timeout_unlocked(client_id, snapshot)

    def _resolve_timeout_unlocked(self, client_id, snapshot):
        """Reconcile orders, deals and positions before any retry. Timeout never retries."""
        found = _match(client_id, snapshot)
        state = self._load()
        record = state["records"].get(client_id, {"client_id": client_id})
        if found is None:
            record["state"] = "AMBIGUOUS"
        elif found["where"] == "orders":
            record["state"] = "IN_FLIGHT"
            record["ticket"] = found.get("ticket")
        else:
            record["state"] = "CONFIRMED"
            record["ticket"] = found.get("ticket")
            record["position_id"] = found.get("position_id")
            record["confirmed_by"] = found["where"]
        record["retry_allowed"] = False
        record["timeout"] = True
        state["records"][client_id] = record
        state["audit"].append({"kind": "TIMEOUT_RECONCILED", "client_id": client_id,
                                "state": record["state"]})
        self._save(state)
        return record

    def review_demo(self, report, approval):
        with self._exclusive():
            return self._review_demo_unlocked(report, approval)

    def _review_demo_unlocked(self, report, approval):
        reasons = []
        if not report.get("connected"):
            reasons.append("TERMINAL_NOT_CONNECTED")
        if report.get("trade_mode") != "DEMO":
            reasons.append("NOT_A_DEMO_ACCOUNT")
        if str(report.get("login") or "") != str(approval.get("account_login") or ""):
            reasons.append("ACCOUNT_MISMATCH")
        actor = str(approval.get("verified_by") or "")
        if not actor or actor.startswith("jarvis"):
            reasons.append("IDENTITY_NOT_VERIFIED")
        verified = not reasons
        state = self._load()
        state["demo_account_verified"] = verified
        state["live_enabled"] = False
        state["audit"].append({"kind": "DEMO_REVIEW", "verified": verified, "reasons": reasons})
        self._save(state)
        return {"demo_account_verified": verified, "live_enabled": False,
                "trading_started": False, "reasons": reasons, "orders_sent": 0}

    def review_live(self, report, approval, limits, identity):
        with self._exclusive():
            return self._review_live_unlocked(report, approval, limits, identity)

    def _review_live_unlocked(self, report, approval, limits, identity):
        reasons = []
        phrase = approval.get("phrase")
        if phrase == "ENABLE_LIVE" and not approval.get("approval_id"):
            reasons.append("PHRASE_IS_NOT_AUTHORIZATION")
        if not approval.get("approval_id"):
            reasons.append("MISSING_APPROVAL")
        actor = str(approval.get("actor") or "")
        if not actor or actor.startswith("jarvis"):
            reasons.append("HUMAN_APPROVAL_REQUIRED")
        if not identity.get("fingerprint"):
            reasons.append("IDENTITY_NOT_VERIFIED")
        if str(approval.get("account_login") or "") != str(report.get("login") or ""):
            reasons.append("ACCOUNT_MISMATCH")
        if report.get("trade_mode") != "LIVE" or not report.get("connected"):
            reasons.append("NOT_THE_LIVE_ACCOUNT")
        if not isinstance(limits, dict) or not limits:
            reasons.append("MISSING_RISK_LIMITS")
        else:
            try:
                for field, value in limits.items():
                    enforce_cap(field, value, hardened=True)
            except (RiskPolicyDenied, KeyError):
                reasons.append("RISK_LIMITS_REJECTED")
        eligible = not reasons
        state = self._load()
        state["live_eligible"] = eligible
        state["live_enabled"] = False
        state["audit"].append({"kind": "LIVE_REVIEW", "eligible": eligible, "reasons": reasons})
        self._save(state)
        return {"live_eligible": eligible, "live_enabled": False, "trading_started": False,
                "reasons": reasons, "orders_sent": 0}

    def projection(self):
        state = self._load()
        records = list(state["records"].values())
        return {"order_owner": "MQL5_EA", "accepts_orders": False,
                "demo_account_verified": state["demo_account_verified"],
                "live_enabled": False, "live_eligible": state["live_eligible"],
                "records": records, "audit": state["audit"]}


def _read_json(path):
    """Lettura con brevi tentativi su Windows (il file puo' essere in sostituzione); mai un JSON parziale: la scrittura e' atomica."""
    last = None
    for _ in range(300):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except PermissionError as exc:
            last = exc
            time.sleep(0.01)
    raise last


def _match(client_id, snapshot):
    for where in ("deals", "positions", "orders"):
        for item in snapshot.get(where) or []:
            if str(item.get("client_id") or "") == str(client_id):
                return {**item, "where": where}
    return None


def read_state(path):
    file = Path(path)
    if not path or not file.exists():
        return {"order_owner": "MQL5_EA", "accepts_orders": False, "connected": False,
                "demo_account_verified": False, "live_enabled": False, "records": []}
    state = _read_json(file)
    return {"order_owner": "MQL5_EA", "accepts_orders": False, "connected": False,
            "demo_account_verified": bool(state.get("demo_account_verified")),
            "live_enabled": False, "live_eligible": bool(state.get("live_eligible")),
            "records": list((state.get("records") or {}).values())}
