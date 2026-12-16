"""TC-07 / M1 + M2 - research_extraction carries the exact receipt written by the SAME queue write that seals the proposal (ACCEPT_ONLY kept);
no bridge completion and no bridge delivery without the receipt of THIS intent, task, attempt, identity and result; a REQUEUE result is never swallowed.
Real queue, ledger, bridge, ResearchExtractionHandler. No model, no network."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from core.research_extraction_handler import ResearchExtractionHandler  # noqa: E402
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1  # noqa: E402
from test_durable_queue_dispatcher_v1 import build, manifest  # noqa: E402

class ResearchBridge(LocalAgentBridgeV1):
    """TEST-ONLY: on the tip research_extraction is NOT in ACTION_CAPABILITIES (it is not routable through the bridge in production; enabling it would be an
    activation and is out of scope). The orchestrator branch is nevertheless reachable by a direct call, which is the surface this file qualifies."""
    ACTION_CAPABILITIES = {**LocalAgentBridgeV1.ACTION_CAPABILITIES, "research_extraction": LocalAgentBridgeV1.CAPABILITY}


LINES = ["Reuse the existing verifier.", "Review before execution."]
RESPONSE = json.dumps({"selections": [{"index": 0, "quote": LINES[0]}]})
TASK = "TASK_RESEARCH_RECEIPT"
VER = {"passed": True}


def world(tmp_path):
    orch, _ = build(tmp_path)
    handler = ResearchExtractionHandler()
    orch.register_local_handler("research_extraction", handler)
    bridge = ResearchBridge(orch, state_path=tmp_path / "bridge.json", secret="s" * 48)
    orch.set_local_bridge(bridge)
    bridge.heartbeat("pc-1", [ResearchBridge.CAPABILITY])
    orch.submit(manifest(TASK, deterministic_tools_available=False), action="research_extraction", action_params={"source_lines": LINES})
    orch.queue.transition(TASK, "RUNNING")
    assert bridge.dispatch(orch.queue.get(TASK), SimpleNamespace(executor="local", agent={"model_or_runtime": "ministral-3:3b"}), handler)
    claim = bridge.claim("pc-1", [ResearchBridge.CAPABILITY])
    return orch, bridge, claim["lease"]


def events(orch, *names):
    return [e for e in orch.ledger.read_all() if e.get("task_id") == TASK and e.get("event_type") in names]


def job(bridge):
    return bridge._load()["jobs"][TASK]


def test_the_research_proposal_and_its_receipt_are_one_queue_write(tmp_path):
    orch, bridge, lease = world(tmp_path)
    out = bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    assert out["state"] == "WAITING_APPROVAL" and out["approval_effect"] == "ACCEPT_ONLY" and out["action_params"]["execution_authorized"] is False
    receipt = out["bridge_receipt"]
    assert receipt["applied_state"] == "WAITING_APPROVAL" and receipt["claim_id"] == lease["claim_id"] and receipt["result_id"] == "r1"
    for key in LocalAgentBridgeV1.RECEIPT_KEYS:
        assert receipt.get(key) is not None, key
    assert lease["token"] not in json.dumps(out)
    orch.queue._check_proposal_integrity(orch.queue.get(TASK))                       # the seal still verifies with the receipt on the record
    assert len(events(orch, "APPROVAL_REQUIRED")) == 1 and events(orch, "TASK_COMPLETED") == []
    assert job(bridge)["status"] == "COMPLETED" and job(bridge)["delivery"] == "DELIVERED"


def test_a_research_crash_after_the_queue_is_reconciled_with_the_receipt(tmp_path, monkeypatch):
    orch, bridge, lease = world(tmp_path)
    real = orch.ledger.append_once
    state = {"armed": True}

    def flaky(event_type, *a, **k):
        if state["armed"] and event_type == "APPROVAL_REQUIRED":
            raise OSError("died between the queue and the ledger")
        return real(event_type, *a, **k)

    monkeypatch.setattr(orch.ledger, "append_once", flaky)
    with pytest.raises(OSError):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    assert orch.queue.get(TASK)["state"] == "WAITING_APPROVAL" and events(orch, "APPROVAL_REQUIRED") == [] and job(bridge)["status"] == "FINALIZING"
    state["armed"] = False
    restarted = ResearchBridge(orch, state_path=bridge.state_path, secret="s" * 48)
    assert restarted.reconcile_finalizing()["completed"] == 1 and restarted.reconcile_finalizing()["completed"] == 0
    approvals = events(orch, "APPROVAL_REQUIRED")
    assert len(approvals) == 1 and approvals[0]["payload"]["approval_effect"] == "ACCEPT_ONLY" and approvals[0]["payload"]["execution_authorized"] is False
    assert len(events(orch, "RESULT_DELIVERED")) == 1


def test_a_research_state_without_the_receipt_is_never_completed_or_delivered(tmp_path, monkeypatch):
    orch, bridge, lease = world(tmp_path)

    def other_path(task_id, **kwargs):                                   # applies the proposal but forgets the receipt
        return real(task_id, **dict(kwargs, receipt=None))

    real = orch.accept_local_bridge_result
    monkeypatch.setattr(orch, "accept_local_bridge_result", other_path)
    with pytest.raises(PermissionError, match="no matching receipt"):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    assert job(bridge)["status"] == "FINALIZING" and events(orch, "RESULT_DELIVERED") == []
    assert bridge.reconcile_finalizing()["unverified"] == 1 and events(orch, "RESULT_DELIVERED") == []


def test_a_completed_job_whose_receipt_disappeared_is_blocked_not_delivered(tmp_path):
    orch, bridge, lease = world(tmp_path)
    with bridge._txn():                                                   # a COMPLETED/PENDING job whose queue record carries no receipt for it
        data = bridge._load()
        data["jobs"][TASK].update({"status": "COMPLETED", "delivery": "PENDING", "result_id": "r1", "result_bridge": "pc-1", "lease": None,
                                   "receipt": {"schema": "bridge-receipt-v1", "task_id": TASK, "claim_id": "x" * 16, "attempt": 1, "bridge_id": "pc-1",
                                               "identity": {"authenticated": False, "scheme": "S"}, "task_digest": "d", "result_id": "r1", "result_digest": "e"}})
        bridge._save(data)
    assert bridge.reconcile_delivery() == 0
    assert job(bridge)["delivery"] == "BLOCKED_NO_RECEIPT" and events(orch, "RESULT_DELIVERED") == []
    assert bridge.delivery_health()["blocked"] == 1


@pytest.mark.parametrize("field,value", [("claim_id", "ffffffffffffffff"), ("attempt", 9), ("bridge_id", "pc-9"), ("result_id", "r-other"),
                                          ("result_digest", "0" * 64), ("task_digest", "0" * 32), ("task_id", "OTHER")])
def test_a_receipt_that_differs_on_any_binding_field_blocks_the_delivery(tmp_path, field, value):
    orch, bridge, lease = world(tmp_path)
    bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    forged = dict(job(bridge)["receipt"]); forged[field] = value
    with bridge._txn():
        data = bridge._load()
        data["jobs"][TASK].update({"delivery": "PENDING", "receipt": forged})
        bridge._save(data)
    before = len(events(orch, "RESULT_DELIVERED"))
    assert bridge.reconcile_delivery() == 0 and len(events(orch, "RESULT_DELIVERED")) == before
    assert job(bridge)["delivery"] == "BLOCKED_NO_RECEIPT"


def test_two_legitimate_results_of_one_task_from_one_bridge_keep_two_events(tmp_path):
    """VEGETA TC06: the old key was task+bridge, a REQUEUE result of the same task from the same bridge would have been swallowed."""
    from orchestrator_v1.core.orchestrator import Orchestrator
    key1 = Orchestrator._bridge_result_event("WAITING_APPROVAL", {"task_id": "T", "action": "a"}, "pc-1", "r1")[2]
    key2 = Orchestrator._bridge_result_event("WAITING_APPROVAL", {"task_id": "T", "action": "a"}, "pc-1", "r2")[2]
    assert key1 != key2
    assert Orchestrator._bridge_result_event("COMPLETED", {"task_id": "T", "action": "a"}, "pc-1", "r1")[2] != \
        Orchestrator._bridge_result_event("COMPLETED", {"task_id": "T", "action": "a"}, "pc-1", "r2")[2]


def test_a_replay_with_an_applied_state_but_no_receipt_applies_the_effect_again_under_the_guard_not_by_trust(tmp_path, monkeypatch):
    """R04: the replay must NOT take 'state is applied' as proof. With no receipt it re-enters the effect (which refuses: not WAITING_PROVIDER) and the job
    stays FINALIZING; trusting the state would skip the effect call (calls == 1)."""
    from test_fencing_tc05 import Effect
    orch, bridge, lease = world(tmp_path)
    effect = Effect(orch, with_receipt=False, then=lambda: (_ for _ in ()).throw(OSError("died after the effect")))
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    with pytest.raises(OSError):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    assert effect.calls == 1 and job(bridge)["status"] == "FINALIZING"
    with pytest.raises(AssertionError):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    assert effect.calls == 2, "the replay trusted the applied state instead of the receipt"
    assert job(bridge)["status"] == "FINALIZING" and events(orch, "RESULT_DELIVERED") == []


def test_a_delivery_whose_event_cannot_be_repaired_from_the_receipt_is_blocked_not_delivered(tmp_path, monkeypatch):
    """R07: the receipt matches on every binding key but the recorded applied_state is not repairable: nothing is reported as delivered."""
    orch, bridge, lease = world(tmp_path)
    monkeypatch.setattr(bridge, "_delivered", lambda *a, **k: (_ for _ in ()).throw(OSError("died before RESULT_DELIVERED")))
    with pytest.raises(OSError):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    assert job(bridge)["delivery"] == "PENDING"
    orch.queue.annotate(TASK, bridge_receipt=dict(orch.queue.get(TASK)["bridge_receipt"], applied_state="BOGUS"))
    restarted = ResearchBridge(orch, state_path=bridge.state_path, secret="s" * 48)
    assert restarted.reconcile_delivery() == 0
    assert job(restarted)["delivery"] == "BLOCKED_EVENT_REPAIR" and events(orch, "RESULT_DELIVERED") == []
