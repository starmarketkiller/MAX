"""Round O F02 - confine effettivo dell'Analyst legato all'identita' AUTENTICATA, alla destinazione COMPLETA e ai byte della richiesta serializzata.
Nessuna chiamata a provider: `openai` e' un finto che registra (fixture `env`). L'Analyst resta disabilitato di default; qui e' abilitato solo nel test."""
import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from admission_helper import analyst_principal as _AP  # noqa: E402
from admission_helper import route_call as _RC  # noqa: E402
from admission_helper import session_principal  # noqa: E402
from test_backtest_analyst_round_m import NOW, Q, REPORT, _grant, _req, ag, ba, env  # noqa: E402,F401
from test_round_n_f02 import _analyze, _reserve  # noqa: E402

import app as nexus_app  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402


def _attempts():
    return [r for r in ag._records() if r.get("kind") == ag.KIND_ATTEMPT]


def _reserves():
    return [r for r in ag._records() if r.get("kind") == ag.KIND_RESERVE]


# ------------------------------------------------------------------ identita': nessun soggetto dichiarato
@pytest.mark.parametrize("bad", [None, "alice", {"subject": "alice"}, object(), 7])
def test_reserve_requires_an_authenticated_session_not_a_declared_subject(env, bad):
    env.write([_grant()])
    res, why = ag.reserve(principal=bad, report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
    assert res is None and why == ag.PRINCIPAL_REQUIRED and _reserves() == []


def test_a_task_claim_admission_is_not_a_session_and_cannot_reserve(env, tmp_path):
    from admission_helper import owner_admission
    env.write([_grant(subject="admin")])
    claim, *_ = owner_admission(tmp_path, lease_seconds=10 ** 9)     # la fixture porta l'orologio nel futuro: il claim deve restare valido
    res, why = ag.reserve(principal=claim, report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
    assert res is None and why == ag.PRINCIPAL_REQUIRED


def test_the_subject_is_derived_from_the_session_so_another_identity_cannot_use_the_grant(env):
    env.write([_grant()])                                                           # concessione di alice
    res, why = ag.reserve(principal=session_principal("mallory"), report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
    assert res is None and why == ag.NO_GRANT and _reserves() == []


def test_the_sender_must_be_the_identity_that_reserved(env):
    env.write([_grant()])
    res = _reserve()
    for who, expected in ((session_principal("mallory"), ag.IDENTITY_MISMATCH),
                          (session_principal("alice", jti="ALTRA-SESSIONE"), ag.IDENTITY_MISMATCH)):     # altro utente, o stessa persona con un'altra sessione
        out, err = _analyze(res, principal=who) if False else ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res, principal=who)
        assert out is None and expected in err and env.built == [] and _attempts() == []


def test_a_revoked_or_expired_session_is_refused_at_the_last_boundary(env):
    env.write([_grant()])
    box = {}
    p = session_principal("alice", box=box)
    res, why = ag.reserve(principal=p, report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
    assert res is not None, why
    box["revoked"] = True                                                           # logout / revoca dopo la riserva
    out, err = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res, principal=p)
    assert out is None and "PRINCIPAL_SESSION_INVALID_OR_REVOKED" in err and env.built == [] and _attempts() == []
    p2 = session_principal("alice", jti="J2", exp_in=1000)
    res2, _ = ag.reserve(principal=p2, report=REPORT, destination=ba.DESTINATION, requested_max_tokens=800)
    env.mp.setattr(ag.time, "time", lambda: NOW + 5000)                             # la sessione scade fra la riserva e l'invio
    ok, code = ag.begin_attempt(res2, principal=p2, report=REPORT, max_tokens=800, transmitted_bytes=10, request_bytes=900,
                                endpoint_host=ba.DESTINATION, endpoint_url="https://api.openai.com/v1")
    assert not ok and code == "PRINCIPAL_ADMISSION_EXPIRED"


def test_analyze_without_a_principal_sends_nothing(env):
    env.write([_grant()])
    res = _reserve()
    out, err = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res)
    assert out is None and ag.PRINCIPAL_REQUIRED in err and env.built == [] and _attempts() == []


# ------------------------------------------------------------------ destinazione completa
@pytest.mark.parametrize("url", ["https://api.openai.com/v2", "https://api.openai.com/", "https://api.openai.com:8443/v1", "http://api.openai.com/v1",
                                 "https://user:pw@api.openai.com/v1", "https://api.openai.com/v1?x=1", "https://api.openai.com.evil.example/v1", "", None])
def test_endpoint_url_must_match_the_granted_destination_completely(env, url):
    env.write([_grant()])
    res = _reserve()
    ok, code = ag.begin_attempt(res, principal=_AP(res), report=REPORT, max_tokens=800, transmitted_bytes=len(REPORT), request_bytes=len(REPORT) + 800,
                                endpoint_host=ba.DESTINATION, endpoint_url=url)
    assert not ok and code == ag.ENDPOINT_DENIED and _attempts() == []


def test_the_exact_granted_url_is_allowed_and_recorded(env):
    env.write([_grant()])
    res = _reserve()
    ok, code = ag.begin_attempt(res, principal=_AP(res), report=REPORT, max_tokens=800, transmitted_bytes=len(REPORT), request_bytes=len(REPORT) + 800,
                                endpoint_host=ba.DESTINATION, endpoint_url="https://API.openai.com/v1/")
    assert ok and code == ag.OK and _attempts()[-1]["endpoint_url"] == "https://api.openai.com/v1"


@pytest.mark.parametrize("bad", [{"destination_url": "https://other.example/v1"}, {"destination_url": "http://api.openai.com/v1"},
                                 {"destination_url": "https://u:p@api.openai.com/v1"}, {"destination_url": 5}, {"max_request_bytes": 0},
                                 {"max_request_bytes": True}, {"max_request_bytes": "1000"}])
def test_a_grant_without_a_coherent_complete_destination_or_request_limit_is_not_loaded(env, bad):
    env.write([_grant(**bad)])
    assert ag.load_grants() == []
    g = _grant()
    g.pop("destination_url")
    env.write([g])
    assert ag.load_grants() == []                                                    # i campi nuovi sono obbligatori: nessuna concessione "vecchia" resta valida


# ------------------------------------------------------------------ byte: contenuto, corpo serializzato, limiti non applicabili
def test_request_bytes_are_bounded_separately_from_the_content_bytes(env):
    env.write([_grant(max_request_bytes=1200)])
    res = _reserve()
    kw = dict(principal=_AP(res), report=REPORT, max_tokens=800, transmitted_bytes=len(REPORT), endpoint_host=ba.DESTINATION,
              endpoint_url="https://api.openai.com/v1")
    ok, code = ag.begin_attempt(res, request_bytes=1201, **kw)
    assert not ok and code == ag.SPEND_REQUEST
    ok, code = ag.begin_attempt(res, request_bytes=len(REPORT) - 1, **kw)
    assert not ok and code == ag.REQUEST_INCONSISTENT                                # il corpo serializzato contiene almeno il contenuto
    ok, code = ag.begin_attempt(res, request_bytes="1000", **kw)
    assert not ok and code == ag.REQUEST_INCONSISTENT
    ok, code = ag.begin_attempt(res, request_bytes=1200, **kw)
    assert ok and code == ag.OK


def test_the_real_serialized_request_exceeds_the_content_and_is_what_the_limit_checks(env):
    """Il corpo che l'Analyst invia include prompt di sistema, delimitatori e parametri: un limite sul solo contenuto non lo coprirebbe."""
    env.write([_grant(max_request_bytes=300)])                                       # molto sotto il corpo reale
    res = _reserve()
    out, err = _analyze(res, principal=_AP(res)) if False else ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res, principal=_AP(res))
    assert out is None and ag.SPEND_REQUEST in err and env.built == [] and _attempts() == []
    env.write([_grant(max_request_bytes=50_000)])
    res = _reserve()
    out, err = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res, principal=_AP(res))
    assert err is None, err
    a = _attempts()[-1]
    assert a["request_bytes"] > a["transmitted_bytes"] >= len(REPORT)
    sent = json.dumps(env.created[-1]).encode("utf-8") if env.created else b""
    assert a["request_bytes"] > len(REPORT)


def test_the_ledger_declares_what_is_not_enforced_and_has_no_euro_field(env):
    env.write([_grant()])
    res = _reserve()
    out, err = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res, principal=_AP(res))
    assert err is None, err
    a = _attempts()[-1]
    assert "monetary_limit_eur" in a["not_enforced"] and "transport_overhead_bytes" in a["not_enforced"]
    assert {"calls", "output_tokens", "input_bytes", "request_bytes", "destination_url", "identity"} <= set(a["enforced"])
    assert not [k for k in a if "eur" in k.lower() or "cost" in k.lower() or "price" in k.lower()]
    assert "token" not in json.dumps(a).lower().replace("max_tokens", "").replace("output_tokens", "")


# ------------------------------------------------------------------ tentativi
def test_attempts_never_exceed_reservations_or_granted_calls(env):
    env.write([_grant(max_calls=2)])
    res = _reserve()
    ok, _ = ag.begin_attempt(res, principal=_AP(res), report=REPORT, max_tokens=800, transmitted_bytes=len(REPORT), request_bytes=len(REPORT) + 700,
                             endpoint_host=ba.DESTINATION, endpoint_url="https://api.openai.com/v1")
    assert ok
    ok, code = ag.begin_attempt(res, principal=_AP(res), report=REPORT, max_tokens=800, transmitted_bytes=len(REPORT), request_bytes=len(REPORT) + 700,
                                endpoint_host=ba.DESTINATION, endpoint_url="https://api.openai.com/v1")
    assert not ok and code == ag.ATTEMPT_LIMIT                                      # un tentativo per riserva
    assert len(_attempts()) == 1 and len(_reserves()) == 1


def test_a_failed_send_still_consumes_the_attempt_and_a_new_send_needs_a_new_reservation(env):
    env.write([_grant(max_calls=2)])
    res = _reserve()
    env.mp.setattr(ba, "OPENAI_API_KEY", "sk-test-not-real", raising=False)
    first, err1 = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res, principal=_AP(res))
    second, err2 = ba.analyze(REPORT, authorize_transmission=True, authorize_spend=True, reservation=res, principal=_AP(res))
    assert second is None and ag.ATTEMPT_LIMIT in err2 and len(_attempts()) == 1


# ------------------------------------------------------------------ rotta HTTP: sessione, non etichetta
def _post(user="alice", **kw):
    req = _req({"report": REPORT, "max_tokens": 800})
    try:
        return 200, asyncio.run(nexus_app.agents_backtest_analysis(req, user=user, **kw))
    except nexus_app.HTTPException as e:
        return e.status_code, e.detail


def test_route_without_a_session_is_refused_before_any_reservation(env):
    env.write([_grant()])
    st, detail = _post(authorization=None, nexus_session=None)
    assert st == 403 and _reserves() == [] and env.built == []


def test_route_with_an_invalid_or_revoked_session_is_refused(env):
    env.write([_grant()])
    orig = nexus_app._decode_session

    def bad(token):
        raise nexus_app.HTTPException(status_code=401, detail="session revoked")
    nexus_app._decode_session = bad
    try:
        st, detail = _post(authorization="Bearer x", nexus_session=None)
    finally:
        nexus_app._decode_session = orig
    assert st == 403 and "SESSION_INVALID_OR_REVOKED" in str(detail) and _reserves() == []


def test_route_refuses_when_the_declared_user_differs_from_the_session_subject(env):
    env.write([_grant()])
    orig = nexus_app._decode_session
    nexus_app._decode_session = lambda tok: {"sub": "mallory", "jti": "J", "exp": time.time() + 99}
    try:
        st, detail = _post(user="alice", authorization="Bearer x", nexus_session=None)
    finally:
        nexus_app._decode_session = orig
    assert st == 403 and "IDENTITY_MISMATCH" in str(detail) and _reserves() == []


def test_route_refuses_a_research_actor_without_a_session(env):
    env.write([_grant()])
    req = _req({"report": REPORT, "max_tokens": 800})
    req.state.research_actor = {"owner": "alice", "role": "RESEARCH_WRITER"}
    with pytest.raises(nexus_app.HTTPException) as e:
        asyncio.run(nexus_app.agents_backtest_analysis(req, user="alice", authorization=None, nexus_session=None))
    assert e.value.status_code == 403 and _reserves() == []


def test_route_with_a_valid_session_and_grant_reserves_and_sends_through_the_fake_client(env):
    env.write([_grant()])
    req = _req({"report": REPORT, "max_tokens": 800})
    out = _RC(nexus_app, req, "alice")
    assert out["ok"] is True and len(_reserves()) == 1 and len(_attempts()) == 1
    assert _attempts()[-1]["subject"] == "alice" and _reserves()[-1]["proof_id"] == _attempts()[-1]["proof_id"]


def test_the_analyst_stays_disabled_by_default_and_no_grant_means_no_service(env, monkeypatch):
    monkeypatch.delenv("NEXUS_BACKTEST_ANALYST_ENABLED", raising=False)
    assert ba.is_enabled() is False
    env.write([_grant()])
    monkeypatch.delenv("NEXUS_BACKTEST_ANALYST_ENABLED", raising=False)
    st, detail = _post(authorization="Bearer x", nexus_session=None)
    assert st == 403 and _reserves() == []


def test_extra_reservations_in_a_tampered_ledger_still_cannot_exceed_the_granted_calls(env):
    """Difesa in profondita': anche se il registro contenesse riserve in eccesso (scritto da un processo con accesso al file), i TENTATIVI
    per concessione non superano `max_calls`."""
    env.write([_grant(max_calls=2)])
    r1, r2 = _reserve(), _reserve()
    g = ag.load_grants()[0]
    forged = ag.Reservation("f" * 32, "G1", ag.grant_fingerprint(g), "alice", ag.payload_digest(REPORT, None), ba.DESTINATION, 1500, 4096, _AP("alice").proof_id)
    ag._append(ag._ledger_path(), {"kind": ag.KIND_RESERVE, "reservation_id": forged.reservation_id, "grant_id": "G1", "grant_sha256": forged.grant_sha256,
                                   "subject": "alice", "proof_id": forged.proof_id, "report_sha256": ag.report_digest(REPORT),
                                   "payload_sha256": forged.payload_sha256, "at": NOW})
    kw = dict(principal=_AP("alice"), report=REPORT, max_tokens=800, transmitted_bytes=len(REPORT), request_bytes=len(REPORT) + 700,
              endpoint_host=ba.DESTINATION, endpoint_url="https://api.openai.com/v1")
    assert ag.begin_attempt(r1, **kw)[0] and ag.begin_attempt(r2, **kw)[0]
    ok, code = ag.begin_attempt(forged, **kw)
    assert not ok and code == ag.SPEND_CALLS and len(_attempts()) == 2
