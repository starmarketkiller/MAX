"""Block E (synthetic chain): research -> extraction -> persistence -> review -> crash -> recovery -> skill evidence.

This is NOT the autonomous cycle: no catalogued research item qualified, the review is SYNTHETIC and the
implementation phase is deliberately absent (nothing is claimable, nothing executes). It proves that the
B, C and D components compose on one mission without any step granting authority.
"""
import json
from pathlib import Path

import pytest

from jarvis_v1.service import JarvisService  # noqa: F401  (puts `core` on sys.path)
from jarvis_v1 import research_review as rr
from jarvis_v1 import skill_receipt_runtime as rt
from test_research_review_01 import make_world, package_of, session, events

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "skill_factory" / "SKILL_PINNED_ACTUAL_V2_RECEIPT.json"
PIN = "f092ccaae52a9b07f17d9f603d24ddff523f9c2e2cc8a04d13934636243b0bb5"


def test_chain_composes_and_never_authorizes_execution(tmp_path, monkeypatch):
    svc, task = make_world(tmp_path)                                             # research + extraction + persistence
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"
    assert len(events(svc, task, "APPROVAL_REQUIRED")) == 1

    receipt = rr.synthetic_review(svc, package_of(svc, task))                    # review (SYNTHETIC, labelled)
    assert receipt["independence"] == "SYNTHETIC_ONLY"

    real_append_once = svc.ledger.append_once
    calls = {"n": 0}

    def crash_once(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("simulated stop between the queue write and the ledger event")
        return real_append_once(*args, **kwargs)
    monkeypatch.setattr(svc.ledger, "append_once", crash_once)
    with pytest.raises(OSError):
        svc.apply_research_review(task, receipt)
    assert svc.queue.get(task)["state"] == "PROPOSAL_ACCEPTED"                   # queue is durable ...
    assert events(svc, task, "APPROVAL_GRANTED") == []                           # ... the event is missing

    report = svc.reconcile_proposal_events()                                     # recovery (idempotent)
    assert report["appended"] == [{"event_type": "APPROVAL_GRANTED", "task_id": task}] and not report["tampered"]
    again = svc.reconcile_proposal_events()
    assert again["appended"] == [] and not again["missing"]
    assert len(events(svc, task, "APPROVAL_GRANTED")) == 1

    out = rt.verify_receipt_file(FIXTURE, PIN, evidence_dir=tmp_path / "evidence")   # skill evidence (D)
    assert out["status"] == "RECEIPT_VERIFIED" and out["translation"]["decision"] == "REVIEW_REQUIRED"

    rec = svc.queue.get(task)                                                    # no authority anywhere in the chain
    assert rec["action_params"]["execution_authorized"] is False
    assert rec["result_packet"]["files_changed"] == []
    assert svc.queue.claim_next("worker") is None, "an implementation phase must not exist implicitly"
    assert out["translation"]["execution_authorized"] is False
    assert json.loads(json.dumps(rec["review_receipt"]))["independence"] == "SYNTHETIC_ONLY"
