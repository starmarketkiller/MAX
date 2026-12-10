"""F04 (VEGETA 24fbb850e7): Lead Research limitato al solo owner autorizzato; due identita', accesso consentito e negato.
Nessuna architettura multi-tenant: lo store e' unico e l'accesso e' riservato. GET resta in sola lettura."""
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("NEXUS_DB_PATH", str(Path(__file__).parent / "_test_nexus.db"))
os.environ.setdefault("NEXUS_COOKIE_SECURE", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as nexus_app  # noqa: E402

OWNER = nexus_app.ADMIN_USER
INTRUDER = "mallory-" + OWNER
PATHS = [("get", "status"), ("post", "open"), ("post", "delivery"), ("post", "payment")]


def _as(identity):
    nexus_app.app.dependency_overrides[nexus_app.require_user] = lambda: identity
    nexus_app.app.dependency_overrides[nexus_app.require_mutation] = lambda: identity


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    nexus_app.app.dependency_overrides.pop(nexus_app.require_user, None)
    nexus_app.app.dependency_overrides.pop(nexus_app.require_mutation, None)


def _call(method, path, body=None):
    with TestClient(nexus_app.app) as c:
        url = "/api/revenue/lead-research/" + path
        return c.get(url) if method == "get" else c.post(url, json=body or {})


@pytest.mark.parametrize("method,path", PATHS)
def test_other_identity_is_denied_on_every_lead_research_route(method, path):
    _as(INTRUDER)
    r = _call(method, path)
    assert r.status_code == 403 and "riservato" in r.json()["detail"]


def test_denied_identity_cannot_change_the_store():
    store_file = Path(nexus_app.REVENUE_STORE.path)
    before = hashlib.sha256(store_file.read_bytes()).hexdigest() if store_file.exists() else None
    _as(INTRUDER)
    r = _call("post", "open", {"display_name": "X", "company": "Y", "source_url": "https://x.example"})
    assert r.status_code == 403
    after = hashlib.sha256(store_file.read_bytes()).hexdigest() if store_file.exists() else None
    assert before == after


def test_owner_is_allowed_and_get_is_read_only():
    _as(OWNER)
    store_file = Path(nexus_app.REVENUE_STORE.path)
    before = hashlib.sha256(store_file.read_bytes()).hexdigest() if store_file.exists() else None
    r = _call("get", "status")
    assert r.status_code == 200 and r.json().get("moves_money") is False
    after = hashlib.sha256(store_file.read_bytes()).hexdigest() if store_file.exists() else None
    assert before == after, "GET con effetti di scrittura"


def test_owner_reaches_the_handlers_for_mutations_validation_not_authorization():
    _as(OWNER)
    r = _call("post", "open", {"display_name": "Ada", "company": "Ada", "source_url": "senza-schema"})
    assert r.status_code == 422                     # superata l'autorizzazione, rifiutato dalla validazione di dominio


def test_explicit_extra_owner_is_honoured_and_only_via_operator_env(monkeypatch):
    _as("collaboratore")
    assert _call("get", "status").status_code == 403
    monkeypatch.setenv("NEXUS_LEAD_RESEARCH_OWNERS", "altro, collaboratore")
    assert _call("get", "status").status_code == 200
    _as(INTRUDER)
    assert _call("get", "status").status_code == 403


def test_unauthenticated_still_401_not_403():
    with TestClient(nexus_app.app) as fresh:
        assert fresh.get("/api/revenue/lead-research/status").status_code == 401
        assert fresh.post("/api/revenue/lead-research/open", json={}).status_code in (401, 403)


def test_owner_set_defaults_to_admin_only(monkeypatch):
    monkeypatch.delenv("NEXUS_LEAD_RESEARCH_OWNERS", raising=False)
    assert nexus_app._lead_research_owners() == {OWNER}
    monkeypatch.setenv("NEXUS_LEAD_RESEARCH_OWNERS", " , ")
    assert nexus_app._lead_research_owners() == {OWNER}
