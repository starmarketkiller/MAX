"""principal_admission.py - ammissione di un principal AUTENTICATO (Round O F03 / F02).

Problema (VEGETA, Round N): un chiamante senza identita' diventava `owner`, e un'etichetta passata come parametro valeva identita'.
Sostituire un'etichetta dichiarata con un'altra etichetta dichiarata non cambia la natura del controllo.

Regola di questo modulo: l'identita' si DERIVA da una prova verificata dal server, non si accetta dal chiamante. La prova e' una di due,
entrambe GIA' presenti in NEXUS (nessun sistema parallelo, nessuna credenziale globale nuova):

  * PROVA DI MISSIONE (`admit_from_claim`): il claim di un task della coda durevole (`TaskQueue.assert_claim`) - un token casuale emesso dal
    server, con scadenza. Il soggetto e' il PROPRIETARIO DEL TASK scritto dal server alla creazione (`manifest.created_by`, derivato dalla
    sessione autenticata: `authenticated_scope`), verificato con `task_authorization.authorize_task_access`. Il chiamante non dichiara
    chi e'. Cio' che `assert_claim` NON fa viene fatto qui: token obbligatorio (con token vuoto e senza claim passerebbe), scadenza del
    claim, task in stato attivo.
  * PROVA DI SESSIONE (`admit_from_session`): il JWT di sessione verificato dal server (firma, iss, aud, exp, revoca), passato con la
    funzione che lo verifica (`app._decode_session`). Il soggetto e' il `sub` firmato.

L'oggetto restituito (`AdmittedPrincipal`) non si costruisce dall'esterno (serve il sigillo interno), non si copia ne' si serializza, non
contiene il token e RIVERIFICA la prova a ogni uso (claim rilasciato o scaduto, sessione revocata = rifiutato). Lega: soggetto derivato,
tenant, missione (task), identificativo della prova (impronta, mai il token), fonti richieste, fonti alternative ammesse e validita'.

LIMITE DICHIARATO: nessun meccanismo Python impedisce a codice ostile NELLO STESSO PROCESSO di fabbricare un oggetto o di aprire i file
direttamente. Il modello copre chiamanti accidentali, remoti e altri soggetti, non codice compromesso nel processo del server.
PREREQUISITI NON RISOLTI qui (percorsi che restano BLOCCATI, non ripiegano su `owner`): chiamanti senza claim ne' sessione (CLI locale,
`JarvisService.build_context_pack`, missioni che leggono prima di creare il task), identita' di servizio (richiede il contratto di delega
che `task_authorization` dichiara "futuro"), agenti esterni (nessuna identita' verificabile verso il Vault), F-RL-34 (il token di claim
passa per l'ambiente dei sotto-processi).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from datetime import datetime, timezone
from typing import Callable, Iterable

from jarvis_v1.authenticated_scope import resolve_authenticated_scope
from jarvis_v1.task_authorization import authorize_task_access

PROOF_TASK_CLAIM = "TASK_CLAIM"
PROOF_SESSION = "SESSION"
OWNER = "owner"
AUTHENTICATED_USER = "authenticated_user"
ACTIVE_STATES = frozenset({"QUEUED", "RUNNING"})
_MINT = object()


class AdmissionDenied(Exception):
    """Prova assente, non valida, scaduta o revocata. `reason` e' un codice stabile, mai un valore sensibile."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def configured_owner_user() -> str:
    """L'amministratore configurato sul server: stessa sorgente e stesso default di `app.ADMIN_USER`."""
    return os.environ.get("NEXUS_ADMIN_USER", "admin")


def _owner_scope():
    try:
        return resolve_authenticated_scope(configured_owner_user())
    except PermissionError:
        raise AdmissionDenied("OWNER_NOT_CONFIGURED")


def _lex(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _fingerprint(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


class AdmittedPrincipal:
    """Soggetto AUTENTICATO e ammesso. Si ottiene solo da `admit_from_claim` / `admit_from_session`."""
    __slots__ = ("subject_id", "subject", "policy_class", "tenant_id", "proof_kind", "proof_id", "task_id", "valid_until",
                 "requested_kinds", "alternative_paths", "_verify",
                 "service_id", "delegation_id", "issued_by", "claim_fp")             # Round P: provenienza della delega (None per le altre prove)
    _OPTIONAL = frozenset({"service_id", "delegation_id", "issued_by", "claim_fp"})

    def __init__(self, *, _seal=None, **fields):
        if _seal is not _MINT:
            raise TypeError("AdmittedPrincipal non si costruisce: si ottiene da admit_from_claim o admit_from_session")
        for name in self.__slots__:
            object.__setattr__(self, name, fields.get(name) if name in self._OPTIONAL else fields[name])

    def __setattr__(self, name, value):
        raise AttributeError("AdmittedPrincipal e' immutabile")

    def __delattr__(self, name):
        raise AttributeError("AdmittedPrincipal e' immutabile")

    def __reduce__(self):
        raise TypeError("AdmittedPrincipal non si copia ne' si serializza")

    def __repr__(self):
        return "AdmittedPrincipal(proof=%s, subject=%s, class=%s, task=%s, proof_id=%s)" % (
            self.proof_kind, self.subject, self.policy_class, self.task_id, self.proof_id)

    def check(self, *, full: bool = True, now: float | None = None) -> None:
        """Verifica che l'ammissione valga ORA. `full=False`: solo la validita' temporale locale (per i cicli interni di una singola
        operazione gia' verificata per intero); `full=True`: riverifica la prova alla fonte (claim ancora del titolare, non rilasciato, non
        scaduto, task attivo; sessione non revocata)."""
        t = time.time() if now is None else now
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            raise AdmissionDenied("CLOCK_INVALID")
        if t >= self.valid_until:
            raise AdmissionDenied("ADMISSION_EXPIRED")
        if full:
            self._verify(t)

    def allows_source(self, kind: str, lexical_path: str) -> bool:
        """La fonte (tipo + percorso lessicale normalizzato) e' fra quelle richieste o fra le alternative ammesse?"""
        return kind in self.requested_kinds or lexical_path in self.alternative_paths

    def describe(self) -> dict:
        """Provenienza dell'ammissione per le consegne: mai il token."""
        out = {"proof_kind": self.proof_kind, "proof_id": self.proof_id, "subject": self.subject, "policy_class": self.policy_class,
               "tenant_id": self.tenant_id, "task_id": self.task_id, "valid_until": self.valid_until,
               "requested_kinds": sorted(self.requested_kinds), "alternative_sources": len(self.alternative_paths)}
        if self.service_id is not None:                      # delega di servizio: provenienza completa, mai il segreto ne' il token di claim
            out.update({"service_id": self.service_id, "delegation_id": self.delegation_id, "issued_by": self.issued_by,
                        "claim_fingerprint": self.claim_fp})
        return out


def _sources(kinds: Iterable[str], alternative_paths: Iterable) -> tuple:
    if isinstance(kinds, str) or isinstance(alternative_paths, (str, bytes)):
        raise AdmissionDenied("SOURCES_MUST_BE_A_COLLECTION")
    ks = frozenset(kinds or ())
    alts = frozenset(_lex(p) for p in (alternative_paths or ()))
    if not ks and not alts:
        raise AdmissionDenied("NO_SOURCE_REQUESTED")
    if any(not isinstance(k, str) or not k for k in ks):
        raise AdmissionDenied("SOURCE_KIND_INVALID")
    return ks, alts


def _verify_claim(queue, task_id: str, token: str, owner_scope, now: float) -> tuple:
    if not isinstance(task_id, str) or not task_id:
        raise AdmissionDenied("TASK_ID_REQUIRED")
    if not isinstance(token, str) or not token:
        raise AdmissionDenied("CLAIM_TOKEN_REQUIRED")          # assert_claim con token vuoto e senza claim PASSA: qui no
    try:
        record = queue.assert_claim(task_id, token)
    except KeyError:
        raise AdmissionDenied("TASK_NOT_FOUND")
    except AssertionError:
        raise AdmissionDenied("CLAIM_INVALID_OR_REVOKED")
    except Exception:
        raise AdmissionDenied("CLAIM_UNVERIFIABLE")             # fail-closed: non si puo' verificare = non ammesso
    claim = record.get("dispatch_claim") if isinstance(record, dict) else None
    if not isinstance(claim, dict) or not hmac.compare_digest(str(claim.get("token", "")), token):
        raise AdmissionDenied("CLAIM_INVALID_OR_REVOKED")
    try:
        expires = datetime.fromisoformat(str(claim.get("lease_expires_at")))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        expiry = expires.timestamp()
    except (TypeError, ValueError):
        raise AdmissionDenied("CLAIM_EXPIRY_UNREADABLE")
    if now >= expiry:
        raise AdmissionDenied("CLAIM_EXPIRED")                  # assert_claim non controlla la scadenza
    if record.get("state") not in ACTIVE_STATES:
        raise AdmissionDenied("TASK_NOT_ACTIVE")
    decision = authorize_task_access(queue, record, owner_scope)
    if not decision.allowed:
        raise AdmissionDenied(decision.code)                    # proprietario/tenant non verificati: nessuna identita' di servizio
    return record, expiry


def admit_from_claim(queue, task_id: str, claim_token: str, *, kinds: Iterable[str] = (), alternative_paths: Iterable = (),
                     now: float | None = None) -> AdmittedPrincipal:
    """Prova di MISSIONE. Il soggetto e' il proprietario del task identificato dal claim, non un'etichetta del chiamante."""
    t = time.time() if now is None else now
    ks, alts = _sources(kinds, alternative_paths)
    owner_scope = _owner_scope()
    record, expiry = _verify_claim(queue, task_id, claim_token, owner_scope, t)
    token = claim_token

    def verify(at: float) -> None:
        _verify_claim(queue, task_id, token, owner_scope, at)

    return AdmittedPrincipal(_seal=_MINT, subject_id=owner_scope.user_id, subject=owner_scope.owner, policy_class=OWNER,
                             tenant_id=owner_scope.tenant_id, proof_kind=PROOF_TASK_CLAIM, proof_id=_fingerprint(token), task_id=task_id,
                             valid_until=expiry, requested_kinds=ks, alternative_paths=alts, _verify=verify)


def admit_from_session(session_token: str, decode: Callable[[str], dict], *, kinds: Iterable[str] = (), alternative_paths: Iterable = (),
                       now: float | None = None) -> AdmittedPrincipal:
    """Prova di SESSIONE. `decode` e' la funzione del server che verifica firma, iss, aud, exp e revoca (`app._decode_session`)."""
    t = time.time() if now is None else now
    ks, alts = _sources(kinds, alternative_paths)
    if not isinstance(session_token, str) or not session_token or not callable(decode):
        raise AdmissionDenied("SESSION_TOKEN_REQUIRED")
    try:
        claims = decode(session_token)
    except Exception:
        raise AdmissionDenied("SESSION_INVALID_OR_REVOKED")
    if not isinstance(claims, dict):
        raise AdmissionDenied("SESSION_INVALID_OR_REVOKED")
    jti, exp = claims.get("jti"), claims.get("exp")
    if not isinstance(jti, str) or not jti:
        raise AdmissionDenied("SESSION_WITHOUT_ID")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        raise AdmissionDenied("SESSION_WITHOUT_EXPIRY")
    try:
        scope = resolve_authenticated_scope(claims.get("sub"))
    except PermissionError:
        raise AdmissionDenied("SESSION_SUBJECT_INVALID")
    if t >= float(exp):
        raise AdmissionDenied("SESSION_EXPIRED")
    sub = scope.user_id

    def verify(at: float) -> None:
        try:
            again = decode(session_token)
        except Exception:
            raise AdmissionDenied("SESSION_INVALID_OR_REVOKED")
        if not isinstance(again, dict) or again.get("sub") != sub or again.get("jti") != jti:
            raise AdmissionDenied("SESSION_CHANGED")

    cls = OWNER if sub == configured_owner_user() else AUTHENTICATED_USER
    return AdmittedPrincipal(_seal=_MINT, subject_id=sub, subject=scope.owner, policy_class=cls, tenant_id=scope.tenant_id,
                             proof_kind=PROOF_SESSION, proof_id=_fingerprint(jti), task_id=None, valid_until=float(exp),
                             requested_kinds=ks, alternative_paths=alts, _verify=verify)
