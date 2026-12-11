"""Smoke test Backtest Analyst (OpenAI) — verifica configurazione e
comportamento controllato SENZA chiave API e senza esporre segreti.

Esecuzione (da server/):  python -m pytest tests/ -q
Non richiede OPENAI_API_KEY: testa proprio il percorso "chiave assente".
"""
import os
import sys
from pathlib import Path

# Il backend viene avviato da server/ (uvicorn app:app) — replichiamo.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# DB temporaneo e credenziali di test PRIMA di importare app.
os.environ.setdefault("NEXUS_DB_PATH", str(Path(__file__).parent / "_test_nexus.db"))
os.environ.setdefault("NEXUS_ADMIN_USER", "testuser")
os.environ.setdefault("NEXUS_ADMIN_PASSWORD", "testpass")
os.environ.setdefault("NEXUS_JWT_SECRET", "test-secret-not-used-in-prod")
os.environ.setdefault("NEXUS_COOKIE_SECURE", "false")
os.environ.pop("OPENAI_API_KEY", None)   # il test copre il caso chiave assente

from fastapi.testclient import TestClient  # noqa: E402

import app as nexus_app  # noqa: E402

import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from admission_helper import analyst_principal as _AP  # noqa: E402  Round O F02: ammissione di sessione per utente

import sys as _s2, pathlib as _p2
_s2.path.insert(0, str(_p2.Path(__file__).resolve().parent))
from admission_helper import route_call as _RC  # noqa: E402

client = TestClient(nexus_app.app)


def _login_headers():
    # MASTER-UNIFICATION-01: app.py fissa ADMIN_USER/ADMIN_PASSWORD all'import (default admin/admin). Se un modulo
    # precedente nello stesso processo (es. test_b03r_floor_http_status) ha importato `app` per primo, le credenziali
    # impostate qui con setdefault arrivano tardi e "testuser/testpass" fisse davano 401. Si usano quelle effettive.
    r = client.post("/api/auth/login", json={"username": nexus_app.ADMIN_USER,
                                             "password": nexus_app.ADMIN_PASSWORD})
    assert r.status_code == 200, f"login fallito: {r.status_code} {r.text}"
    token = r.json().get("token") or r.cookies.get("nexus_session")
    assert token, "nessun token dalla login"
    return {"Authorization": f"Bearer {token}"}


def test_startup_app_importabile():
    """L'app FastAPI si importa e monta le route degli agenti."""
    paths = {r.path for r in nexus_app.app.routes}
    assert "/api/agents/backtest-analysis" in paths
    assert "/api/agents/diagnostics" in paths


def test_diagnostics_richiede_auth():
    # Client fresco: quello condiviso conserva il cookie di sessione della login.
    with TestClient(nexus_app.app) as fresh:
        r = fresh.get("/api/agents/diagnostics")
    assert r.status_code == 401


def test_diagnostics_non_espone_segreti():
    r = client.get("/api/agents/diagnostics", headers=_login_headers())
    assert r.status_code == 200
    data = r.json()["backtest_analyst"]
    assert set(data) == {"enabled", "openai_configured", "openai_model", "sdk_available"}
    assert data["enabled"] is False                    # disabilitato di default
    assert data["openai_configured"] is False          # nessuna chiave nel test
    assert isinstance(data["openai_model"], str)
    # nessun valore che assomigli a una chiave nella risposta
    assert "sk-" not in r.text


CONFIRM = {"X-Nexus-Confirm": "backtest-analysis"}
AUTH = {"authorize_transmission": True, "authorize_spend": True}


def _hdr(extra=None):
    h = dict(_login_headers()); h.update(CONFIRM if extra is None else extra); return h


def _grant_for(monkeypatch, tmp_path, subject, report):
    """F02: concessione lato server (il consenso nel body non basta). Scritta dall'operatore, qui dal test."""
    import json as _json
    from agents import analyst_grants as _ag, backtest_analyst as _ba
    g = {"grant_id": "T1", "subject": subject, "report_sha256": _ag.report_digest(report), "destination": _ba.DESTINATION,
         "max_calls": 5, "max_output_tokens": 3000, "max_input_bytes": 262144, "destination_url": "https://api.openai.com/v1", "max_request_bytes": 50_000_000, "not_before": 0, "expires_at": 2 ** 40}
    path = tmp_path / "grants.json"
    path.write_text(_json.dumps({"grants": [g]}), encoding="utf-8")
    monkeypatch.setenv(_ag.GRANTS_ENV, str(path))


def test_analysis_senza_chiave_errore_controllato(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    _grant_for(monkeypatch, tmp_path, nexus_app.ADMIN_USER, "PF 1.5, WR 40%, DD 8%, 120 trade")
    r = client.post("/api/agents/backtest-analysis",
                    headers=_hdr(),
                    json={"report": "PF 1.5, WR 40%, DD 8%, 120 trade", **AUTH})
    assert r.status_code == 503
    assert "OPENAI_API_KEY" in r.json()["detail"]


def test_analysis_richiede_auth():
    with TestClient(nexus_app.app) as fresh:
        r = fresh.post("/api/agents/backtest-analysis", json={"report": "x"})
    assert r.status_code == 401


# --- MASTER-UNIFICATION-01: correzioni della revisione VEGETA -------------------------------------
def test_disabilitato_di_default_anche_con_chiave_e_autorizzazioni(monkeypatch):
    monkeypatch.delenv("NEXUS_BACKTEST_ANALYST_ENABLED", raising=False)
    monkeypatch.setattr("agents.backtest_analyst.OPENAI_API_KEY", "sk-test-not-real", raising=False)
    r = client.post("/api/agents/backtest-analysis", headers=_hdr(), json={"report": "x", **AUTH})
    assert r.status_code == 403 and "disabilitato" in r.json()["detail"]


def test_post_senza_header_di_conferma_rifiutato(monkeypatch):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    r = client.post("/api/agents/backtest-analysis", headers=_hdr({}), json={"report": "x", **AUTH})
    assert r.status_code == 403 and "conferma" in r.json()["detail"].lower()


def test_post_con_content_type_non_json_rifiutato(monkeypatch):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    h = _hdr(); h["Content-Type"] = "text/plain"
    r = client.post("/api/agents/backtest-analysis", headers=h, content='{"report":"x"}')
    assert r.status_code == 415


def test_post_troppo_grande_rifiutato(monkeypatch):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    r = client.post("/api/agents/backtest-analysis", headers=_hdr(), json={"report": "x" * (300 * 1024), **AUTH})
    assert r.status_code == 413


def test_trasmissione_e_spesa_vanno_autorizzate_esplicitamente(monkeypatch):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    for body in ({"report": "x"}, {"report": "x", "authorize_transmission": True},
                 {"report": "x", "authorize_spend": True}, {"report": "x", "authorize_transmission": "true", "authorize_spend": "true"}):
        r = client.post("/api/agents/backtest-analysis", headers=_hdr(), json=body)
        assert r.status_code == 403 and r.json()["detail"].startswith("Autorizzazione"), body


def test_nessuna_chiamata_esterna_senza_autorizzazione(monkeypatch):
    import sys, types
    called = []
    fake = types.ModuleType("openai"); fake.OpenAI = lambda **k: called.append(k) or (_ for _ in ()).throw(AssertionError("chiamata esterna"))
    monkeypatch.setitem(sys.modules, "openai", fake)
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    monkeypatch.setattr("agents.backtest_analyst.OPENAI_API_KEY", "sk-test-not-real", raising=False)
    r = client.post("/api/agents/backtest-analysis", headers=_hdr(), json={"report": "x"})
    assert r.status_code == 403 and called == []


def test_telemetria_non_viene_persistita(monkeypatch, tmp_path):
    """Evidenza: l'analisi restituisce la telemetria nella risposta e la stampa su stdout, ma NON scrive su DB ne' su file."""
    import sys, types, sqlite3
    from agents import backtest_analyst as ba
    class _Msg: content = '{"sintesi":"ok","punti_di_forza":[],"rischi":[],"anomalie":[],"raccomandazioni":[],"confidenza":50}'
    class _Resp:
        choices = [types.SimpleNamespace(message=_Msg())]; usage = types.SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    class _Client:
        def __init__(self, **k): self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=lambda **kw: _Resp()))
    fake = types.ModuleType("openai"); fake.OpenAI = _Client
    monkeypatch.setitem(sys.modules, "openai", fake)
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    monkeypatch.setattr(ba, "OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.chdir(tmp_path)
    db = os.environ["NEXUS_DB_PATH"]
    def _snapshot():
        con = sqlite3.connect(db); tabs = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
        out = {n: con.execute(f'select count(*) from "{n}"').fetchone()[0] for n in tabs}; con.close(); return out
    before = _snapshot()
    import json as _json, tempfile, time as _t
    from agents import analyst_grants as ag
    gd = tempfile.mkdtemp(prefix="nx_tel_grants_")                 # concessione e registro FUORI dalla cwd controllata dal test
    gp = os.path.join(gd, "g.json"); now = int(_t.time())
    open(gp, "w", encoding="utf-8").write(_json.dumps({"grants": [{"grant_id": "GT", "subject": "t", "report_sha256": ag.report_digest("PF 1.5"),
        "destination": ba.DESTINATION, "max_calls": 2, "max_output_tokens": 100000, "max_input_bytes": 100000, "destination_url": "https://api.openai.com/v1", "max_request_bytes": 50_000_000, "not_before": now - 10, "expires_at": now + 600}]}))
    monkeypatch.setenv(ag.GRANTS_ENV, gp)
    res, why = ag.reserve(principal=_AP("t"), report="PF 1.5", destination=ba.DESTINATION, requested_max_tokens=0)
    assert res is not None, why
    out, err = ba.analyze("PF 1.5", authorize_transmission=True, authorize_spend=True, reservation=res, principal=_AP(res))
    assert err is None and out["telemetry"]["input_tokens"] == 10
    assert _snapshot() == before                 # nessuna riga scritta
    assert list(tmp_path.iterdir()) == []        # nessun file scritto nella cwd


# --- VEGETA 26140134cf: protezione PRIMA della lettura del body -------------------------------------------------
def _direct_request(chunks, counter, headers=None):
    from starlette.requests import Request
    it = iter(chunks)
    hdrs = {"x-nexus-confirm": "backtest-analysis", "content-type": "application/json"}
    hdrs.update(headers or {})

    async def receive():
        counter["n"] += 1
        try:
            return {"type": "http.request", "body": next(it), "more_body": True}
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}
    scope = {"type": "http", "method": "POST", "path": "/api/agents/backtest-analysis", "query_string": b"",
             "headers": [(k.lower().encode(), v.encode()) for k, v in hdrs.items()]}
    return Request(scope, receive)


def _call(request):
    import asyncio
    from fastapi import HTTPException
    try:
        _RC(nexus_app, request, "testuser")
    except HTTPException as e:
        return e.status_code
    return 200


def test_disabilitato_non_legge_il_corpo(monkeypatch):
    monkeypatch.delenv("NEXUS_BACKTEST_ANALYST_ENABLED", raising=False)
    counter = {"n": 0}
    assert _call(_direct_request([b"x" * 1024] * 50, counter)) == 403
    assert counter["n"] == 0, "il corpo e' stato letto nonostante l'analyst fosse disabilitato"


def test_corpo_senza_content_length_viene_interrotto_al_limite(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    _grant_for(monkeypatch, tmp_path, "testuser", "x")
    counter = {"n": 0}
    chunks = [b"x" * 65536] * 200     # 12,5 MiB senza Content-Length (chunked)
    assert _call(_direct_request(chunks, counter)) == 413
    assert counter["n"] <= 8, "il server ha continuato a leggere oltre il limite: %d letture" % counter["n"]


def test_corpo_valido_entro_il_limite_viene_letto_per_intero(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_BACKTEST_ANALYST_ENABLED", "1")
    _grant_for(monkeypatch, tmp_path, "testuser", "x")
    counter = {"n": 0}
    status = _call(_direct_request([b'{"report": "r", ', b'"question": "q"}'], counter))
    assert status in (400, 403, 503, 502)       # niente chiave/autorizzazioni: errore controllato, non 413
    assert status != 413 and counter["n"] >= 2
