"""Helper di test del Round O: ottiene un'AMMISSIONE autenticata REALE (task vero nella coda durevole, claim vero emesso da `claim_next`), non una
stringa. Il soggetto e' il proprietario scritto nel manifest (`jarvis:<NEXUS_ADMIN_USER>`), come farebbe il percorso HTTP autenticato."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis_v1 import principal_admission as pa  # noqa: E402

ALL_KINDS = ("vault", "skills", "legacy_index")


def make_task(queue, task_id="TASK_OWNER_ONE", created_by=None, **over):
    from jarvis_v1.operational_cycle import _manifest   # lazy: gli usi solo-sessione non caricano le dipendenze della coda
    m = _manifest({"task_id": task_id, "title": "t", "objective": "o", "fixture": "f.py", "mission_id": "M-1"})
    m["created_by"] = created_by if created_by is not None else "jarvis:%s" % pa.configured_owner_user()
    m.update(over)
    queue.submit_idempotent(m, idempotency_scope="round-o-test", idempotency_key=task_id)
    return task_id


def owner_admission(tmp_path, *, kinds=ALL_KINDS, alternative_paths=(), lease_seconds=900, task_id="TASK_OWNER_ONE", created_by=None, **over):
    """(AdmittedPrincipal, queue, task_id, claim_token)"""
    from orchestrator_v1.core.task_queue import TaskQueue
    q = TaskQueue(str(Path(tmp_path) / ("queue_%s.json" % task_id)))
    make_task(q, task_id, created_by, **over)
    rec = q.claim_next("test-executor", lease_seconds=lease_seconds)
    assert rec is not None and rec["task_id"] == task_id
    token = rec["dispatch_claim"]["token"]
    p = pa.admit_from_claim(q, task_id, token, kinds=kinds, alternative_paths=alternative_paths)
    return p, q, task_id, token


def module_admission(lease_seconds=7200):
    """Ammissione per un intero modulo di test (claim vero, coda vera in una cartella temporanea del processo)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="round_o_adm_")
    return owner_admission(d, lease_seconds=lease_seconds)[0]


_ANALYST_SESSIONS = {}


def session_principal(user="alice", *, jti=None, exp_in=10 ** 7, box=None):
    """Ammissione di SESSIONE per `user` (la funzione `decode` simula quella del server: firma gia' verificata a monte).
    `box` permette di revocare (`box["revoked"]=True`) o sostituire (`box["claims"]`) la sessione."""
    state = box if box is not None else {}
    state.setdefault("claims", {"sub": user, "jti": jti or "J-%s" % user, "exp": time.time() + exp_in})

    def decode(token):
        if state.get("revoked"):
            raise ValueError("revocata")
        return dict(state["claims"])
    return pa.admit_from_session("jwt-" + user, decode, kinds=["analyst"])


def analyst_principal(reservation=None, default="alice"):
    """Per i test dell'Analyst: la STESSA sessione per riserva e invio, ricavata dal soggetto della riserva, da un nome utente o `alice`."""
    user = reservation if isinstance(reservation, str) else (getattr(reservation, "subject", None) or default)
    if user not in _ANALYST_SESSIONS:
        _ANALYST_SESSIONS[user] = session_principal(user)
    return _ANALYST_SESSIONS[user]


def route_call(nexus_app, req, user, **extra):
    """Invoca la rotta dell'Analyst con una SESSIONE simulata per `user` (il decoder del server e' sostituito per la durata della chiamata)."""
    import asyncio
    orig = nexus_app._decode_session
    nexus_app._decode_session = lambda tok: {"sub": user, "jti": "J-%s" % user, "exp": time.time() + 10 ** 6}
    try:
        kw = dict(user=user, authorization="Bearer tok", nexus_session=None)
        kw.update(extra)
        return asyncio.run(nexus_app.agents_backtest_analysis(req, **kw))
    finally:
        nexus_app._decode_session = orig
