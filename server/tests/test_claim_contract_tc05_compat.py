"""TC-05: Cursor's claim contract (6641bb38) checked against what the TC05 bridge and Evolution 08 actually do.
The contract is 'decision only'; these tests pin the places where it can drift from the code. Nothing here changes behaviour."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import evolution_intake as ei  # noqa: E402
from jarvis_v1.claim_evolution_contract import BRIDGE_PICKUP, factory_handoff, tokens_interchangeable  # noqa: E402
from test_bridge_authority_tc02 import CAP, build, job, waiting  # noqa: E402
from test_fencing_tc05 import expire  # noqa: E402

TASK = "TASK_C1"


def test_the_pickup_secret_never_enters_the_durable_dispatch_claim(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, TASK)
    lease = bridge.claim("pc-1", [CAP])["lease"]
    record = orch.queue.get(TASK)
    assert lease["token"] not in repr(record), "bridge pickup token leaked into the queue record"
    assert (record.get("dispatch_claim") or {}).get("token") != lease["token"]
    assert tokens_interchangeable() is False


def test_an_expired_pickup_returns_to_the_queue_only_while_it_is_still_leased(tmp_path):
    """The contract says 'an expired lease returns the job to QUEUED'. True for LEASED (here); NOT for FINALIZING (test_fencing_tc05)."""
    assert "An expired LEASED pickup returns to QUEUED" in BRIDGE_PICKUP["recovery"]
    assert "FINALIZING pickup is not returned to QUEUED" in BRIDGE_PICKUP["recovery"]
    orch, bridge = build(tmp_path)
    waiting(orch, TASK)
    first = bridge.claim("pc-1", [CAP])["lease"]
    expire(bridge, TASK)
    bridge.heartbeat("pc-2", [CAP])
    second = bridge.claim("pc-2", [CAP])
    assert second and second["lease"]["token"] != first["token"]
    assert job(bridge, TASK)["attempts"] == 2


def test_the_bridge_never_uses_the_dispatchers_task_claim_proof():
    source = (ROOT / "orchestrator_v1" / "core" / "local_agent_bridge.py").read_text(encoding="utf-8")
    assert "PROOF_TASK_CLAIM" not in source and "admit_from_claim" not in source


def test_the_dispatcher_claim_event_is_idempotent_per_task_and_attempt():
    """History: TC05 recorded this as KNOWN OPEN (TASK_CLAIMED was a plain append). Cursor 1c5d47eb fixed it; TC06 keeps the test and
    inverts it so the finding cannot silently come back. The residual is NOT closed by this: the queue transition and the ledger event are
    still two stores (see test_tc06_result_commit)."""
    source = (ROOT / "orchestrator_v1" / "core" / "dispatcher.py").read_text(encoding="utf-8")
    assert 'append_once("TASK_CLAIMED"' in source and 'dedupe_key="TASK_CLAIMED:%s:%s" % (task_id, attempt)' in source
    assert 'self.ledger.append("TASK_CLAIMED"' not in source


def test_the_evolution_08_drafts_are_accepted_by_the_factory_handoff_but_never_enqueued():
    gaps = ei.project_verified_gaps()
    drafts = [d for d in (gaps.get("mission_drafts") or {}).get("drafts", [])] or [d for d in gaps.get("drafts", [])]
    assert drafts, "no drafts to check"
    outcomes = {}
    for draft in drafts:
        out = factory_handoff(draft)
        assert out["enqueued"] is False
        outcomes[out.get("reason", "ACCEPTED")] = outcomes.get(out.get("reason", "ACCEPTED"), 0) + 1
    # every draft is either accepted for owner approval, or refused with a stated reason: never silently enqueued
    assert set(outcomes) <= {"ACCEPTED", "NOT_A_DRAFT", "APPROVAL_REQUIRED", "INTAKE_CANNOT_SELF_VERIFY"}
    print("HANDOFF_OUTCOMES", outcomes, "of", len(drafts))


def test_the_two_projections_carry_the_flags_the_handoff_requires():
    gaps = ei.project_verified_gaps()
    block = gaps.get("mission_drafts") or {}
    for draft in block.get("drafts", []):
        assert draft.get("executable") is False
        assert draft.get("state") == "DRAFT_ONLY"
        assert draft.get("verification") != "VERIFIED"
