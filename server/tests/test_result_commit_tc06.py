"""TC-06 / M2 - the bridge result is bound to an EXACT receipt, delivery is a recoverable outbox, a pickup is not a start.
Real orchestrator, real queue, real ledger, real bridge, real FreeCodingWorkerHandler (no model, no network). Faults are injected only in the test."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1  # noqa: E402
from test_local_agent_bridge_v1 import build, queue_for_bridge, submit  # noqa: E402

CAP = "complex_code_change"
RESPONSE = json.dumps({"summary": "bounded", "changes": [{"path": "src/sample.py", "content": "VALUE = 2\n"}]})
VERIFICATION = {"passed": True, "model": "ministral", "test_results": []}


def picked(tmp_path, task_id="TASK_BRIDGE"):
    orch, bridge = build(tmp_path)
    submit(orch)
    queue_for_bridge(orch, task_id)
    claim = bridge.claim("pc-1", [CAP])
    return orch, bridge, claim["lease"]


def types(orch, task_id, *names):
    return [e for e in orch.ledger.read_all() if e.get("task_id") == task_id and e.get("event_type") in names]


def job(bridge, task_id="TASK_BRIDGE"):
    return bridge._load()["jobs"][task_id]


# ---- the receipt is written by the queue transition itself ------------------------------------------------------------------------------------
def test_the_applied_state_carries_the_exact_receipt_and_no_secret(tmp_path):
    orch, bridge, lease = picked(tmp_path)
    bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, VERIFICATION)
    rec = orch.queue.get("TASK_BRIDGE")
    receipt = rec["bridge_receipt"]
    for key in LocalAgentBridgeV1.RECEIPT_KEYS:
        assert receipt.get(key) is not None, key
    assert receipt["task_id"] == "TASK_BRIDGE" and receipt["claim_id"] == lease["claim_id"] and receipt["attempt"] == lease["attempt"]
    assert receipt["applied_state"] == rec["state"] == "WAITING_APPROVAL"
    assert lease["token"] not in json.dumps(rec) and lease["token"] not in json.dumps(orch.ledger.read_all())


def test_a_receipt_of_another_intent_is_not_proof(tmp_path):
    orch, bridge, lease = picked(tmp_path)
    bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, VERIFICATION)
    job_ = job(bridge)
    for field, value in (("result_id", "r-other"), ("result_digest", "0" * 64), ("claim_id", "deadbeefdeadbeef"), ("attempt", 99), ("bridge_id", "pc-9")):
        expected = dict(bridge._receipt_of("TASK_BRIDGE", dict(job_, finalizing={"claim_id": lease["claim_id"], "attempt": lease["attempt"], "bridge_id": "pc-1",
                                                                              "result_id": "r1", "digest": job_["result_digest"]}, lease=lease)))
        expected[field] = value
        assert bridge._receipt_matches("TASK_BRIDGE", expected) is False, field


# ---- reconcile_finalizing: an applied STATE without the exact receipt is not proof -------------------------------------------------------------------------------
def test_applied_state_without_the_receipt_is_never_reconciled_as_delivered(tmp_path):
    orch, bridge, lease = picked(tmp_path)
    with bridge._txn():
        data = bridge._load()
        data["jobs"]["TASK_BRIDGE"].update({"status": "FINALIZING", "finalizing": {"claim_id": lease["claim_id"], "attempt": lease["attempt"], "bridge_id": "pc-1",
                                                                                   "result_id": "r1", "digest": "d" * 64, "since": "x"}})
        bridge._save(data)
    orch.queue.transition("TASK_BRIDGE", "COMPLETED")          # some OTHER path moved the task to an applied state: no bridge receipt on it
    counts = bridge.reconcile_finalizing()
    assert counts["unverified"] == 1 and counts["completed"] == 0
    assert job(bridge)["status"] == "FINALIZING" and types(orch, "TASK_BRIDGE", "RESULT_DELIVERED") == []


def test_the_exact_receipt_reconciles_exactly_once(tmp_path, monkeypatch):
    orch, bridge, lease = picked(tmp_path)
    real = orch.accept_local_bridge_result

    def crash_after(*a, **k):
        real(*a, **k)
        raise OSError("process died after the effect")

    monkeypatch.setattr(orch, "accept_local_bridge_result", crash_after)
    with pytest.raises(OSError):
        bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, VERIFICATION)
    assert job(bridge)["status"] == "FINALIZING" and types(orch, "TASK_BRIDGE", "RESULT_DELIVERED") == []
    restarted = LocalAgentBridgeV1(orch, state_path=bridge.state_path, secret="s" * 48)
    assert restarted.reconcile_finalizing()["completed"] == 1
    assert job(restarted)["status"] == "COMPLETED" and job(restarted)["delivery"] == "DELIVERED"
    assert len(types(orch, "TASK_BRIDGE", "RESULT_DELIVERED")) == 1
    assert restarted.reconcile_finalizing()["completed"] == 0 and len(types(orch, "TASK_BRIDGE", "RESULT_DELIVERED")) == 1


# ---- the ledger event is repaired from the receipt (two stores, one idempotent repair) -----------------------------------------------------------------------------
def test_a_crash_between_the_queue_and_the_ledger_is_repaired_once(tmp_path, monkeypatch):
    orch, bridge, lease = picked(tmp_path)
    real_append_once = orch.ledger.append_once
    state = {"armed": True}

    def flaky(event_type, *a, **k):
        if state["armed"] and event_type == "APPROVAL_REQUIRED":
            raise OSError("process died between the queue and the ledger")
        return real_append_once(event_type, *a, **k)

    monkeypatch.setattr(orch.ledger, "append_once", flaky)
    with pytest.raises(OSError):
        bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, VERIFICATION)
    assert orch.queue.get("TASK_BRIDGE")["state"] == "WAITING_APPROVAL" and types(orch, "TASK_BRIDGE", "APPROVAL_REQUIRED") == []
    state["armed"] = False
    restarted = LocalAgentBridgeV1(orch, state_path=bridge.state_path, secret="s" * 48)
    assert restarted.reconcile_finalizing()["completed"] == 1
    assert len(types(orch, "TASK_BRIDGE", "APPROVAL_REQUIRED")) == 1 and len(types(orch, "TASK_BRIDGE", "RESULT_DELIVERED")) == 1
    assert orch.repair_local_bridge_events("TASK_BRIDGE") is True and len(types(orch, "TASK_BRIDGE", "APPROVAL_REQUIRED")) == 1       # idempotent


def test_repair_writes_nothing_when_the_record_carries_no_receipt(tmp_path):
    orch, bridge, lease = picked(tmp_path)
    assert orch.repair_local_bridge_events("TASK_BRIDGE") is False
    assert types(orch, "TASK_BRIDGE", "APPROVAL_REQUIRED", "TASK_COMPLETED") == []


# ---- delivery is an outbox ------------------------------------------------------------------------------------------------------------------------------
def test_a_crash_after_completed_and_before_delivery_is_settled_once(tmp_path, monkeypatch):
    orch, bridge, lease = picked(tmp_path)
    monkeypatch.setattr(bridge, "_delivered", lambda *a, **k: (_ for _ in ()).throw(OSError("died before RESULT_DELIVERED")))
    with pytest.raises(OSError):
        bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, VERIFICATION)
    assert job(bridge)["status"] == "COMPLETED" and job(bridge)["delivery"] == "PENDING" and types(orch, "TASK_BRIDGE", "RESULT_DELIVERED") == []
    restarted = LocalAgentBridgeV1(orch, state_path=bridge.state_path, secret="s" * 48)
    assert restarted.reconcile_delivery() == 1
    assert job(restarted)["delivery"] == "DELIVERED" and len(types(orch, "TASK_BRIDGE", "RESULT_DELIVERED")) == 1
    assert restarted.reconcile_delivery() == 0 and len(types(orch, "TASK_BRIDGE", "RESULT_DELIVERED")) == 1


# ---- a pickup is not a start -------------------------------------------------------------------------------------------------------------------------------
def test_a_pickup_writes_a_claim_but_never_a_start(tmp_path):
    orch, bridge, lease = picked(tmp_path)
    assert len([e for e in types(orch, "TASK_BRIDGE", "TASK_CLAIMED") if e["payload"].get("claim_id") == lease["claim_id"]]) == 1
    assert types(orch, "TASK_BRIDGE", "TASK_EXECUTION_STARTED") == []


def test_the_worker_start_is_reported_once_per_claim_and_needs_the_live_lease(tmp_path):
    orch, bridge, lease = picked(tmp_path)
    first = bridge.report_start("TASK_BRIDGE", "pc-1", lease["token"])
    again = bridge.report_start("TASK_BRIDGE", "pc-1", lease["token"])
    assert first["first"] is True and again["first"] is False
    started = types(orch, "TASK_BRIDGE", "TASK_EXECUTION_STARTED")
    assert len(started) == 1 and started[0]["payload"]["claim_id"] == lease["claim_id"] and started[0]["payload"]["reported_by"] == "worker"
    for token in ("wrong-token", ""):
        with pytest.raises(PermissionError):
            bridge.report_start("TASK_BRIDGE", "pc-1", token)
    with pytest.raises(PermissionError):
        bridge.report_start("TASK_BRIDGE", "pc-2", lease["token"])


def test_a_start_is_refused_when_the_authority_is_withdrawn(tmp_path):
    orch, bridge, lease = picked(tmp_path)
    bridge.admit = lambda task_id: False
    with pytest.raises(PermissionError, match="authority"):
        bridge.report_start("TASK_BRIDGE", "pc-1", lease["token"])
    assert types(orch, "TASK_BRIDGE", "TASK_EXECUTION_STARTED") == []
