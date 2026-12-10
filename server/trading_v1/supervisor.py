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

# F10 (VEGETA 24fbb850e7): app.py crea un TradingSupervisor PER RICHIESTA, quindi un lock d'istanza non serve. Gli
# scrittori (ingest, resolve_timeout, review_*) sono serializzati da un lock di thread per percorso piu' un lockfile tra
# processi (stessa tecnica del lock di Revenue, ma separata: persistenza Trading != telemetria Revenue).
LOCK_TIMEOUT_S = 10.0
LOCK_STALE_S = 30.0
_THREAD_LOCKS: dict = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: Path):
    key = str(path.resolve())
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(key, threading.RLock())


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
            while fd is None:
                try:
                    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except (FileExistsError, PermissionError):   # Windows: PermissionError mentre il file e' in cancellazione
                    try:
                        if time.time() - lock_path.stat().st_mtime > LOCK_STALE_S:
                            lock_path.unlink()
                            continue
                    except OSError:
                        pass
                    if time.monotonic() > deadline:
                        raise TimeoutError("trading state lock busy: %s" % lock_path.name)
                    time.sleep(0.005)
            try:
                yield
            finally:
                os.close(fd)
                try:
                    lock_path.unlink()
                except OSError:
                    pass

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
