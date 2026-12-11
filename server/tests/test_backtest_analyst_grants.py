"""F02 (VEGETA 24fbb850e7): il Backtest Analyst richiede una concessione verificata dal SERVER legata a soggetto, report,
destinazione, limite di spesa e validita'. I consensi nel body non bastano. Nessuna chiamata a provider (analyze e'
sostituita da un registratore; il modulo openai e' sostituito da uno che fallisce se invocato)."""
import asyncio
import json
import os
import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("NEXUS_DB_PATH", str(Path(__file__).parent / "_test_nexus.db"))
os.environ.setdefault("NEXUS_ADMIN_USER", "testuser")
os.environ.setdefault("NEXUS_ADMIN_PASSWORD", "testpass")
os.environ.setdefault("NEXUS_JWT_SECRET", "test-secret-not-used-in-prod")
os.environ.setdefault("NEXUS_COOKIE_SECURE", "false")
os.environ.pop("OPENAI_API_KEY", None)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from starlette.requests import Request  # noqa: E402

import app as nexus_app  # noqa: E402
from agents import analyst_grants as ag  # noqa: E402
from agents import backtest_analyst as ba  # noqa: E402

import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from admission_helper import analyst_principal as _AP  # noqa: E402  Round O F02: ammissione di sessione per utente

import sys as _s2, pathlib as _p2
_s2.path.insert(0, str(_p2.Path(__file__).resolve().parent))
from admission_helper import route_call as _RC  # noqa: E402

NOW = 1_800_000_000
REPORT = "PF 1.5, WR 40%, DD 8%, 120 trade"


def _grant(**kw):
    g = {"grant_id": "G1", "subject": "alice", "report_sha256": ag.report_digest(REPORT), "destination": ba.DESTINATION,
         "max_calls": 1, "max_output_tokens": 1500, "max_input_bytes": 4096, "destination_url": "https://api.openai.com/v1", "max_request_bytes": 50_000_000, "not_before": NOW - 100, "expires_at": NOW + 100}
    g.update(kw)
    return g


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    calls, provider = [], []

    def fake_analyze(report, question=None, max_tokens=0, authorize_transmission=False, authorize_spend=False, reservation=None, principal=None):
        calls.append({"report": report, "max_tokens": max_tokens, "tx": authorize_transmission, "spend": authorize_spend})
        calls[-1]["question"], calls[-1]["reservation"] = question, reservation
        return {"sintesi": "ok"}, None

    monkeypatch.setattr(ba, "analyze", fake_analyze)
    monkeypatch.setattr(ba, "OPENAI_API_KEY", "sk-test-not-real", raising=False)   # preflight del server: configurazione presente (nessuna chiamata reale)
    fake = types.ModuleType("openai")
    fake.OpenAI = lambda **k: provider.append(k) or (_ for _ in ()).throw(AssertionError("chiamata a provider"))
    monkeypatch.setitem(sys.modules, "openai", fake)
    monkeypatch.setattr(ag.time, "time", lambda: NOW)
    path = tmp_path / "grants.json"

    def write(grants):
        path.write_text(json.dumps({"grants": grants}), encoding="utf-8")
        monkeypatch.setenv(ag.GRANTS_ENV, str(path))

    return types.SimpleNamespace(calls=calls, provider=provider, write=write, path=path, mp=monkeypatch)


def _req(body, counter=None, headers=None):
    raw = json.dumps(body).encode("utf-8") if not isinstance(body, bytes) else body
    sent = {"done": False}
    counter = counter if counter is not None else {"n": 0}
    hdrs = {"x-nexus-confirm": "backtest-analysis", "content-type": "application/json"}
    hdrs.update(headers or {})

    async def receive():
        counter["n"] += 1
        if sent["done"]:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent["done"] = True
        return {"type": "http.request", "body": raw, "more_body": False}
    scope = {"type": "http", "method": "POST", "path": "/api/agents/backtest-analysis", "query_string": b"",
             "headers": [(k.lower().encode(), v.encode()) for k, v in hdrs.items()]}
    return Request(scope, receive), counter


def call(body, user="alice", counter=None):
    req, counter = _req(body, counter)
    try:
        out = _RC(nexus_app, req, user)
        return 200, out, counter
    except HTTPException as e:
        return e.status_code, e.detail, counter


# ---- positivi
def test_valid_grant_allows_exactly_the_authorized_report_and_marks_consumption(env):
    env.write([_grant()])
    st, out, _ = call({"report": REPORT, "max_tokens": 1000})
    assert st == 200 and out["ok"] is True
    assert len(env.calls) == 1
    res = env.calls[0].pop("reservation")                      # Round N: l'endpoint passa una RISERVA scritta dal server, non un digest
    assert isinstance(res, ag.Reservation) and res.payload_sha256 == ag.payload_digest(REPORT, None) and res.subject == "alice"
    assert env.calls == [{"report": REPORT, "max_tokens": 1000, "tx": True, "spend": True, "question": None}]
    assert ag.calls_used("G1") == 1 and env.provider == []


def test_body_flags_are_irrelevant_when_the_server_grant_exists(env):
    env.write([_grant()])
    st, _o, _c = call({"report": REPORT, "authorize_transmission": False, "authorize_spend": False})
    assert st == 200 and env.calls[0]["tx"] is True


def test_dict_report_digest_is_key_order_independent(env):
    rep = {"b": 2, "a": [1, 2]}
    env.write([_grant(report_sha256=ag.report_digest({"a": [1, 2], "b": 2}))])
    assert call({"report": rep})[0] == 200


# ---- negativi: nessuna concessione / identita'
def test_flags_in_body_do_not_substitute_for_a_server_grant(env):
    env.write([])
    st, detail, _ = call({"report": REPORT, "authorize_transmission": True, "authorize_spend": True})
    assert st == 403 and env.calls == [] and detail.startswith("Autorizzazione")


def test_no_grant_store_denied_before_reading_the_body(env):
    env.mp.delenv(ag.GRANTS_ENV, raising=False)
    st, _d, counter = call({"report": REPORT})
    assert st == 403 and counter["n"] == 0 and env.calls == []


def test_other_identity_denied_before_reading_the_body(env):
    env.write([_grant(subject="alice")])
    st, _d, counter = call({"report": REPORT}, user="mallory")
    assert st == 403 and counter["n"] == 0 and env.calls == [] and ag.calls_used("G1") == 0


def test_owner_with_grant_allowed_other_identity_denied_on_same_store(env):
    env.write([_grant(subject="alice")])
    assert call({"report": REPORT}, user="alice")[0] == 200
    assert call({"report": REPORT}, user="bob")[0] == 403


def test_other_report_denied_and_not_consumed(env):
    env.write([_grant()])
    st, detail, _ = call({"report": REPORT + " (modificato)"})
    assert st == 403 and ag.NO_GRANT in detail and env.calls == [] and ag.calls_used("G1") == 0


def test_other_destination_denied_before_reading_the_body(env):
    env.write([_grant(destination="api.example.invalid")])
    st, _d, counter = call({"report": REPORT})
    assert st == 403 and counter["n"] == 0 and env.calls == []


# ---- validita' temporale
def test_expired_grant_denied(env):
    env.write([_grant(not_before=NOW - 200, expires_at=NOW - 1)])
    st, _d, counter = call({"report": REPORT})
    assert st == 403 and counter["n"] == 0 and env.calls == []


def test_not_yet_valid_grant_denied(env):
    env.write([_grant(not_before=NOW + 1, expires_at=NOW + 100)])
    assert call({"report": REPORT})[0] == 403 and env.calls == []


def test_validity_bounds_are_half_open(env):
    env.write([_grant(not_before=NOW, expires_at=NOW + 10)])
    assert call({"report": REPORT})[0] == 200
    env.mp.setattr(ag.time, "time", lambda: NOW + 10)
    assert call({"report": REPORT})[0] == 403


# ---- limite di spesa
def test_output_token_limit_enforced_and_within_limit_allowed(env):
    env.write([_grant(max_output_tokens=800, max_calls=5)])
    st, detail, _ = call({"report": REPORT, "max_tokens": 1500})
    assert st == 403 and ag.SPEND_TOKENS in detail and env.calls == []
    assert call({"report": REPORT, "max_tokens": 800})[0] == 200


def test_input_size_limit_enforced(env):
    env.write([_grant(max_input_bytes=10)])
    st, detail, _ = call({"report": REPORT})
    assert st == 403 and ag.SPEND_INPUT in detail and env.calls == []


def test_call_limit_enforced_sequentially(env):
    env.write([_grant(max_calls=2)])
    assert [call({"report": REPORT})[0] for _ in range(3)] == [200, 200, 403]
    assert len(env.calls) == 2 and ag.calls_used("G1") == 2


def test_concurrent_consumption_never_exceeds_max_calls(env):
    env.write([_grant(max_calls=3)])
    g = ag.load_grants()[0]
    results = []
    barrier = threading.Barrier(12)

    def worker():
        barrier.wait()
        results.append((ag.reserve(principal=_AP("alice"), report=REPORT, destination=g["destination"], requested_max_tokens=0, now=NOW)[0] is not None))
    ts = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sum(results) == 3 and ag.calls_used("G1") == 3


# ---- fail-closed sul file
@pytest.mark.parametrize("content", ["", "not json", "[]", '{"grants": "x"}', '{"grants": [{"grant_id": "G1"}]}'])
def test_malformed_store_means_no_grants(env, content):
    env.path.write_text(content, encoding="utf-8")
    env.mp.setenv(ag.GRANTS_ENV, str(env.path))
    assert ag.load_grants() == [] and call({"report": REPORT})[0] == 403


@pytest.mark.parametrize("field,value", [("max_calls", True), ("max_calls", 0), ("max_output_tokens", -1), ("max_input_bytes", "100"),
                                         ("not_before", 1.5), ("subject", ""), ("expires_at", NOW - 500)])
def test_ill_typed_grant_is_ignored(env, field, value):
    env.write([_grant(**{field: value})])
    assert ag.load_grants() == [] and call({"report": REPORT})[0] == 403


def test_missing_store_file_means_no_grants(env):
    env.mp.setenv(ag.GRANTS_ENV, str(env.path.parent / "assente.json"))
    assert ag.load_grants() == [] and call({"report": REPORT})[0] == 403


# ---- invarianti preesistenti
def test_disabled_service_still_refuses_before_body_even_with_grant(env):
    env.write([_grant()])
    env.mp.delenv("NEXUS_BACKTEST_ANALYST_ENABLED")
    st, _d, counter = call({"report": REPORT})
    assert st == 403 and counter["n"] == 0 and env.calls == []


def test_empty_report_is_a_bad_request_not_a_consumption(env):
    env.write([_grant()])
    assert call({"report": "  "})[0] == 400 and ag.calls_used("G1") == 0


def test_provider_is_never_contacted_in_any_test_path(env):
    env.write([_grant()])
    call({"report": REPORT})
    assert env.provider == []
