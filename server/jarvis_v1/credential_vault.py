"""credential_vault.py - DEPOSITO PROTETTO del segreto di delega (Master Unification, decisione B dell'Owner V1.62). ISOLATO: nessun modulo di produzione lo importa.

Problema (VEGETA Round O/P/Q): `ServiceCredential` e' un segreto AL PORTATORE e la sua FONTE non era fissata. Qui la fonte e' un deposito, non una variabile d'ambiente
ne' un'etichetta: il segreto emesso da `service_delegation.issue` si DEPOSITA da una sessione owner autenticata e si RILASCIA soltanto con un lease legato a
SERVIZIO, CAPACITA', MISSIONE e DURATA. Nessun ripiego sull'identita' dell'owner: senza voce valida il rilascio e' NEGATO.

Riuso (nessun sistema parallelo): sessione owner = `service_delegation._require_owner_session`; esclusione = `identity_lock.IdentityLock`; formato dell'identificatore del
servizio = `service_delegation.SERVICE_ID`; la delega resta quella di `service_delegation` (scadenza, revoca, claim, fonti: invariate). Il deposito e' un livello SOTTO di essa.

Protezione a riposo: il segreto non e' mai in chiaro su disco. Backend predefinito su Windows: DPAPI dell'UTENTE (CryptProtectData, senza UI), con ENTROPIA legata alla voce
(`entry_id|service_id`): un blob copiato su un'altra voce non si decifra. Senza backend di protezione il deposito NON parte (fail-closed): non esiste un ripiego in chiaro.

Che cosa e' un lease: `{lease_id, entry_id, mission_id, capability, expires_at, max_uses, uses, revoked}` nel file. Il segreto esce solo da `CredentialLease.reveal(mission_id, capability)` se:
voce non revocata e non scaduta, lease non scaduto/revocato, missione e capacita' coincidono con quelle del lease, usi < max_uses. Un rifiuto per non corrispondenza NON consuma un uso.

LIMITI DICHIARATI (da non nascondere):
  * DPAPI protegge dalla lettura OFFLINE del file e da altri UTENTI Windows; NON da altri processi dello STESSO utente ne' da codice ostile nello stesso processo
    (come per `principal_admission`). La separazione dei processi di servizio richiede un account di servizio dedicato: decisione dell'Owner, non presa qui;
  * le scope (servizio, capacita', missione) e le durate sono applicate dal deposito, ma `MAX_ENTRY_TTL_S` e `MAX_LEASE_TTL_S` sono limiti DIFENSIVI scelti qui, non dedotti da una fonte;
  * il file dei lease e' fidato come il file delle deleghe: chi puo' scriverlo puo' alterare conteggi e scadenze (non puo' pero' ricavare il segreto senza DPAPI);
  * il segreto rilasciato e' una stringa in memoria del chiamante: dopo `reveal` vale il perimetro del processo;
  * nessuna attivazione produttiva: nessun servizio costruisce un `CredentialVault` (regola statica verificata da test_recomposition_credential_vault).
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import secrets as _secrets
import time
import uuid
from pathlib import Path
from typing import Iterable

from jarvis_v1 import service_delegation as sd
from jarvis_v1.principal_admission import AdmissionDenied
from orchestrator_v1.core.identity_lock import IdentityLock

SCHEMA = "nexus-credential-vault-v1"
CAPABILITY = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
MISSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
MAX_ENTRY_TTL_S = 24 * 3600.0
MAX_LEASE_TTL_S = 300.0
MAX_USES = 5
LOCK_TIMEOUT_S = 10.0


class VaultDenied(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


# ------------------------------------------------------------------ protezione a riposo
class ProtectionBackend:
    name = "abstract"

    def protect(self, data: bytes, entropy: bytes) -> bytes:       # pragma: no cover - interfaccia
        raise NotImplementedError

    def unprotect(self, blob: bytes, entropy: bytes) -> bytes:     # pragma: no cover - interfaccia
        raise NotImplementedError


class DpapiBackend(ProtectionBackend):
    """DPAPI dell'UTENTE corrente (Windows). Nessuna finestra (CRYPTPROTECT_UI_FORBIDDEN). Entropia aggiuntiva obbligatoria."""
    name = "windows-dpapi-current-user"
    _UI_FORBIDDEN = 0x1

    def __init__(self):
        if os.name != "nt":
            raise VaultDenied("NO_PROTECTION_BACKEND_ON_THIS_PLATFORM")

    @staticmethod
    def _blob(data: bytes):
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
        buf = ctypes.create_string_buffer(data, len(data))
        return DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf, DATA_BLOB

    def _call(self, fn_name: str, data: bytes, entropy: bytes) -> bytes:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        din, keep1, blob_t = self._blob(data)
        ent, keep2, _ = self._blob(entropy)
        out = blob_t()
        fn = getattr(crypt32, fn_name)
        if fn_name == "CryptProtectData":
            ok = fn(ctypes.byref(din), None, ctypes.byref(ent), None, None, self._UI_FORBIDDEN, ctypes.byref(out))
        else:
            ok = fn(ctypes.byref(din), None, ctypes.byref(ent), None, None, self._UI_FORBIDDEN, ctypes.byref(out))
        if not ok:
            raise VaultDenied("PROTECTION_BACKEND_REFUSED_%s" % fn_name)
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(out.pbData)
            del keep1, keep2

    def protect(self, data: bytes, entropy: bytes) -> bytes:
        return self._call("CryptProtectData", data, entropy)

    def unprotect(self, blob: bytes, entropy: bytes) -> bytes:
        return self._call("CryptUnprotectData", blob, entropy)


def default_backend() -> ProtectionBackend:
    return DpapiBackend()                                           # su altre piattaforme solleva VaultDenied: nessun ripiego in chiaro


def _entropy(entry_id: str, service_id: str) -> bytes:
    return ("nexus-credential-vault-v1|%s|%s" % (entry_id, service_id)).encode("utf-8")


# ------------------------------------------------------------------ deposito
class CredentialLease:
    """Riferimento a un lease. Non contiene il segreto: lo ottiene da `reveal`. Immutabile, non copiabile, non serializzabile."""
    __slots__ = ("_vault", "lease_id", "mission_id", "capability", "expires_at")

    def __init__(self, vault: "CredentialVault", lease_id: str, mission_id: str, capability: str, expires_at: float):
        for k, v in (("_vault", vault), ("lease_id", lease_id), ("mission_id", mission_id), ("capability", capability), ("expires_at", expires_at)):
            object.__setattr__(self, k, v)

    def reveal(self, *, mission_id: str, capability: str, now: float | None = None) -> str:
        return self._vault._reveal(self.lease_id, mission_id, capability, now)

    def __setattr__(self, name, value):
        raise AttributeError("CredentialLease is immutable")

    def __repr__(self):
        return "CredentialLease(lease_id=%s, mission=%s, capability=%s, expires_at=%s, secret=<omesso>)" % (self.lease_id, self.mission_id, self.capability, self.expires_at)

    __str__ = __repr__

    def __copy__(self):
        raise TypeError("CredentialLease cannot be copied")

    def __deepcopy__(self, memo):
        raise TypeError("CredentialLease cannot be copied")

    def __reduce__(self):
        raise TypeError("CredentialLease cannot be serialized")


class CredentialVault:
    def __init__(self, path, backend: ProtectionBackend | None = None):
        self.path = Path(path)
        self._lock_path = self.path.with_name(self.path.name + ".lock")
        self._backend = backend if backend is not None else default_backend()
        if not isinstance(self._backend, ProtectionBackend):
            raise VaultDenied("BACKEND_INVALID")

    # --- file
    def _load(self) -> dict:
        for _ in range(20):
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {"entries": {}, "leases": {}}
            except PermissionError:
                time.sleep(0.01)
                continue
            except (OSError, ValueError):
                raise VaultDenied("VAULT_UNREADABLE")
            if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("entries"), dict) or not isinstance(data.get("leases"), dict):
                raise VaultDenied("VAULT_MALFORMED")
            return {"entries": data["entries"], "leases": data["leases"]}
        raise VaultDenied("VAULT_UNREADABLE")

    def _mutate(self, fn):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with IdentityLock(self._lock_path, timeout=LOCK_TIMEOUT_S, label="credential-vault"):
                try:
                    cur = self._load()
                except VaultDenied as exc:
                    if exc.reason != "VAULT_MALFORMED" or self.path.exists():
                        raise
                    cur = {"entries": {}, "leases": {}}
                result = fn(cur)
                tmp = self.path.with_name("%s.%d.%s.tmp" % (self.path.name, os.getpid(), uuid.uuid4().hex[:8]))
                tmp.write_text(json.dumps({"schema": SCHEMA, **cur}, sort_keys=True), encoding="utf-8")
                os.replace(tmp, self.path)
                return result
        except TimeoutError:
            raise VaultDenied("VAULT_BUSY")

    # --- operazioni dell'owner
    def deposit(self, issuer, *, service_id: str, capabilities: Iterable[str], secret: str, ttl_s: float, delegation_id: str | None = None, now: float | None = None) -> str:
        """Deposita il segreto di una delega per UN servizio e un insieme dichiarato di capacita'. Solo da una sessione owner autenticata."""
        t = time.time() if now is None else now
        try:
            sd._require_owner_session(issuer, t)
        except AdmissionDenied as exc:
            raise VaultDenied(exc.reason)
        if not isinstance(service_id, str) or not sd.SERVICE_ID.fullmatch(service_id):
            raise VaultDenied("SERVICE_ID_INVALID")
        caps = sorted(set(capabilities))
        if not caps or any(not isinstance(c, str) or not CAPABILITY.fullmatch(c) for c in caps):
            raise VaultDenied("CAPABILITIES_INVALID")
        if not isinstance(secret, str) or not secret:
            raise VaultDenied("SECRET_REQUIRED")
        if not _is_num(ttl_s) or not 0 < ttl_s <= MAX_ENTRY_TTL_S:
            raise VaultDenied("TTL_INVALID_OR_TOO_LONG")
        entry_id = uuid.uuid4().hex
        blob = self._backend.protect(secret.encode("utf-8"), _entropy(entry_id, service_id))
        rec = {"entry_id": entry_id, "service_id": service_id, "capabilities": caps, "blob_b64": base64.b64encode(blob).decode("ascii"),
               "tenant_id": issuer.tenant_id, "deposited_by": issuer.subject, "issuer_proof_id": issuer.proof_id, "deposited_at": t,
               "expires_at": t + float(ttl_s), "revoked": False, "delegation_id": delegation_id, "backend": self._backend.name}
        self._mutate(lambda d: d["entries"].__setitem__(entry_id, rec))
        return entry_id

    def revoke(self, issuer, entry_id: str, *, now: float | None = None) -> bool:
        t = time.time() if now is None else now
        try:
            sd._require_owner_session(issuer, t)
        except AdmissionDenied as exc:
            raise VaultDenied(exc.reason)

        def apply(d):
            e = d["entries"].get(entry_id)
            if not isinstance(e, dict):
                return False
            e["revoked"] = True
            for lease in d["leases"].values():
                if isinstance(lease, dict) and lease.get("entry_id") == entry_id:
                    lease["revoked"] = True
            return True
        return self._mutate(apply)

    # --- operazioni del servizio
    def lease(self, *, service_id: str, capability: str, mission_id: str, ttl_s: float, max_uses: int = 1, now: float | None = None) -> CredentialLease:
        """Concede un lease per (servizio, capacita', missione). NEGATO se non esiste una voce valida: mai un ripiego sull'owner."""
        t = time.time() if now is None else now
        if not isinstance(service_id, str) or not sd.SERVICE_ID.fullmatch(service_id):
            raise VaultDenied("SERVICE_ID_INVALID")
        if not isinstance(capability, str) or not CAPABILITY.fullmatch(capability):
            raise VaultDenied("CAPABILITY_INVALID")
        if not isinstance(mission_id, str) or not MISSION_ID.fullmatch(mission_id):
            raise VaultDenied("MISSION_ID_INVALID")
        if not _is_num(ttl_s) or not 0 < ttl_s <= MAX_LEASE_TTL_S:
            raise VaultDenied("LEASE_TTL_INVALID_OR_TOO_LONG")
        if not isinstance(max_uses, int) or isinstance(max_uses, bool) or not 1 <= max_uses <= MAX_USES:
            raise VaultDenied("MAX_USES_INVALID")

        def apply(d):
            cands = [e for e in d["entries"].values() if isinstance(e, dict) and e.get("service_id") == service_id and capability in (e.get("capabilities") or [])
                     and e.get("revoked") is False and _is_num(e.get("expires_at")) and e["expires_at"] > t]
            if not cands:
                raise VaultDenied("NO_VALID_ENTRY_FOR_SERVICE_AND_CAPABILITY")
            entry = max(cands, key=lambda e: e["deposited_at"])
            lease_id = uuid.uuid4().hex
            exp = min(t + float(ttl_s), entry["expires_at"])           # il lease non sopravvive alla voce
            d["leases"][lease_id] = {"lease_id": lease_id, "entry_id": entry["entry_id"], "service_id": service_id, "mission_id": mission_id,
                                     "capability": capability, "granted_at": t, "expires_at": exp, "max_uses": max_uses, "uses": 0, "revoked": False}
            return CredentialLease(self, lease_id, mission_id, capability, exp)
        return self._mutate(apply)

    def _reveal(self, lease_id: str, mission_id: str, capability: str, now: float | None) -> str:
        t = time.time() if now is None else now
        box = {}

        def apply(d):
            lease = d["leases"].get(lease_id)
            if not isinstance(lease, dict):
                raise VaultDenied("LEASE_UNKNOWN")
            if lease.get("revoked") is not False:
                raise VaultDenied("LEASE_REVOKED")
            if not _is_num(lease.get("expires_at")) or lease["expires_at"] <= t:
                raise VaultDenied("LEASE_EXPIRED")
            if lease.get("mission_id") != mission_id or lease.get("capability") != capability:
                raise VaultDenied("SCOPE_MISMATCH")                    # nessun uso consumato
            entry = d["entries"].get(lease.get("entry_id"))
            if not isinstance(entry, dict) or entry.get("revoked") is not False or not _is_num(entry.get("expires_at")) or entry["expires_at"] <= t:
                raise VaultDenied("ENTRY_REVOKED_OR_EXPIRED")
            if entry.get("service_id") != lease.get("service_id") or capability not in (entry.get("capabilities") or []):
                raise VaultDenied("ENTRY_SCOPE_CHANGED")
            if not isinstance(lease.get("uses"), int) or lease["uses"] >= lease.get("max_uses", 0):
                raise VaultDenied("LEASE_USES_EXHAUSTED")
            try:
                blob = base64.b64decode(entry["blob_b64"], validate=True)
                secret = self._backend.unprotect(blob, _entropy(entry["entry_id"], entry["service_id"])).decode("utf-8")
            except VaultDenied:
                raise
            except Exception:                                          # blob alterato/spostato/non decifrabile
                raise VaultDenied("SECRET_UNPROTECT_FAILED")
            lease["uses"] += 1                                          # consumo e rilascio nella STESSA sezione protetta
            box["secret"] = secret
            return None
        self._mutate(apply)
        return box["secret"]

    def describe(self) -> dict:
        """Provenienza: identificatori e conteggi, MAI il segreto ne' il blob."""
        d = self._load()
        return {"entries": [{k: e.get(k) for k in ("entry_id", "service_id", "capabilities", "expires_at", "revoked", "deposited_by", "backend")} for e in d["entries"].values()],
                "leases": [{k: l.get(k) for k in ("lease_id", "service_id", "mission_id", "capability", "expires_at", "uses", "max_uses", "revoked")} for l in d["leases"].values()]}
