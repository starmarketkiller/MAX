"""Isolated HTTP statuses for the floor launch endpoint.

202 valid idempotent replay, 403 broker block, 409 real idempotency
conflict, 500 unexpected failure. No dispatcher, no broker, no network.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app as backend
from jarvis_v1.authenticated_scope import EndpointRateLimiter
from jarvis_v1.service import JarvisService


def _context():
    return {"evidence_records": [{"evidence_id": "E1", "note": "caller supplied"}]}


def _client(tmp_path, monkeypatch):
    def _refuse_model(*args, **kwargs):
        raise AssertionError("model")

    monkeypatch.setattr("core.orchestrator.ollama_worker.call_local_model", _refuse_model)
    monkeypatch.setattr("jarvis_v1.service.is_ollama_reachable", lambda timeout=1: False)
    service = JarvisService(str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl"))
    monkeypatch.setattr(backend, "JARVIS_SERVICE", service)
    monkeypatch.setattr(backend, "FLOOR_WORKFLOW_LIMITER", EndpointRateLimiter(limit=20))
    backend.app.dependency_overrides[backend.require_mutation] = lambda: "42"
    client = TestClient(backend.app)
    return client, service


def _post(client, objective, key):
    return client.post(
        "/api/jarvis/floor-workflow",
        json={"objective": objective, "context": _context()},
        headers={"Idempotency-Key": key},
    )


@pytest.fixture
def floor_http(tmp_path, monkeypatch):
    client, service = _client(tmp_path, monkeypatch)
    try:
        yield client, service
    finally:
        backend.app.dependency_overrides.clear()


def test_valid_idempotent_request_returns_202(floor_http):
    client, service = floor_http
    first = _post(client, "internal handoff", "b03r-http-202")
    second = _post(client, "internal handoff", "b03r-http-202")
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["created"] is True
    assert second.json()["created"] is False
    assert second.json()["task_id"] == first.json()["task_id"]
    assert len(service.queue.list_all()) == 1


def test_broker_objective_returns_403_and_creates_no_job(floor_http):
    client, service = floor_http
    response = _post(client, "long XAUUSD adesso", "b03r-http-403")
    assert response.status_code == 403
    body = response.json()["detail"]
    assert body["code"] == "TRADING_ACTION_BLOCKED"
    assert body["reason"] == "BROKER_OPEN"
    assert body["executable_job"] is False
    assert service.queue.list_all() == []
    blocked = [row for row in service.ledger.read_all()
               if row["event_type"] == "TASK_BLOCKED"
               and row["payload"].get("code") == "TRADING_ACTION_BLOCKED"]
    assert len(blocked) == 1
    assert blocked[0]["task_id"] is None


def test_real_idempotency_conflict_returns_409(floor_http):
    client, service = floor_http
    first = _post(client, "internal handoff", "b03r-http-409")
    conflict = _post(client, "another handoff", "b03r-http-409")
    assert first.status_code == 202
    assert conflict.status_code == 409
    body = conflict.json()["detail"]
    assert body["code"] == "IDEMPOTENCY_CONFLICT"
    assert "different request" in body["message"]
    assert "TRADING_ACTION_BLOCKED" not in body["message"]
    assert len(service.queue.list_all()) == 1
    assert service.queue.get(first.json()["task_id"])["manifest"]["objective"] == "internal handoff"


def test_unexpected_internal_error_returns_500(floor_http):
    client, service = floor_http

    def _boom(**kwargs):
        raise RuntimeError("storage unavailable")

    service.floor_workflow.submit = _boom
    client = TestClient(backend.app, raise_server_exceptions=False)
    response = _post(client, "internal handoff", "b03r-http-500")
    assert response.status_code == 500
    assert "IDEMPOTENCY_CONFLICT" not in response.text
    assert "TRADING_ACTION_BLOCKED" not in response.text
    assert service.queue.list_all() == []
