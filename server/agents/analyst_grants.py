"""analyst_grants.py - autorizzazione verificata dal SERVER per il Backtest Analyst (F02, VEGETA 24fbb850e7).

I consensi dichiarati nel body (`authorize_*`) non sono una prova: chiunque abbia un token puo' scriverli. La
trasmissione del report a un servizio esterno a pagamento richiede una CONCESSIONE (grant) scritta dall'operatore in un
file sul server (NEXUS_BACKTEST_ANALYST_GRANTS), fuori dal body e fuori dal repo. Una concessione lega:
  * soggetto   - l'identita' autenticata (username) che puo' usarla;
  * report     - lo SHA-256 del report autorizzato;
  * domanda    - (Round M) la `question` e' parte del contenuto TRASMESSO: senza `question_sha256` nella concessione nessuna
                 domanda puo' essere inoltrata; con `question_sha256` solo quella domanda esatta (dopo normalizzazione);
  * destinazione - il servizio esterno (es. "api.openai.com");
  * limite di spesa - max_calls, max_output_tokens, max_input_bytes (limite deterministico, non un prezzo);
  * validita'  - not_before / expires_at (epoch, secondi).
Fail-closed: file assente, illeggibile o malformato = nessuna concessione. Nessuna chiamata a provider qui.
Il consumo e' registrato in un registro append-only affiancato (`<file>.ledger.jsonl`), serializzato da un lock su directory,
cosi' due richieste concorrenti non superano max_calls.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

GRANTS_ENV = "NEXUS_BACKTEST_ANALYST_GRANTS"
_REQUIRED = ("grant_id", "subject", "report_sha256", "destination", "max_calls", "max_output_tokens", "max_input_bytes", "not_before", "expires_at")

OK = "OK"
NO_STORE = "NO_GRANT_STORE"
NO_GRANT = "NO_MATCHING_GRANT"
EXPIRED = "GRANT_EXPIRED"
NOT_YET = "GRANT_NOT_YET_VALID"
SPEND_TOKENS = "SPEND_LIMIT_OUTPUT_TOKENS"
SPEND_INPUT = "SPEND_LIMIT_INPUT_BYTES"
SPEND_CALLS = "SPEND_LIMIT_CALLS_EXHAUSTED"
QUESTION_DENIED = "QUESTION_NOT_AUTHORIZED"
QUESTION_MAX_CHARS = 2000   # lo stesso troncamento applicato dall'Analyst prima dell'invio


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
    """Impronta dell'INTERO contenuto trasmesso (report + domanda normalizzata). Legata al registro e riverificata da analyze()."""
    blob = json.dumps({"report_sha256": report_digest(report), "question_sha256": question_digest(question)}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def input_size(report: Any) -> int:
    return len(report.encode("utf-8")) if isinstance(report, str) else len(json.dumps(report, sort_keys=True, ensure_ascii=True).encode("utf-8"))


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


def _well_typed(g: dict) -> bool:
    return (all(isinstance(g[k], str) and g[k] for k in ("grant_id", "subject", "report_sha256", "destination"))
            and all(_is_int(g[k]) and g[k] > 0 for k in ("max_calls", "max_output_tokens", "max_input_bytes"))
            and all(_is_int(g[k]) for k in ("not_before", "expires_at")) and g["expires_at"] > g["not_before"]
            and ("question_sha256" not in g or (isinstance(g["question_sha256"], str) and len(g["question_sha256"]) == 64)))


def _ledger_path() -> str | None:
    p = _path()
    return (p + ".ledger.jsonl") if p else None


def calls_used(grant_id: str) -> int:
    lp = _ledger_path()
    if not lp or not os.path.exists(lp):
        return 0
    n = 0
    with open(lp, encoding="utf-8") as fh:
        for line in fh:
            try:
                if json.loads(line).get("grant_id") == grant_id:
                    n += 1
            except ValueError:
                continue
    return n


def has_candidate(subject: str, destination: str, now: float | None = None) -> bool:
    """Controllo PRIMA di leggere il body: esiste almeno una concessione valida ora per questo soggetto e destinazione?"""
    t = int(time.time() if now is None else now)
    return any(g["subject"] == subject and g["destination"] == destination and g["not_before"] <= t < g["expires_at"] for g in load_grants())


def verify(*, subject: str, report: Any, destination: str, requested_max_tokens: int, question: Any = None, now: float | None = None) -> tuple[dict | None, str]:
    """Ritorna (concessione, codice). Nessun valore sensibile nel codice."""
    if not _path():
        return None, NO_STORE
    t = int(time.time() if now is None else now)
    digest = report_digest(report)
    cands = [g for g in load_grants() if g["subject"] == subject and g["destination"] == destination and g["report_sha256"] == digest]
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
        if input_size(report) > g["max_input_bytes"]:
            reason = SPEND_INPUT; continue
        if calls_used(g["grant_id"]) >= g["max_calls"]:
            reason = SPEND_CALLS; continue
        return g, OK
    return None, reason


LOCK_TIMEOUT_S = 10.0
_THREAD_LOCKS: dict = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: str):
    """I thread dello STESSO processo si serializzano prima del lockfile (come nel supervisor): cosi' un lock con il PID di questo
    processo che nessun thread sta tenendo e' davvero un residuo, e non il lock di un altro thread appena acquisito."""
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(os.path.abspath(path), threading.RLock())


class _Lock:
    """Lock del registro dei consumi legato all'IDENTITA' del possessore (Round M, stesso principio di F10 per la telemetria Trading).

    Prima: directory `.lock` rimossa dopo 30 s di ANZIANITA' senza guardare chi la teneva. Un possessore vivo ma lento (o un orologio
    spostato) perdeva il lock e due richieste concorrenti superavano `max_calls` (riprodotto: 5 prove su 40 con orologio avanti, 4 consumi con
    max_calls=3). Ora: il lockfile nasce GIA' completo di identita' (pid, creazione del processo, token) tramite os.link da un temporaneo,
    un possessore vivo non si rimuove mai, un orfano o un PID riusato si recupera (un solo recuperatore, token riverificato) e il rilascio
    cancella solo il proprio lock. Liveness e recupero sono quelli del lease/supervisor esistenti: nessun secondo sistema."""

    def __init__(self, path: str, timeout: float | None = None):
        self.p, self.timeout = path + ".lock", LOCK_TIMEOUT_S if timeout is None else timeout
        self.token = uuid.uuid4().hex

    def _create_with_identity(self) -> bool:
        from trading_v1 import supervisor as sv
        pid, ctime = sv._self_identity()
        tmp = "%s.%d.%s.tmp" % (self.p, pid, self.token)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"pid": pid, "pid_ctime": ctime, "token": self.token, "created_at": time.time()}, fh)
        try:
            os.link(tmp, self.p)                      # atomico: fallisce se il lock esiste, e quando esiste e' gia' completo
            return True
        except (FileExistsError, PermissionError):    # Windows: PermissionError mentre il file e' in cancellazione
            return False
        finally:
            sv._unlink_retry(Path(tmp))

    def __enter__(self):
        from trading_v1 import supervisor as sv
        self._tl = _thread_lock(self.p)
        self._tl.acquire()
        try:
            return self._acquire_file(sv)
        except BaseException:
            self._tl.release()
            raise

    def _acquire_file(self, sv):
        lock = Path(self.p)
        if lock.is_dir():                              # residuo del formato precedente (directory): si toglie solo se vecchio e vuoto
            try:
                if time.time() - lock.stat().st_mtime > 30.0:
                    lock.rmdir()
            except OSError:
                pass
        deadline = time.monotonic() + self.timeout
        while not self._create_with_identity():
            if sv._recover_if_orphan(lock):
                continue
            if time.monotonic() > deadline:
                raise TimeoutError("lock del registro delle concessioni non acquisito")
            time.sleep(0.01)
        sv._HELD.add(str(lock))
        return self

    def __exit__(self, *a):
        from trading_v1 import supervisor as sv
        try:
            sv._HELD.discard(str(Path(self.p)))
            mine = sv._holder(Path(self.p))
            if mine is not None and mine["token"] == self.token:
                sv._unlink_retry(Path(self.p))
        finally:
            self._tl.release()


def consume(grant: dict, *, subject: str, report: Any, question: Any = None, now: float | None = None) -> bool:
    """Riserva UNA chiamata in modo atomico (ri-verifica sotto lock). False se il limite e' gia' stato raggiunto."""
    lp = _ledger_path()
    if not lp:
        return False
    with _Lock(lp):
        if calls_used(grant["grant_id"]) >= grant["max_calls"]:
            return False
        rec = {"grant_id": grant["grant_id"], "subject": subject, "report_sha256": report_digest(report),
               "payload_sha256": payload_digest(report, question), "at": int(time.time() if now is None else now)}
        fd = os.open(lp, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(rec, sort_keys=True) + "\n").encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
    return True
