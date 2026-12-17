"""CW02: actual queue/delegation/ledger, synthetic identities and content only."""
import hashlib
import json
import socket
import subprocess
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from jarvis_v1 import principal_admission as pa, service_delegation as sd
from jarvis_v1.workforce_access import AccessError, BLOCK, READ, WRITE, PublishedSource, WorkforceAccess
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy
from orchestrator_v1.core.ledger import EventLedger
from orchestrator_v1.core.task_queue import TaskQueue

BASE = "f9766517fa057893cc00a752e254e63815592bd1"


def manifest(task_id, owner="jarvis:owner", tenant="tenant-1"):
    return {"task_id": task_id, "title": "private title secret=NEVER_EXPORT", "objective": "synthetic",
            "task_type": "MAINTENANCE", "priority": "NORMAL", "risk_level": "A0", "scientific_risk": "NONE",
            "code_risk": "NONE", "financial_risk": "NONE", "required_capabilities": ["log_parsing"],
            "deterministic_tools_available": True, "repo_scope": "read-only", "files_allowed": [], "files_forbidden": ["MQL5/**"],
            "dependencies": [], "blockers": [], "expected_artifacts": ["RESULT_PACKET_V1"], "success_criteria": ["test"],
            "verifier": "deterministic", "estimated_complexity": "TRIVIAL", "estimated_runtime": "1m", "premium_allowed": False,
            "preferred_executor": "TIER0_DETERMINISTIC", "fallback_executors": [], "approval_required": "AUTO",
            "created_by": owner, "created_at": "2026-12-17T00:00:00+00:00", "tenant_id": tenant, "account_scope_id": None}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_ADMIN_USER", "owner")
    monkeypatch.setenv("NEXUS_TENANT_ID", "tenant-1")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network forbidden")))
    q, ledger = TaskQueue(tmp_path / "queue.json"), EventLedger(str(tmp_path / "ledger.jsonl"))
    q.submit(manifest("TASK_MISSION_A")); q.transition("TASK_MISSION_A", "QUEUED")
    q.submit(manifest("TASK_FOREIGN_OWNER", owner="jarvis:other"))
    q.submit(manifest("TASK_FOREIGN_TENANT", tenant="other-tenant"))
    claims = {"sub": "owner", "jti": "SYNTHETIC_SESSION", "exp": time.time() + 1800}
    # Synthetic session decoder ONLY: no production token/identity accessed.
    owner = pa.admit_from_session("synthetic", lambda token: dict(claims), kinds=[READ])
    store = sd.DelegationStore(tmp_path / "delegations.json")
    path = tmp_path / "published-master.txt"; path.write_text("V2.23 synthetic source only\n", encoding="utf-8")
    source = PublishedSource("master", path, hashlib.sha256(path.read_bytes()).hexdigest(), "tenant-1")
    ready = {"value": True}
    access = WorkforceAccess(q, ledger, store, sources=[source], baseline_sha=BASE,
                             admission_ready=lambda: ready["value"])

    def issue(service="claude-cloud", kinds=(READ, "workforce:source:master"), bound=False):
        kw = {}
        if bound:
            rec = q.get("TASK_MISSION_A")
            if not rec.get("dispatch_claim"):
                rec = q.claim_next(service)
            kw = dict(queue=q, task_id="TASK_MISSION_A", claim_token=rec["dispatch_claim"]["token"])
        return sd.issue(store, owner, service_id=service, kinds=kinds, ttl_s=600, **kw)

    reader = issue()
    return SimpleNamespace(**locals())


def body(w, sequence=1, previous=None):
    return {"sequence": sequence, "previous_digest": previous, "stage": "ANALYZE", "completed_units": ["unit-1"],
            "input_digests": {"master": w.source.sha256}, "artifact_ids": ["master"], "next_agent": "vegeta"}


def writer(w, service="claude-cloud"):
    return w.issue(service, kinds=(READ, WRITE, BLOCK, "workforce:source:master"), bound=True)


def test_context_is_readonly_scoped_and_contains_no_credentials(world):
    w = world; before = Path(w.q.path).read_bytes()
    for _ in range(12):
        result = w.access.context(w.reader.secret)
        assert [x["task_id"] for x in result["tasks"]] == ["TASK_MISSION_A"]
    assert Path(w.q.path).read_bytes() == before
    assert w.ledger.read_all() == []
    blob = json.dumps(result)
    for forbidden in ("NEVER_EXPORT", "dispatch_claim", "token", "TASK_FOREIGN_OWNER", "TASK_FOREIGN_TENANT", w.reader.secret):
        assert forbidden not in blob
    assert result["git_write_available"] is False and result["execution_authorized"] is False


@pytest.mark.parametrize("credential", ["", "forged", None])
def test_no_self_declared_identity(world, credential):
    with pytest.raises(AccessError): world.access.context(credential)


def test_default_and_lost_host_authority_fail_closed(world):
    w = world
    closed = WorkforceAccess(w.q, w.ledger, w.store, baseline_sha=BASE)
    with pytest.raises(AccessError, match="HOST_ADMISSION"): closed.context(w.reader.secret)
    w.ready["value"] = False
    with pytest.raises(AccessError, match="HOST_ADMISSION"): w.access.context(w.reader.secret)


def test_revocation_and_store_corruption(world):
    w = world
    sd.revoke(w.store, w.owner, w.reader.delegation_id)
    with pytest.raises(AccessError): w.access.context(w.reader.secret)
    w.store.path.write_text("[]")
    with pytest.raises(AccessError): w.access.context(w.reader.secret)
    w.store.path.unlink()
    with pytest.raises(AccessError): w.access.context(w.reader.secret)


def test_paginated_source_and_changed_publication(world):
    w = world; text, offset = "", 0
    while True:
        page = w.access.source(w.reader.secret, "master", offset=offset, limit=3)
        text += page["text"]
        if not page["has_more"]: break
        assert page["next_offset"] > offset; offset = page["next_offset"]
    assert text == w.path.read_bytes().decode("utf-8")
    w.path.write_text("new master")
    with pytest.raises(AccessError, match="PUBLICATION_CHANGED"): w.access.source(w.reader.secret, "master")


@pytest.mark.parametrize("source_id", ["../master", "C:\\private", "unknown"])
def test_request_cannot_widen_filesystem_access(world, source_id):
    with pytest.raises(AccessError): world.access.source(world.reader.secret, source_id)


@pytest.mark.parametrize("limit", [True, 0, 8001, -1])
def test_page_limits(world, limit):
    with pytest.raises(AccessError): world.access.source(world.reader.secret, "master", limit=limit)


def test_reader_cannot_checkpoint_and_unbound_writer_cannot_act(world):
    w = world
    for issued in [w.reader, w.issue(kinds=(WRITE,))]:
        with pytest.raises(AccessError): w.access.checkpoint(issued.secret, "TASK_MISSION_A", body(w))
    assert not w.q.get("TASK_MISSION_A").get("workforce_checkpoints")


def test_checkpoint_cas_idempotence_and_provenance(world):
    w = world; a = writer(w)
    first = w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w))
    assert w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w)) == first
    changed = body(w); changed["stage"] = "IMPLEMENT"
    with pytest.raises(AccessError, match="CONFLICT"): w.access.checkpoint(a.secret, "TASK_MISSION_A", changed)
    with pytest.raises(AccessError, match="PRECONDITION"): w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w, 2))
    second = w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w, 2, first["digest"]))
    assert second["attempt"] == 1 and second["baseline_sha"] == BASE
    assert len(w.ledger.read_all()) == 2
    assert len(w.q.get("TASK_MISSION_A")["workforce_checkpoints"]) == 2
    assert w.q.get("TASK_MISSION_A")["state"] == "QUEUED"  # never completes work by saving context


@pytest.mark.parametrize("change", ["digest", "duplicate", "command", "future-sequence", "unknown-artifact"])
def test_checkpoint_negative_cases(world, change):
    w = world; a = writer(w); b = body(w)
    if change == "digest": b["input_digests"]["master"] = "0" * 64
    if change == "duplicate": b["completed_units"] *= 2
    if change == "command": b["command"] = "git push --no-verify"
    if change == "future-sequence": b["sequence"] = 2
    if change == "unknown-artifact": b["artifact_ids"] = ["private-file"]
    with pytest.raises(AccessError): w.access.checkpoint(a.secret, "TASK_MISSION_A", b)
    assert not w.q.get("TASK_MISSION_A").get("workforce_checkpoints")


def test_new_agent_must_receive_new_claim_and_delegation(world):
    w = world; a = writer(w); first = w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w))
    old_claim = w.q.get("TASK_MISSION_A")["dispatch_claim"]["token"]
    w.q.release_claim("TASK_MISSION_A", old_claim)
    with pytest.raises(AccessError): w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w, 2, first["digest"]))
    b = writer(w, "vegeta")
    assert w.access.context(b.secret)["tasks"][0]["checkpoint"][0]["digest"] == first["digest"]
    result = w.access.checkpoint(b.secret, "TASK_MISSION_A", body(w, 2, first["digest"]))
    assert result["service_id"] == "vegeta" and result["attempt"] == 2
    with pytest.raises(AccessError): w.access.context(a.secret)


def test_blocked_task_does_not_repeat_or_reissue_claim(world):
    w = world; a = writer(w)
    result = w.access.block(a.secret, "TASK_MISSION_A", reason="ENDPOINT", needs=["endpoint:claude"])
    assert result["status"] == "BLOCKED"
    before_queue, before_ledger = Path(w.q.path).read_bytes(), Path(w.ledger.path).read_bytes()
    for _ in range(24):
        context = w.access.context(w.reader.secret)
        assert context["tasks"][0]["state"] == "BLOCKED"
        assert context["tasks"][0]["runnable_observation"] is False
        assert w.q.claim_next("cloud-retry") is None
    assert Path(w.q.path).read_bytes() == before_queue and Path(w.ledger.path).read_bytes() == before_ledger
    with pytest.raises(AccessError): w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w))
    policy = NonBlockingPolicy(w.q, w.ledger, probe=lambda need: False)
    assert policy.evaluate()["resumed"] == []


def test_concurrent_checkpoint_cas_one_winner(world):
    w = world; a = writer(w)
    def save(stage):
        b = body(w); b["stage"] = stage
        try: return w.access.checkpoint(a.secret, "TASK_MISSION_A", b)["stage"]
        except AccessError as e: return e.code
    with ThreadPoolExecutor(2) as pool: outcomes = list(pool.map(save, ["ONE", "TWO"]))
    assert outcomes.count("CHECKPOINT_CONFLICT") == 1
    assert len(w.q.get("TASK_MISSION_A")["workforce_checkpoints"]) == len(w.ledger.read_all()) == 1


def test_checkpoint_audit_failure_repaired_after_reconstruction(world, monkeypatch):
    w = world; a = writer(w); real = w.ledger.append_once
    def unavailable(*a, **k): raise OSError("synthetic storage failure")
    monkeypatch.setattr(w.ledger, "append_once", unavailable)
    with pytest.raises(AccessError): w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w))
    assert len(w.q.get("TASK_MISSION_A")["workforce_checkpoints"]) == 1
    monkeypatch.setattr(w.ledger, "append_once", real)
    rebuilt = WorkforceAccess(TaskQueue(w.q.path), EventLedger(w.ledger.path), sd.DelegationStore(w.store.path),
                              sources=[w.source], baseline_sha=BASE, admission_ready=lambda: True)
    rebuilt.checkpoint(a.secret, "TASK_MISSION_A", body(w))
    assert len(w.ledger.read_all()) == 1


def test_checkpoint_visible_in_fresh_process_without_credentials(world):
    w = world; a = writer(w); first = w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w))
    # New process proves storage persistence only. Authorization is exercised
    # separately through actual delegations above, not inferred from this read.
    code = "import json,sys; print(json.load(open(sys.argv[1]))['TASK_MISSION_A']['workforce_checkpoints'][0]['digest'])"
    done = subprocess.run([sys.executable, "-I", "-c", code, str(w.q.path)], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == first["digest"]


def test_late_revocation_before_write_is_denied(world):
    w = world; a = writer(w)
    sd.revoke(w.store, w.owner, a.delegation_id)
    with pytest.raises(AccessError): w.access.checkpoint(a.secret, "TASK_MISSION_A", body(w))
    assert not w.q.get("TASK_MISSION_A").get("workforce_checkpoints")


def test_authority_lost_during_source_read_does_not_return_content(world, monkeypatch):
    w = world; original = w.access._source_bytes
    def read(source):
        data = original(source)
        w.ready["value"] = False
        return data
    monkeypatch.setattr(w.access, "_source_bytes", read)
    with pytest.raises(AccessError, match="HOST_ADMISSION"):
        w.access.source(w.reader.secret, "master")


def test_duplicate_binding_and_provenance_without_source_grant_denied(world):
    w = world
    with pytest.raises(ValueError):
        WorkforceAccess(w.q, w.ledger, w.store, sources=[w.source, w.source], baseline_sha=BASE)
    no_source = w.issue(kinds=(WRITE,), bound=True)
    with pytest.raises(AccessError): w.access.checkpoint(no_source.secret, "TASK_MISSION_A", body(w))


def test_revocation_serializes_with_checkpoint_write(world, monkeypatch):
    w = world; a = writer(w)
    inside, proceed, revoke_started = threading.Event(), threading.Event(), threading.Event()
    original = w.q.annotate
    def paused(*args, **kwargs):
        inside.set()
        assert proceed.wait(3)
        return original(*args, **kwargs)
    def revoke():
        revoke_started.set()
        return sd.revoke(w.store, w.owner, a.delegation_id)
    monkeypatch.setattr(w.q, "annotate", paused)
    with ThreadPoolExecutor(2) as pool:
        saving = pool.submit(w.access.checkpoint, a.secret, "TASK_MISSION_A", body(w))
        assert inside.wait(3)
        revoking = pool.submit(revoke)
        assert revoke_started.wait(3)
        assert not revoking.done()
        proceed.set()
        assert saving.result()["sequence"] == 1
        assert revoking.result() is True
    with pytest.raises(AccessError): w.access.context(a.secret)
