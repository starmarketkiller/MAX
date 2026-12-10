"""analyst_grants.py - autorizzazione verificata dal SERVER per il Backtest Analyst (F02, VEGETA 24fbb850e7).

I consensi dichiarati nel body (`authorize_*`) non sono una prova: chiunque abbia un token puo' scriverli. La
trasmissione del report a un servizio esterno a pagamento richiede una CONCESSIONE (grant) scritta dall'operatore in un
file sul server (NEXUS_BACKTEST_ANALYST_GRANTS), fuori dal body e fuori dal repo. Una concessione lega:
  * soggetto   - l'identita' autenticata (username) che puo' usarla;
  * report     - lo SHA-256 del report autorizzato (nessun altro contenuto);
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
import time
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


def report_digest(report: Any) -> str:
    """SHA-256 del contenuto autorizzato: stringa UTF-8 oppure JSON canonico per dict/list."""
    if isinstance(report, str):
        data = report.encode("utf-8")
    else:
        data = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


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
            and all(_is_int(g[k]) for k in ("not_before", "expires_at")) and g["expires_at"] > g["not_before"])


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


def verify(*, subject: str, report: Any, destination: str, requested_max_tokens: int, now: float | None = None) -> tuple[dict | None, str]:
    """Ritorna (concessione, codice). Nessun valore sensibile nel codice."""
    if not _path():
        return None, NO_STORE
    t = int(time.time() if now is None else now)
    digest = report_digest(report)
    cands = [g for g in load_grants() if g["subject"] == subject and g["destination"] == destination and g["report_sha256"] == digest]
    if not cands:
        return None, NO_GRANT
    reason = NO_GRANT
    for g in cands:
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


class _Lock:
    def __init__(self, path: str, timeout: float = 10.0, stale: float = 30.0):
        self.p, self.timeout, self.stale = path + ".lock", timeout, stale

    def __enter__(self):
        start = time.time()
        while True:
            try:
                os.mkdir(self.p)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.p) > self.stale:
                        os.rmdir(self.p)
                        continue
                except OSError:
                    pass
                if time.time() - start > self.timeout:
                    raise TimeoutError("lock del registro delle concessioni non acquisito")
                time.sleep(0.01)
            except PermissionError:      # Windows: directory in cancellazione
                time.sleep(0.01)

    def __exit__(self, *a):
        try:
            os.rmdir(self.p)
        except OSError:
            pass


def consume(grant: dict, *, subject: str, report: Any, now: float | None = None) -> bool:
    """Riserva UNA chiamata in modo atomico (ri-verifica sotto lock). False se il limite e' gia' stato raggiunto."""
    lp = _ledger_path()
    if not lp:
        return False
    with _Lock(lp):
        if calls_used(grant["grant_id"]) >= grant["max_calls"]:
            return False
        rec = {"grant_id": grant["grant_id"], "subject": subject, "report_sha256": report_digest(report),
               "at": int(time.time() if now is None else now)}
        fd = os.open(lp, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(rec, sort_keys=True) + "\n").encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
    return True
