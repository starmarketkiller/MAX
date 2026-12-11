"""analyst_grants.py - autorizzazione verificata dal SERVER per il Backtest Analyst (F02: VEGETA 24fbb850e7, Round M, Round N).

I consensi dichiarati nel body (`authorize_*`) non sono una prova: chiunque abbia un token puo' scriverli. La trasmissione del report a un
servizio esterno a pagamento richiede una CONCESSIONE (grant) scritta dall'operatore in un file sul server (NEXUS_BACKTEST_ANALYST_GRANTS),
fuori dal body e fuori dal repo. Una concessione lega:
  * soggetto     - l'identita' autenticata (username) che puo' usarla;
  * report       - lo SHA-256 del report autorizzato;
  * domanda      - la `question` e' parte del contenuto TRASMESSO: senza `question_sha256` nella concessione nessuna domanda puo' essere
                   inoltrata; con `question_sha256` solo quella domanda esatta (dopo normalizzazione);
  * destinazione - l'host del servizio esterno (es. "api.openai.com"); l'endpoint effettivo del client deve corrispondere (https, porta 443, /v1);
  * limiti       - max_calls (RISERVE), max_output_tokens, max_input_bytes (byte di report + domanda TRASMESSI: tutto il contenuto autorizzato);
  * validita'    - not_before / expires_at (epoch, secondi).

Modello a due passi (Round N), entrambi sotto lo stesso lock con identita' del possessore (`orchestrator_v1.core.identity_lock`):
  1. `reserve()`  - rilegge le concessioni dal file (una concessione revocata o modificata non e' piu' valida), verifica validita', limiti e
                    conteggio, e scrive nel registro una RISERVA con id univoco e impronta della concessione. Restituisce un `Reservation`.
  2. `begin_attempt()` - ultimo confine di invio, chiamato da `analyze()` PRIMA di creare il client: rilegge di nuovo concessione e registro,
                    riverifica validita'/revoca, contenuto (impronta), destinazione, token e byte effettivamente trasmessi, e registra il
                    TENTATIVO. Senza una riserva presente nel registro non c'e' invio: il `Reservation` e' solo un puntatore, la prova sta
                    nel registro del server. Un tentativo per riserva (ATTEMPTS_PER_RESERVATION): i retry del client sono disattivati
                    (max_retries=0) e un nuovo invio richiede una nuova riserva, quindi riserve e tentativi sono contati separatamente.
Round O F02 - identita', destinazione completa, byte, limiti:
  * IDENTITA': `reserve` e `begin_attempt` non accettano piu' un soggetto dichiarato: richiedono un'AMMISSIONE DI SESSIONE
    (`principal_admission.admit_from_session`: JWT verificato dal server, non revocato). Il soggetto e' derivato dalla sessione; l'id della
    prova e' scritto nella riserva e riconfermato al confine di invio (sessione sostituita o revocata = nessun invio).
  * DESTINAZIONE COMPLETA: oltre all'host, la concessione porta `destination_url` (https, porta 443, percorso, niente credenziali/query);
    l'URL effettivo del client deve coincidere dopo normalizzazione.
  * BYTE, distinti: `max_input_bytes` = report + domanda (CONTENUTO autorizzato); `max_request_bytes` = corpo JSON SERIALIZZATO effettivo
    (prompt di sistema, delimitatori, parametri), misurato come limite superiore (`json.dumps` con escape ASCII e separatori larghi).
    NON misurati ne' applicati: overhead di trasporto (intestazioni HTTP, TLS) e LIMITE MONETARIO: nessun importo in euro e' applicabile da qui
    (il costo dipende dal conteggio token del fornitore). Il registro lo dichiara in ogni tentativo (`not_enforced`).
  * TENTATIVI: riserve e tentativi sono contati separatamente; un tentativo per riserva e mai piu' tentativi che chiamate concesse.
Fail-closed: file assente, illeggibile o malformato = nessuna concessione. Nessuna chiamata a provider qui.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from urllib.parse import urlsplit

from jarvis_v1.principal_admission import PROOF_SESSION, AdmissionDenied, AdmittedPrincipal
from orchestrator_v1.core.identity_lock import IdentityLock

GRANTS_ENV = "NEXUS_BACKTEST_ANALYST_GRANTS"
_REQUIRED = ("grant_id", "subject", "report_sha256", "destination", "destination_url", "max_calls", "max_output_tokens", "max_input_bytes",
             "max_request_bytes", "not_before", "expires_at")

OK = "OK"
NO_STORE = "NO_GRANT_STORE"
NO_GRANT = "NO_MATCHING_GRANT"
EXPIRED = "GRANT_EXPIRED"
NOT_YET = "GRANT_NOT_YET_VALID"
SPEND_TOKENS = "SPEND_LIMIT_OUTPUT_TOKENS"
SPEND_INPUT = "SPEND_LIMIT_INPUT_BYTES"
SPEND_REQUEST = "SPEND_LIMIT_REQUEST_BYTES"
REQUEST_INCONSISTENT = "REQUEST_BYTES_INCONSISTENT"
PRINCIPAL_REQUIRED = "AUTHENTICATED_SESSION_REQUIRED"
IDENTITY_MISMATCH = "IDENTITY_DIFFERS_FROM_RESERVATION"
NOT_ENFORCED = ["monetary_limit_eur", "transport_overhead_bytes"]
SPEND_CALLS = "SPEND_LIMIT_CALLS_EXHAUSTED"
QUESTION_DENIED = "QUESTION_NOT_AUTHORIZED"
QUESTION_MAX_CHARS = 2000   # lo stesso troncamento applicato dall'Analyst prima dell'invio
REVOKED = "GRANT_REVOKED_OR_CHANGED"
ENDPOINT_DENIED = "ENDPOINT_NOT_AUTHORIZED"
NO_RESERVATION = "NO_VALID_RESERVATION"
ATTEMPT_LIMIT = "ATTEMPT_ALREADY_RECORDED"
PAYLOAD_MISMATCH = "PAYLOAD_DIFFERS_FROM_RESERVED"
KIND_RESERVE, KIND_ATTEMPT = "reserve", "attempt"
ATTEMPTS_PER_RESERVATION = 1
LOCK_TIMEOUT_S = 10.0


def report_digest(report: Any) -> str:
    """SHA-256 del contenuto autorizzato: stringa UTF-8 oppure JSON canonico per dict/list."""
    if isinstance(report, str):
        data = report.encode("utf-8")
    else:
        data = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def normalize_question(question: Any) -> str:
    """La domanda ESATTAMENTE come verrebbe trasmessa (stessa normalizzazione di analyze()): vuota se assente o solo spazi."""
    if question is None or not str(question).strip():
        return ""
    return str(question).strip()[:QUESTION_MAX_CHARS]


def question_digest(question: Any) -> str:
    return hashlib.sha256(normalize_question(question).encode("utf-8")).hexdigest()


def payload_digest(report: Any, question: Any = None) -> str:
    """Impronta dell'INTERO contenuto trasmesso (report + domanda normalizzata)."""
    blob = json.dumps({"report_sha256": report_digest(report), "question_sha256": question_digest(question)}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def input_size(report: Any, question: Any = None) -> int:
    """Byte dell'INTERO contenuto autorizzato: report + domanda normalizzata (Round N: prima contava solo il report)."""
    rb = len(report.encode("utf-8")) if isinstance(report, str) else len(json.dumps(report, sort_keys=True, ensure_ascii=True).encode("utf-8"))
    return rb + len(normalize_question(question).encode("utf-8"))


def _path() -> str | None:
    p = os.environ.get(GRANTS_ENV, "").strip()
    return p or None


def load_grants() -> list[dict]:
    p = _path()
    if not p:
        return []
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    items = data.get("grants") if isinstance(data, dict) else None
    out = []
    for g in items if isinstance(items, list) else []:
        if isinstance(g, dict) and all(k in g for k in _REQUIRED) and _well_typed(g):
            out.append(g)
    return out


def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def normalize_url(url: Any) -> str | None:
    """URL di destinazione normalizzato (https, porta 443, niente credenziali/query/frammento) oppure None."""
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or port not in (None, 443):
        return None
    return "https://%s%s" % (parts.hostname.lower(), parts.path.rstrip("/"))


def _well_typed(g: dict) -> bool:
    return (all(isinstance(g[k], str) and g[k] for k in ("grant_id", "subject", "report_sha256", "destination"))
            and normalize_url(g["destination_url"]) is not None
            and (urlsplit(g["destination_url"]).hostname or "").lower() == g["destination"].lower()
            and all(_is_int(g[k]) and g[k] > 0 for k in ("max_calls", "max_output_tokens", "max_input_bytes", "max_request_bytes"))
            and all(_is_int(g[k]) for k in ("not_before", "expires_at")) and g["expires_at"] > g["not_before"]
            and ("question_sha256" not in g or (isinstance(g["question_sha256"], str) and len(g["question_sha256"]) == 64)))


def grant_fingerprint(g: dict) -> str:
    """Impronta canonica della concessione: se cambia (o sparisce) tra riserva e invio, la riserva non e' piu' valida."""
    return hashlib.sha256(json.dumps(g, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _ledger_path() -> str | None:
    p = _path()
    return (p + ".ledger.jsonl") if p else None


def _records() -> list[dict]:
    lp = _ledger_path()
    if not lp or not os.path.exists(lp):
        return []
    out = []
    with open(lp, encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    return out


def _is_reserve(rec: dict) -> bool:
    return rec.get("kind", KIND_RESERVE) == KIND_RESERVE        # i record storici senza `kind` sono riserve


def calls_used(grant_id: str) -> int:
    """RISERVE consumate per questa concessione (non i tentativi di invio)."""
    return sum(1 for r in _records() if r.get("grant_id") == grant_id and _is_reserve(r))


def attempts_used(*, reservation_id: str | None = None, grant_id: str | None = None) -> int:
    """TENTATIVI di invio registrati (per riserva o per concessione): distinti dalle riserve."""
    return sum(1 for r in _records() if r.get("kind") == KIND_ATTEMPT
               and (reservation_id is None or r.get("reservation_id") == reservation_id)
               and (grant_id is None or r.get("grant_id") == grant_id))


def has_candidate(subject: str, destination: str, now: float | None = None) -> bool:
    """Controllo PRIMA di leggere il body: esiste almeno una concessione valida ora per questo soggetto e destinazione?"""
    t = int(time.time() if now is None else now)
    return any(g["subject"] == subject and g["destination"] == destination and g["not_before"] <= t < g["expires_at"] for g in load_grants())


def _select(grants, *, subject, report, destination, requested_max_tokens, question, t, used) -> tuple[dict | None, str]:
    digest = report_digest(report)
    cands = [g for g in grants if g["subject"] == subject and g["destination"] == destination and g["report_sha256"] == digest]
    if not cands:
        return None, NO_GRANT
    reason = NO_GRANT
    qd, q_empty = question_digest(question), not normalize_question(question)
    for g in cands:
        if "question_sha256" in g:
            if g["question_sha256"] != qd:
                reason = QUESTION_DENIED; continue
        elif not q_empty:
            reason = QUESTION_DENIED; continue
        if t < g["not_before"]:
            reason = NOT_YET; continue
        if t >= g["expires_at"]:
            reason = EXPIRED; continue
        if requested_max_tokens > g["max_output_tokens"]:
            reason = SPEND_TOKENS; continue
        if input_size(report, question) > g["max_input_bytes"]:       # report + domanda
            reason = SPEND_INPUT; continue
        if used(g["grant_id"]) >= g["max_calls"]:
            reason = SPEND_CALLS; continue
        return g, OK
    return None, reason


def verify(*, subject: str, report: Any, destination: str, requested_max_tokens: int, question: Any = None, now: float | None = None) -> tuple[dict | None, str]:
    """Ritorna (concessione, codice) SENZA riservare nulla (controllo di ammissibilita'). Nessun valore sensibile nel codice."""
    if not _path():
        return None, NO_STORE
    t = int(time.time() if now is None else now)
    return _select(load_grants(), subject=subject, report=report, destination=destination, requested_max_tokens=requested_max_tokens,
                   question=question, t=t, used=calls_used)


class _Lock(IdentityLock):
    """Lock del registro dei consumi: lo stesso `IdentityLock` della telemetria Trading (identita' del possessore, nessun recupero per eta')."""

    def __init__(self, ledger_path: str, timeout: float | None = None):
        super().__init__(Path(ledger_path + ".lock"), timeout=LOCK_TIMEOUT_S if timeout is None else timeout, label="analyst grants ledger")


def _append(lp: str, rec: dict) -> None:
    fd = os.open(lp, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(rec, sort_keys=True) + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Reservation:
    """Puntatore a una RISERVA scritta nel registro del server. Non e' una prova da solo: `begin_attempt` la riconferma nel registro."""
    reservation_id: str
    grant_id: str
    grant_sha256: str
    subject: str
    payload_sha256: str
    destination: str
    max_output_tokens: int
    max_input_bytes: int
    proof_id: str = ""


def _check_session(principal: Any) -> tuple[bool, str]:
    """Round O F02: l'identita' e' una SESSIONE verificata dal server, valida ADESSO. Nessun soggetto dichiarato."""
    if not isinstance(principal, AdmittedPrincipal) or principal.proof_kind != PROOF_SESSION:
        return False, PRINCIPAL_REQUIRED
    try:
        principal.check()
    except AdmissionDenied as exc:
        return False, "PRINCIPAL_" + exc.reason
    return True, OK


def reserve(*, principal: Any, report: Any, destination: str, requested_max_tokens: int, question: Any = None,
            now: float | None = None) -> tuple[Reservation | None, str]:
    """Passo 1. Sotto lock: rilegge le concessioni dal file (revoca/modifica effettive), verifica tutto e scrive la riserva.
    Il soggetto e' DERIVATO dalla sessione autenticata (`principal`), non passato dal chiamante."""
    ok, why = _check_session(principal)
    if not ok:
        return None, why
    subject = principal.subject_id
    lp = _ledger_path()
    if not lp:
        return None, NO_STORE
    with _Lock(lp):
        t = int(time.time() if now is None else now)
        g, code = _select(load_grants(), subject=subject, report=report, destination=destination, requested_max_tokens=requested_max_tokens,
                          question=question, t=t, used=calls_used)
        if g is None:
            return None, code
        res = Reservation(uuid.uuid4().hex, g["grant_id"], grant_fingerprint(g), subject, payload_digest(report, question), g["destination"],
                          g["max_output_tokens"], g["max_input_bytes"], principal.proof_id)
        _append(lp, {"kind": KIND_RESERVE, "reservation_id": res.reservation_id, "grant_id": res.grant_id, "grant_sha256": res.grant_sha256,
                     "subject": subject, "proof_id": principal.proof_id, "report_sha256": report_digest(report), "payload_sha256": res.payload_sha256, "at": t})
        return res, OK


def consume(grant: dict, *, subject: str, report: Any, question: Any = None, now: float | None = None) -> bool:
    """Compatibilita': riserva UNA chiamata per la concessione data, ma ri-leggendola sotto lock: se e' stata revocata o modificata
    dopo la `verify` (o non e' piu' valida/capiente) non si riserva nulla. Preferire `reserve()`."""
    return False                      # Round O F02: rimossa (accettava un soggetto dichiarato). Usare `reserve(principal=<sessione>)`.


def _only_this_grant(grant: dict) -> bool:
    fresh = [g for g in load_grants() if g["grant_id"] == grant.get("grant_id")]
    return len(fresh) == 1 and fresh[0] == grant


def begin_attempt(reservation: Any, *, principal: Any, report: Any, question: Any = None, max_tokens: int, transmitted_bytes: int,
                  request_bytes: int, endpoint_host: str, endpoint_url: str, now: float | None = None) -> tuple[bool, str]:
    """Passo 2: ULTIMO confine di invio. Ritorna (True, OK) e registra il tentativo solo se riserva, concessione, contenuto, destinazione e
    limiti sono ancora validi in questo istante. Nessuna riserva nel registro = nessun invio."""
    if not isinstance(reservation, Reservation):
        return False, NO_RESERVATION
    ok, why = _check_session(principal)                     # la sessione vale ANCORA al confine di invio (revocata/scaduta = nessun invio)
    if not ok:
        return False, why
    lp = _ledger_path()
    if not lp:
        return False, NO_STORE
    with _Lock(lp):
        t = int(time.time() if now is None else now)
        recs = _records()
        mine = next((r for r in recs if r.get("kind") == KIND_RESERVE and r.get("reservation_id") == reservation.reservation_id), None)
        if mine is None or (mine.get("grant_id"), mine.get("grant_sha256"), mine.get("subject"), mine.get("payload_sha256")) != \
                (reservation.grant_id, reservation.grant_sha256, reservation.subject, reservation.payload_sha256):
            return False, NO_RESERVATION
        if mine.get("subject") != principal.subject_id or mine.get("proof_id") != principal.proof_id:
            return False, IDENTITY_MISMATCH                 # chi invia non e' chi ha riservato (altra identita' o altra sessione)
        if sum(1 for r in recs if r.get("kind") == KIND_ATTEMPT and r.get("reservation_id") == reservation.reservation_id) >= ATTEMPTS_PER_RESERVATION:
            return False, ATTEMPT_LIMIT
        if payload_digest(report, question) != mine["payload_sha256"]:
            return False, PAYLOAD_MISMATCH
        fresh = [g for g in load_grants() if g["grant_id"] == reservation.grant_id]
        if len(fresh) != 1 or grant_fingerprint(fresh[0]) != mine["grant_sha256"]:
            return False, REVOKED
        g = fresh[0]
        if t < g["not_before"]:
            return False, NOT_YET
        if t >= g["expires_at"]:
            return False, EXPIRED
        if not isinstance(endpoint_host, str) or endpoint_host.lower() != g["destination"].lower():
            return False, ENDPOINT_DENIED
        eff = normalize_url(endpoint_url)
        if eff is None or eff != normalize_url(g["destination_url"]):
            return False, ENDPOINT_DENIED                   # destinazione COMPLETA: schema, host, porta e percorso, non solo l'host
        if sum(1 for r in recs if r.get("kind") == KIND_ATTEMPT and r.get("grant_id") == g["grant_id"]) >= g["max_calls"]:
            return False, SPEND_CALLS                       # mai piu' tentativi che chiamate concesse
        if not _is_int(max_tokens) or max_tokens > g["max_output_tokens"]:
            return False, SPEND_TOKENS
        if not _is_int(transmitted_bytes) or transmitted_bytes > g["max_input_bytes"]:
            return False, SPEND_INPUT
        if not _is_int(request_bytes) or request_bytes < transmitted_bytes:
            return False, REQUEST_INCONSISTENT              # il corpo serializzato contiene almeno il contenuto trasmesso
        if request_bytes > g["max_request_bytes"]:
            return False, SPEND_REQUEST
        _append(lp, {"kind": KIND_ATTEMPT, "reservation_id": reservation.reservation_id, "grant_id": g["grant_id"], "subject": reservation.subject,
                     "proof_id": principal.proof_id, "endpoint_host": endpoint_host.lower(), "endpoint_url": eff,
                     "transmitted_bytes": transmitted_bytes, "request_bytes": request_bytes, "max_tokens": max_tokens, "at": t,
                     "enforced": ["calls", "output_tokens", "input_bytes", "request_bytes", "validity", "destination_url", "identity"],
                     "not_enforced": NOT_ENFORCED})
        return True, OK
