"""service_delegation.py - contratto di DELEGA AUTENTICATA per le identita' di servizio (Round P, F03 prerequisito).

Problema (VEGETA, Round O): l'ammissione di missione deriva il soggetto dal PROPRIETARIO DEL TASK, non da un'identita' di servizio; `task_authorization`
dichiara che le identita' di servizio/interne richiedono "un futuro contratto di delega esplicito". Finche' non c'e' un contratto, i chiamanti senza claim
ne' sessione (servizio Jarvis, CLI, missioni che leggono prima di creare il task) restano BLOCCATI. Questo modulo e' quel contratto, in forma isolata:
NON e' collegato ai percorsi produttivi e non attiva nulla; chi lo vorra' usare lo fara' esplicitamente, e senza delega il percorso resta BLOCCATO.

Riuso (nessun sistema parallelo, nessuna credenziale globale, nessuna variabile d'ambiente che dichiari un'identita'):
  * EMISSIONE: solo da un'ammissione di SESSIONE dell'owner (`principal_admission.admit_from_session`, il JWT verificato dal server). Un'ammissione
    di claim (l'esecutore) NON puo' delegare a se stessa ne' ad altri;
  * LEGAME AL TENTATIVO: se la delega e' legata a un task, riusa il claim della coda durevole (`TaskQueue`): all'emissione si verifica il claim
    (token, scadenza, stato) e si registrano SOLO l'impronta del claim e il numero di tentativo (`dispatch_attempts`); il servizio non riceve mai il
    token di claim. A ogni uso il record di coda deve mostrare ANCORA lo stesso claim (non rilasciato, non scaduto), lo stesso tentativo e lo stato attivo;
  * PROPRIETA'/TENANT: `task_authorization.authorize_task_access` (esistente) e `authenticated_scope` (esistente);
  * ESCLUSIONE: lo stesso `IdentityLock` (Round N/O) del registro dei grant dell'Analyst: un solo meccanismo di lock;
  * SCHEMA: l'idea di grant nominato con scadenza e revoca viene da `awareness/grant.ReadGrant` (stesso formato dell'identificativo del chiamante).

Che cosa lega una delega: identita' del SERVIZIO (derivata dal record, mai dichiarata dal chiamante), tenant, chi l'ha emessa (soggetto derivato dalla
sessione dell'owner), missione e tentativo e claim (se legata a un task), fonti ammesse (tipi + percorsi alternativi lessicali), scadenza, revoca e
provenienza (`describe()`: impronte, mai il segreto). Il chiamante presenta SOLO un segreto opaco; il servizio e' quello scritto nel record.

Il segreto e' un valore casuale emesso dal server e mostrato UNA volta; nel file si conserva solo il suo SHA-256. Non e' il token Bridge e non lo sostituisce.

LIMITI DICHIARATI (da non nascondere):
  * il file delle deleghe e' fidato come il file dei grant dell'Analyst e come la coda: chi puo' scriverlo puo' emettere deleghe. Nessuna firma crittografica
    (introdurla richiederebbe una chiave nuova: decisione dell'Owner);
  * e' un segreto al portatore: chi lo possiede e' il servizio. Non autentica il PROCESSO (come il claim di coda): non c'e' prova di possesso;
  * la delega non e' vincolata alla validita' della sessione che l'ha emessa dopo l'emissione: vale scadenza e revoca esplicita;
  * codice ostile nello stesso processo non e' coperto (come per `principal_admission`);
  * `MAX_TTL_S` e' un limite difensivo scelto qui, non dedotto da una fonte;
  * F-RL-34 (il token di claim viaggia nell'ambiente dei sotto-processi) non e' risolto: questa delega NON usa l'ambiente.
Nessuna attivazione produttiva: i percorsi senza delega restano BLOCCATI.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from jarvis_v1 import principal_admission as pa
from jarvis_v1.principal_admission import AdmissionDenied, AdmittedPrincipal
from jarvis_v1.task_authorization import authorize_task_access
from orchestrator_v1.core.identity_lock import IdentityLock

PROOF_SERVICE_DELEGATION = "SERVICE_DELEGATION"
SERVICE = "service_delegate"
SCHEMA = "nexus-service-delegations-v1"
SERVICE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")          # lo stesso formato di `awareness/grant.CALLER_ID`
MAX_TTL_S = 3600.0                                              # difensivo, non da una fonte
LOCK_TIMEOUT_S = 10.0
STORE_ENV = "NEXUS_SERVICE_DELEGATIONS"                         # solo il PERCORSO del file: mai un'identita'


@dataclass(frozen=True)
class IssuedDelegation:
    """Esito dell'emissione. `secret` si mostra una sola volta: nel file resta solo il suo SHA-256."""
    delegation_id: str
    secret: str
    expires_at: float
    service_id: str

    def __repr__(self):
        return "IssuedDelegation(delegation_id=%s, service_id=%s, expires_at=%s, secret=<omesso>)" % (self.delegation_id, self.service_id, self.expires_at)


def _sha(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


class DelegationStore:
    """File JSON delle deleghe. Lettura fail-closed (assente/corrotto = nessuna delega); scrittura atomica sotto `IdentityLock`."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock_path = self.path.with_name(self.path.name + ".lock")

    @classmethod
    def from_environment(cls):
        raw = os.environ.get(STORE_ENV)
        if not raw:
            raise AdmissionDenied("DELEGATION_STORE_NOT_CONFIGURED")
        return cls(raw)

    def load(self) -> dict:
        for _ in range(20):
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {}
            except PermissionError:                         # Windows: file in sostituzione atomica
                time.sleep(0.01)
                continue
            except (OSError, ValueError):
                raise AdmissionDenied("DELEGATION_STORE_UNREADABLE")
            if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("delegations"), dict):
                raise AdmissionDenied("DELEGATION_STORE_MALFORMED")
            return data["delegations"]
        raise AdmissionDenied("DELEGATION_STORE_UNREADABLE")

    def mutate(self, fn):
        """Applica `fn(dict)->risultato` alle deleghe sotto lock e riscrive il file in modo atomico."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with IdentityLock(self._lock_path, timeout=LOCK_TIMEOUT_S, label="delegations"):
                try:
                    current = self.load()
                except AdmissionDenied as exc:
                    if exc.reason != "DELEGATION_STORE_MALFORMED" or self.path.exists():
                        raise
                    current = {}
                result = fn(current)
                tmp = self.path.with_name("%s.%d.%s.tmp" % (self.path.name, os.getpid(), uuid.uuid4().hex[:8]))
                tmp.write_text(json.dumps({"schema": SCHEMA, "delegations": current}, sort_keys=True), encoding="utf-8")
                os.replace(tmp, self.path)
                return result
        except TimeoutError:
            raise AdmissionDenied("DELEGATION_STORE_BUSY")


def _require_owner_session(issuer, now: float) -> None:
    if not isinstance(issuer, AdmittedPrincipal):
        raise AdmissionDenied("ISSUER_NOT_AUTHENTICATED")
    if issuer.proof_kind != pa.PROOF_SESSION or issuer.policy_class != pa.OWNER:
        raise AdmissionDenied("ISSUER_MUST_BE_THE_AUTHENTICATED_OWNER_SESSION")
    issuer.check(full=True, now=now)


def _norm_sources(kinds: Iterable[str], alternative_paths: Iterable) -> tuple:
    ks, alts = pa._sources(kinds, alternative_paths)
    return sorted(ks), sorted(alts)


def issue(store: DelegationStore, issuer, *, service_id: str, kinds: Iterable[str] = (), alternative_paths: Iterable = (), ttl_s: float,
          queue=None, task_id: str | None = None, claim_token: str | None = None, now: float | None = None) -> IssuedDelegation:
    """Emette una delega a un SERVIZIO. Solo l'owner autenticato (sessione) puo' emetterla."""
    t = time.time() if now is None else now
    _require_owner_session(issuer, t)
    if not isinstance(service_id, str) or not SERVICE_ID.fullmatch(service_id):
        raise AdmissionDenied("SERVICE_ID_INVALID")
    ks, alts = _norm_sources(kinds, alternative_paths)
    if not _is_num(ttl_s) or not 0 < ttl_s <= MAX_TTL_S:
        raise AdmissionDenied("TTL_INVALID_OR_TOO_LONG")
    expires = t + float(ttl_s)
    bound = {"task_id": None, "claim_fp": None, "attempt": None}
    if task_id is not None or claim_token is not None:
        if not isinstance(task_id, str) or not task_id or queue is None:
            raise AdmissionDenied("TASK_AND_QUEUE_REQUIRED_FOR_TASK_BOUND_DELEGATION")
        if not isinstance(claim_token, str) or not claim_token:
            raise AdmissionDenied("CLAIM_TOKEN_REQUIRED")
        record, lease_expiry = pa._verify_claim(queue, task_id, claim_token, pa._owner_scope(), t)
        expires = min(expires, lease_expiry)                       # la delega non sopravvive al claim su cui poggia
        bound = {"task_id": task_id, "claim_fp": pa._fingerprint(claim_token), "attempt": int(record.get("dispatch_attempts") or 0)}
    secret = secrets.token_urlsafe(32)
    delegation_id = uuid.uuid4().hex
    rec = {"delegation_id": delegation_id, "secret_sha256": _sha(secret), "service_id": service_id, "tenant_id": issuer.tenant_id,
           "issued_by": issuer.subject, "issuer_proof_id": issuer.proof_id, "issued_at": t, "expires_at": expires, "revoked": False,
           "kinds": ks, "alternative_paths": alts, **bound}
    store.mutate(lambda d: d.__setitem__(delegation_id, rec))
    return IssuedDelegation(delegation_id, secret, expires, service_id)


def revoke(store: DelegationStore, issuer, delegation_id: str, *, now: float | None = None) -> bool:
    """Revoca una delega. Solo l'owner autenticato. True se esisteva ed e' ora revocata."""
    t = time.time() if now is None else now
    _require_owner_session(issuer, t)
    if not isinstance(delegation_id, str) or not delegation_id:
        raise AdmissionDenied("DELEGATION_ID_REQUIRED")

    def apply(d):
        rec = d.get(delegation_id)
        if not isinstance(rec, dict):
            return False
        rec["revoked"] = True
        return True
    return store.mutate(apply)


def _find(delegations: dict, secret: str):
    digest = _sha(secret)
    found = None
    for rec in delegations.values():                      # nessuna uscita anticipata: tempo indipendente da quale record coincide
        if isinstance(rec, dict) and isinstance(rec.get("secret_sha256"), str) and hmac.compare_digest(rec["secret_sha256"], digest):
            found = rec
    return found


def _verify(store: DelegationStore, queue, secret: str, owner_scope, now: float, *, historical_completed=False) -> tuple:
    """Rilegge TUTTO dalla fonte e ritorna (record, scadenza effettiva). Qualunque dubbio = AdmissionDenied.

    `historical_completed` is F2/replay only: a COMPLETED task may be re-read by the same task-bound grant.
    Review submit and consume effects still require an ACTIVE claim.
    """
    rec = _find(store.load(), secret)
    if rec is None:
        raise AdmissionDenied("DELEGATION_INVALID")
    if rec.get("revoked") is not False:
        raise AdmissionDenied("DELEGATION_REVOKED")
    exp = rec.get("expires_at")
    if not _is_num(exp):
        raise AdmissionDenied("DELEGATION_EXPIRY_UNREADABLE")
    if now >= exp:
        raise AdmissionDenied("DELEGATION_EXPIRED")
    if rec.get("tenant_id") != owner_scope.tenant_id:
        raise AdmissionDenied("DELEGATION_TENANT_MISMATCH")
    if not isinstance(rec.get("service_id"), str) or not SERVICE_ID.fullmatch(rec["service_id"]):
        raise AdmissionDenied("SERVICE_ID_INVALID")
    task_id = rec.get("task_id")
    if task_id is None:
        if rec.get("claim_fp") is not None or rec.get("attempt") is not None:
            raise AdmissionDenied("DELEGATION_RECORD_INCONSISTENT")
        return rec, float(exp)
    if queue is None:
        raise AdmissionDenied("QUEUE_REQUIRED_FOR_TASK_BOUND_DELEGATION")
    try:
        task = queue.get(task_id)
    except KeyError:
        raise AdmissionDenied("TASK_NOT_FOUND")
    except Exception:
        raise AdmissionDenied("TASK_UNVERIFIABLE")
    completed_historical = (historical_completed and isinstance(task, dict) and task.get("state") == "COMPLETED")
    if not isinstance(task, dict) or (task.get("state") not in pa.ACTIVE_STATES and not completed_historical):
        raise AdmissionDenied("TASK_NOT_ACTIVE")
    claim = task.get("dispatch_claim")
    if not isinstance(claim, dict) or not isinstance(claim.get("token"), str) or not hmac.compare_digest(pa._fingerprint(claim["token"]), str(rec.get("claim_fp"))):
        raise AdmissionDenied("CLAIM_NO_LONGER_HELD")
    if int(task.get("dispatch_attempts") or 0) != rec.get("attempt"):
        raise AdmissionDenied("ATTEMPT_CHANGED")
    decision = authorize_task_access(queue, task, owner_scope)
    if not decision.allowed:
        raise AdmissionDenied(decision.code)
    if completed_historical:
        return rec, float(exp)
    try:
        from datetime import datetime, timezone
        lease = datetime.fromisoformat(str(claim.get("lease_expires_at")))
        if lease.tzinfo is None:
            lease = lease.replace(tzinfo=timezone.utc)
        lease_ts = lease.timestamp()
    except (TypeError, ValueError):
        raise AdmissionDenied("CLAIM_EXPIRY_UNREADABLE")
    if now >= lease_ts:
        raise AdmissionDenied("CLAIM_EXPIRED")
    return rec, min(float(exp), lease_ts)





def admit_from_delegation(store: DelegationStore, secret: str, *, queue=None, kinds: Iterable[str] = (), alternative_paths: Iterable = (),
                          now: float | None = None, historical_completed: bool = False) -> AdmittedPrincipal:
    """Prova di SERVIZIO. Il chiamante presenta SOLO il segreto opaco: il servizio, il tenant, chi ha delegato, la missione, il tentativo e le fonti
    ammesse vengono dal record del server. Le fonti richieste devono essere un SOTTOINSIEME di quelle delegate."""
    t = time.time() if now is None else now
    ks, alts = pa._sources(kinds, alternative_paths)
    if not isinstance(secret, str) or not secret:
        raise AdmissionDenied("DELEGATION_SECRET_REQUIRED")
    owner_scope = pa._owner_scope()
    rec, until = _verify(store, queue, secret, owner_scope, t, historical_completed=historical_completed)
    if not ks <= frozenset(rec.get("kinds") or ()) or not alts <= frozenset(rec.get("alternative_paths") or ()):
        raise AdmissionDenied("SOURCE_NOT_DELEGATED")

    def verify(at: float) -> None:
        _verify(store, queue, secret, owner_scope, at, historical_completed=historical_completed)

    return AdmittedPrincipal(_seal=pa._MINT, subject_id=rec["service_id"], subject="service:" + rec["service_id"], policy_class=SERVICE,
                             tenant_id=rec["tenant_id"], proof_kind=PROOF_SERVICE_DELEGATION, proof_id=pa._fingerprint(secret),
                             task_id=rec.get("task_id"), valid_until=until, requested_kinds=ks, alternative_paths=alts, _verify=verify,
                             service_id=rec["service_id"], delegation_id=rec["delegation_id"], issued_by=rec.get("issued_by"),
                             claim_fp=rec.get("claim_fp"))
