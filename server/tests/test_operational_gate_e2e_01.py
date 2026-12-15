"""Operational Integration Gate 01 - one bounded end-to-end chain over the REAL master components, single process.

assignment -> deterministic execution -> authenticated return (Agent Bridge v2 admission) -> evidence -> independent review
(RECEIPT_BOUND, COR-21/22) -> exactly one ledger decision (COR-23) -> nothing executes.

What this proves: the integrated components compose and refuse the bypasses. What it does NOT prove: any real agent, provider or
independent human/VEGETA review. Reviewer and worker principals are SYNTHETIC session fixtures and the test says so."""
import json
import threading
from pathlib import Path

import pytest

from jarvis_v1.service import JarvisService  # noqa: F401 - first: puts the `core` package on sys.path
from jarvis_v1 import research_review as rr
from jarvis_v1.bridge_admission import Admission, GuardedAdmission, inventory, payload
from core.review_receipt import DECISION_EVENT
from test_bridge_admission_gate_01 import KEYS, bridge, signed, v2_call
from test_research_review_01 import events, make_world, package_of, reviewer

CRIT = {k: True for k in rr.ACCEPTANCE_CRITERIA}


def bound(svc):
    svc.queue.decision_mode = "RECEIPT_BOUND"


def strict_bridge(tmp, svc):
    from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1
    root = Path(tmp) / "replay"
    root.mkdir()
    anchor = Path(tmp) / "anchor"
    anchor.write_text(inventory(root), encoding="ascii")
    adm = GuardedAdmission(Admission(root, KEYS, lambda: 1000), anchor)
    return LocalAgentBridgeV1(svc.orchestrator, state_path=Path(tmp) / "bridge.json", secret="", clock=lambda: 1000, admission=adm), root


def test_chain_assignment_to_a_single_bound_decision(tmp_path):
    svc, task = make_world(tmp_path, before_finalize=bound)                 # assignment + deterministic execution (real handler)
    rec = svc.queue.get(task)
    assert rec["state"] == "WAITING_APPROVAL" and rec["decision_mode"] == "RECEIPT_BOUND"
    assert rec["action_params"]["execution_authorized"] is False

    b, root = strict_bridge(tmp_path, svc)                                  # authenticated return of the worker's evidence
    v2_call(b, agent="a", nonce="e2e-return-0000001", body=json.dumps({"task_id": task}).encode())
    with pytest.raises(PermissionError):
        v2_call(b, agent="a", nonce="e2e-return-0000001", body=json.dumps({"task_id": task}).encode())   # replayed return refused
    assert len(list(root.glob("*.used"))) == 1

    pkg = package_of(svc, task)                                             # evidence package bound to source/extraction/components
    synthetic = rr.synthetic_review(svc, pkg)
    with pytest.raises(AssertionError, match="synthetic review cannot approve"):
        svc.apply_research_review(task, synthetic)                          # a structural check never approves a bound proposal
    with pytest.raises(PermissionError, match="self approval"):
        rr.review_as_principal(pkg, reviewer("alice"), verdict="APPROVE", reasons=["mine"], criteria_results=CRIT)

    bob = reviewer("bob")                                                   # SYNTHETIC distinct reviewer session (not VEGETA)
    receipt = rr.review_as_principal(pkg, bob, verdict="APPROVE", reasons=["quotes match the source"], criteria_results=CRIT)
    done = svc.apply_research_review(task, receipt, reviewer=bob)
    assert done["state"] == "PROPOSAL_ACCEPTED" and done["independence"] == "AUTHENTICATED_DISTINCT_PRINCIPAL"
    assert svc.apply_research_review(task, receipt, reviewer=bob)["changed"] is False                      # idempotent retry
    assert len(events(svc, task, DECISION_EVENT["PROPOSAL_ACCEPTED"])) == 1                               # one decision event
    final = svc.queue.get(task)
    assert final["action_params"]["execution_authorized"] is False and final["result_packet"]["files_changed"] == []
    assert svc.queue.claim_next("worker") is None                           # approval executes nothing


def test_the_chain_survives_two_reviewers_racing_over_the_same_task(tmp_path):
    svc, task = make_world(tmp_path, before_finalize=bound)
    pkg = package_of(svc, task)
    bob, carol = reviewer("bob"), reviewer("carol")
    yes = rr.review_as_principal(pkg, bob, verdict="APPROVE", reasons=["ok"], criteria_results=CRIT)
    no = rr.review_as_principal(pkg, carol, verdict="REJECT", reasons=["no"], criteria_results={"C5_SCOPE": False})
    barrier, out = threading.Barrier(2), {}

    def go(name, receipt, who):
        barrier.wait()
        try:
            out[name] = svc.apply_research_review(task, receipt, reviewer=who)["state"]
        except Exception as exc:                                            # noqa: BLE001 - the loser must fail
            out[name] = type(exc).__name__

    ts = [threading.Thread(target=go, args=a) for a in (("yes", yes, bob), ("no", no, carol))]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    decided = [v for v in out.values() if v in ("PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED")]
    assert len(decided) == 1
    total = len(events(svc, task, "APPROVAL_GRANTED")) + len(events(svc, task, "APPROVAL_REJECTED"))
    assert total == 1


def test_a_legacy_secret_cannot_deliver_into_the_strict_chain(tmp_path):
    svc, task = make_world(tmp_path, before_finalize=bound)
    b, root = strict_bridge(tmp_path, svc)
    b.secret = "L" * 40                                                     # even with a legacy secret configured
    from test_bridge_admission_gate_01 import legacy_call
    with pytest.raises(PermissionError):
        legacy_call(b)
    assert not list(root.glob("*.used"))
