"""Light CW03 proofs: synthetic credentials, ASGI metadata, no network/DPAPI.

No model, background worker, subprocess, mutation campaign or broad suite.
FakeBackend is an existing TEST backend, never a production authority.
"""
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from jarvis_v1 import credential_vault as cv, service_delegation as sd
from jarvis_v1.bridge_admission import GuardedAdmission, inventory
from jarvis_v1.bridge_credentials import BridgeKeyring, LedgerWitness, ProtectedAnchor, VaultAdmission
from jarvis_v1.workforce_access import READ, WRITE
from jarvis_v1.workforce_readiness import (READER_PATH, TC08WorkforceAccess, build_reader_app,
                                         next_mission_observation, resource_wait_preflight, signed_read_headers)
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1
from orchestrator_v1.core.orchestrator import Orchestrator
from test_recomposition_credential_vault import FakeBackend
from test_workforce_access_cw02 import world, manifest, writer  # noqa: F401


def adapter(w):
    # Only the actual TC08 deadline helper is exercised; no orchestrator startup.
    orch = object.__new__(Orchestrator)
    orch.queue, orch.ledger = w.q, w.ledger
    return TC08WorkforceAccess(orch, w.store, sources=[w.source],
                              baseline_sha="4386e92458664e121572f773fc7e32e89e89250b",
                              admission_ready=lambda: w.ready["value"])


def test_legacy_cw02_deadline_counterexample(world):
    w = world; a = writer(w)
    at = datetime.fromtimestamp(time.time() - 10, timezone.utc).isoformat()
    w.q.annotate("TASK_MISSION_A", multi_stage_execution={"task_absolute_deadline_at": at})
    w.access.block(a.secret, "TASK_MISSION_A", reason="RESOURCE", needs=["endpoint:fixture"])
    assert "until" not in w.q.get("TASK_MISSION_A")["block"]
    access = adapter(w)
    before = Path(w.q.path).read_bytes()
    assert resource_wait_preflight(access.orchestrator)["requires_reconciliation"] is True
    assert Path(w.q.path).read_bytes() == before
    assert NonBlockingPolicy(w.q, w.ledger, probe=lambda need: True).evaluate()["resumed"] == ["TASK_MISSION_A"]


@pytest.mark.parametrize("where", ["task", "parent"])
def test_tc08_deadline_adapter_prevents_expired_resume(world, where):
    w = world; a = writer(w); access = adapter(w)
    at = datetime.fromtimestamp(time.time() - 10, timezone.utc).isoformat()
    target = "TASK_MISSION_A"
    if where == "parent":
        w.q.submit(manifest("TASK_PARENT"))
        w.q.annotate(target, action_params={"parent_task_id": "TASK_PARENT"})
        target = "TASK_PARENT"
    w.q.annotate(target, multi_stage_execution={"task_absolute_deadline_at": at})
    access.block(a.secret, "TASK_MISSION_A", reason="RESOURCE", needs=["endpoint:fixture"])
    assert w.q.get("TASK_MISSION_A")["block"]["until"] == NonBlockingPolicy.until_from_iso(at)
    assert resource_wait_preflight(access.orchestrator)["requires_reconciliation"] is False
    for _ in range(3):
        assert NonBlockingPolicy(w.q, w.ledger, probe=lambda need: True).evaluate()["resumed"] == []
    assert w.q.get("TASK_MISSION_A")["state"] == "BLOCKED"
    assert sum(e["payload"].get("reason") == "WAIT_DEADLINE_EXPIRED" for e in w.ledger.read_all()) == 1


def test_review_does_not_acquire_an_unapproved_timeout(world):
    w = world; a = writer(w)
    w.q.annotate("TASK_MISSION_A", multi_stage_execution={"task_absolute_deadline_at": "2026-01-01T00:00:00+00:00"})
    adapter(w).block(a.secret, "TASK_MISSION_A", reason="REVIEW", needs=["review:fixture"])
    assert "until" not in w.q.get("TASK_MISSION_A")["block"]


def test_next_mission_observation_is_stable_and_never_claims(world):
    w = world; a = writer(w); access = adapter(w)
    access.block(a.secret, "TASK_MISSION_A", reason="ENDPOINT", needs=["endpoint:fixture"])
    first = next_mission_observation(access, w.reader.secret)
    assert first["status"] == "WAIT_FOR_VERIFIED_CHANGE"
    before = Path(w.q.path).read_bytes()
    assert next_mission_observation(access, w.reader.secret) == first
    assert Path(w.q.path).read_bytes() == before
    w.q.submit(manifest("TASK_NEXT")); w.q.transition("TASK_NEXT", "QUEUED")
    after = next_mission_observation(access, w.reader.secret)
    assert after["next_task_id"] == "TASK_NEXT" and after["scheduling_digest"] != first["scheduling_digest"]
    assert w.q.get("TASK_NEXT")["dispatch_claim"] is None and after["execution_authorized"] is False


@pytest.fixture
def gateway(world, tmp_path):
    w = world
    backend = FakeBackend()
    vault = cv.CredentialVault(tmp_path / "test-vault.json", backend)
    keyring = BridgeKeyring(vault)
    root = tmp_path / "replay"; root.mkdir()
    admission = VaultAdmission(root, keyring, time.time)
    anchor = ProtectedAnchor(tmp_path / "separate-test-anchor" / "state.bin", root, backend, LedgerWitness(w.ledger))
    anchor.path.parent.mkdir(); anchor.initialise(w.owner, inventory(root))
    bridge = LocalAgentBridgeV1(SimpleNamespace(queue=w.q, ledger=w.ledger), state_path=tmp_path / "bridge.json",
                                admission=GuardedAdmission(admission, anchor), require_authenticated_identity=True)
    _, key_hex = keyring.issue(w.owner, "cloud-a", 600)
    credential = sd.issue(w.store, w.owner, service_id="bridge-cloud-a", kinds=[READ, "workforce:source:master"], ttl_s=600)
    github = {"allowed": True}  # synthetic host-verifier result, NOT a GitHub observation
    app = build_reader_app(w.access, bridge, allowed_agents=["cloud-a"], github_readonly=lambda agent: github["allowed"])
    return SimpleNamespace(**locals())


def request(g, *, op=None, nonce=None, credential=None, timestamp=None):
    raw, headers = signed_read_headers("cloud-a", bytes.fromhex(g.key_hex), op or {"op": "context"},
                                       timestamp=int(time.time()) if timestamp is None else timestamp,
                                       nonce=nonce or uuid.uuid4().hex)
    headers["Authorization"] = "Bearer " + (credential or g.credential.secret)
    return raw, headers


def send(g, raw, headers, *, https=True):
    with TestClient(g.app, base_url="https://lab.invalid" if https else "http://lab.invalid") as client:
        response = client.post(READER_PATH, content=raw, headers=headers)
    trace = os.environ.get("NEXUS_CW03_TRACE")
    if trace:
        with open(trace, "a", encoding="utf-8") as f:
            f.write(json.dumps({"transport": "SYNTHETIC_ASGI_NOT_REAL_TLS", "method": "POST",
                                "path": READER_PATH, "status": response.status_code}) + "\n")
    return response


def test_reader_reuses_v2_and_cw02_api_without_task_writes(gateway):
    g = gateway; before = Path(g.w.q.path).read_bytes()
    result = send(g, *request(g))
    assert result.status_code == 200 and result.json()["service_id"] == "bridge-cloud-a"
    assert result.headers["Cache-Control"] == "no-store"
    source = send(g, *request(g, op={"op": "source", "source_id": "master", "offset": 0, "limit": 5}))
    assert source.status_code == 200 and len(source.json()["text"]) == 5
    assert Path(g.w.q.path).read_bytes() == before
    # Admission replay markers and protected-anchor audit DO change, intentionally.
    assert list(g.root.glob("*.used"))


def test_replay_does_not_depend_on_the_bridge_ram_cache(gateway):
    g = gateway; req = request(g)
    assert send(g, *req).status_code == 200
    g.bridge._nonces.clear()  # persistent v2 markers still deny, no reliance on RAM cache
    assert send(g, *req).status_code == 403


def test_external_github_control_unknown_is_fail_closed(gateway):
    g = gateway; g.github["allowed"] = None
    assert send(g, *request(g)).status_code == 503
    assert not list(g.root.glob("*.used"))


def test_http_forwarded_header_does_not_assert_tls(gateway):
    g = gateway; raw, headers = request(g); headers["X-Forwarded-Proto"] = "https"
    assert send(g, raw, headers, https=False).status_code == 426


def test_legacy_secret_has_no_fallback(gateway):
    g = gateway; g.bridge.admission = None; g.bridge.secret = "synthetic-shared-" * 4
    assert send(g, *request(g)).status_code == 503


def test_broad_writer_credential_is_not_a_reader_profile(gateway):
    g = gateway
    broad = sd.issue(g.w.store, g.w.owner, service_id="bridge-cloud-a", kinds=[READ, WRITE], ttl_s=600)
    assert send(g, *request(g, credential=broad.secret)).status_code == 403


def test_signer_and_delegation_must_match(gateway):
    g = gateway
    other = sd.issue(g.w.store, g.w.owner, service_id="bridge-cloud-b", kinds=[READ], ttl_s=600)
    assert send(g, *request(g, credential=other.secret)).status_code == 403


def test_revoked_delegation_and_signing_key_deny_separately(gateway):
    g = gateway
    assert send(g, *request(g)).status_code == 200
    sd.revoke(g.w.store, g.w.owner, g.credential.delegation_id)
    assert send(g, *request(g)).status_code == 403
    replacement = sd.issue(g.w.store, g.w.owner, service_id="bridge-cloud-a", kinds=[READ], ttl_s=600)
    g.keyring.suspend(g.w.owner, "cloud-a")
    assert send(g, *request(g, credential=replacement.secret)).status_code == 403


def test_key_rotation_retires_the_old_signer(gateway):
    g = gateway
    assert send(g, *request(g)).status_code == 200
    _, replacement = g.keyring.rotate(g.w.owner, "cloud-a", 600)
    assert send(g, *request(g)).status_code == 403
    g.key_hex = replacement
    assert send(g, *request(g)).status_code == 200


def test_external_credential_gate_is_closed_by_default(gateway):
    g = gateway
    g.app = build_reader_app(g.w.access, g.bridge, allowed_agents=["cloud-a"])
    assert send(g, *request(g)).status_code == 503


def test_tampered_body_and_stale_request_are_denied(gateway):
    g = gateway; raw, headers = request(g)
    assert send(g, raw + b" ", headers).status_code == 403
    assert send(g, *request(g, timestamp=int(time.time()) - 1000)).status_code == 403


def test_key_suspension_during_read_prevents_publication(gateway, monkeypatch):
    g = gateway; original = g.w.access.context
    def suspended(secret):
        result = original(secret)
        g.keyring.suspend(g.w.owner, "cloud-a")
        return result
    monkeypatch.setattr(g.w.access, "context", suspended)
    response = send(g, *request(g))
    assert response.status_code == 403 and "tasks" not in response.json()


def test_no_alternate_routes_or_mutation_op(gateway):
    g = gateway
    with TestClient(g.app, base_url="https://lab.invalid") as client:
        for path in ["/api/workforce/v1/context", "/api/jarvis/local-bridge/claim", "/openapi.json", "/docs"]:
            assert client.get(path).status_code == 404
    raw, headers = request(g)
    assert send(g, b'{"op":"checkpoint"}', headers).status_code == 422


def test_missing_host_admission_or_anchor_cannot_return_data(gateway):
    g = gateway; g.w.ready["value"] = False
    assert send(g, *request(g)).status_code == 503
    g.w.ready["value"] = True; g.anchor.path.unlink()
    assert send(g, *request(g)).status_code in (403, 503)
