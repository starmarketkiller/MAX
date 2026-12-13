"""Blocco B: source-bound review of research extractions (package -> receipt -> bound decision). Synthetic fixtures only."""
import hashlib
import json
import time
from pathlib import Path

import pytest

from jarvis_v1.service import JarvisService  # first: puts the `core` package on sys.path
from core.research_extraction_handler import ResearchExtractionHandler
from core.review_receipt import validate_receipt, receipt_digest, SYNTHETIC_REVIEWER_ID
from jarvis_v1 import research_review as rr
from jarvis_v1.authenticated_scope import resolve_authenticated_scope
from jarvis_v1.principal_admission import admit_from_session, AdmissionDenied
from test_durable_queue_dispatcher_v1 import manifest

COMMIT = "6d881462ead000455edba17c5ba60d05f548bcfe"


def session(user, state=None, kinds=("research_extraction",)):
    state = {} if state is None else state

    def decode(_):
        if state.get("revoked"):
            raise ValueError("revoked")
        return {"sub": user, "jti": "fixture-" + user, "exp": time.time() + 300}
    return admit_from_session("synthetic", decode, kinds=kinds)


def make_world(base, user="alice", task="TASK_RESEARCH_REVIEW", before_finalize=None):
    base = Path(base)
    svc = JarvisService(str(base / "q.json"), str(base / "l.jsonl"))
    lines = ["Review before execution."]
    scope = resolve_authenticated_scope(user)
    svc.orchestrator.register_local_handler("research_extraction", ResearchExtractionHandler())
    svc.orchestrator.submit(manifest(task, created_by=scope.owner, tenant_id=scope.tenant_id),
                            action="research_extraction", action_params={"source_lines": lines})
    svc.queue.transition(task, "RUNNING")
    svc.queue.transition(task, "WAITING_PROVIDER")
    if before_finalize:
        before_finalize(svc)
    svc.orchestrator.accept_local_bridge_result(
        task, executor="local", response_text=json.dumps({"selections": [{"index": 0, "quote": lines[0]}]}),
        verification={"passed": True}, bridge_id="synthetic")
    return svc, task


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path)


def events(svc, task, kind):
    return [e for e in svc.ledger.read_for_task(task) if e["event_type"] == kind]


def package_of(svc, task, user="alice"):
    return svc.build_research_review_package(task, principal=session(user), commit=COMMIT)


# ---- package -----------------------------------------------------------------------------------------------------
def test_package_binds_identity_source_extraction_and_components(world):
    svc, task = world
    pkg = package_of(svc, task)
    ctx, content = pkg["context"], pkg["content"]
    assert ctx["requester"]["subject_id"] == "alice" and "research_extraction" in ctx["requester"]["scopes"]
    assert ctx["requester"]["proof_kind"] == "SESSION"
    assert content["mission"]["task_id"] == task and content["mission"]["created_by"] == "jarvis:alice"
    assert content["source"]["source_sha256"] == hashlib.sha256(json.dumps(
        ["Review before execution."], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert content["extraction"]["selections"][0]["quote"] == "Review before execution."
    assert content["perimeter"]["execution_authorized"] is False and content["perimeter"]["repo_scope"] == "read-only"
    assert content["result"]["proposal_fingerprint"] == svc.queue.get(task)["proposal_seal"]["request_fingerprint"]
    assert ctx["components"]["commit"] == COMMIT
    assert all(len(v) == 64 for v in ctx["components"]["files"].values()), "a bound component file is missing"
    assert set(ctx["acceptance_criteria"]) == set(rr.ACCEPTANCE_CRITERIA) and any("SYNTHETIC" in x for x in ctx["limits"])
    assert rr.package_digest(pkg) == pkg["package_digest"] and rr.content_digest(content) == pkg["content_digest"]
    json.dumps(pkg)


def test_package_is_detached_from_the_queue(world):
    svc, task = world
    pkg = package_of(svc, task)
    pkg["content"]["extraction"]["selections"].clear()
    assert svc.queue.get(task)["action_params"]["extraction"]["selections"]


@pytest.mark.parametrize("kind", ["absent", "string", "other", "wrong_scope", "revoked"])
def test_package_requires_an_authenticated_authorized_requester(world, kind):
    svc, task = world
    state = {}
    p = session("bob" if kind == "other" else "alice", state, ("vault",) if kind == "wrong_scope" else ("research_extraction",))
    if kind == "absent":
        p = None
    if kind == "string":
        p = "alice"
    if kind == "revoked":
        state["revoked"] = True
    with pytest.raises((PermissionError, AdmissionDenied)):
        svc.build_research_review_package(task, principal=p, commit=COMMIT)


@pytest.mark.parametrize("bad", ["abc", "6D881462EAD000455EDBA17C5BA60D05F548BCFE", 5, "0" * 39])
def test_package_rejects_a_malformed_commit(world, bad):
    svc, task = world
    with pytest.raises(ValueError):
        svc.build_research_review_package(task, principal=session("alice"), commit=bad)


# ---- synthetic review ---------------------------------------------------------------------------------------------
def test_synthetic_review_is_labelled_and_never_independent(world):
    svc, task = world
    pkg = package_of(svc, task)
    receipt = rr.synthetic_review(svc, pkg)
    assert receipt["review_kind"] == "SYNTHETIC" and receipt["independence"] == "SYNTHETIC_ONLY"
    assert receipt["reviewer"]["subject_id"] == SYNTHETIC_REVIEWER_ID and receipt["verdict"] == "APPROVE"
    assert all(receipt["criteria_results"].values()) and any("not an independent review" in r for r in receipt["reasons"])
    done = svc.apply_research_review(task, receipt)
    rec = svc.queue.get(task)
    assert done["state"] == "PROPOSAL_ACCEPTED" and done["changed"] is True and done["independence"] == "SYNTHETIC_ONLY"
    assert rec["review_receipt"]["receipt_digest"] == receipt["receipt_digest"]
    assert rec["proposal_decision"]["receipt_digest"] == receipt["receipt_digest"]
    ev = events(svc, task, "APPROVAL_GRANTED")
    assert len(ev) == 1 and ev[0]["payload"]["receipt_digest"] == receipt["receipt_digest"]
    assert ev[0]["payload"]["independence"] == "SYNTHETIC_ONLY" and ev[0]["payload"]["execution_authorized"] is False


def test_accepting_never_authorizes_execution(world):
    svc, task = world
    svc.apply_research_review(task, rr.synthetic_review(svc, package_of(svc, task)))
    rec = svc.queue.get(task)
    assert rec["action_params"]["execution_authorized"] is False and rec["result_packet"]["files_changed"] == []
    assert svc.queue.claim_next("worker") is None
    assert svc.read_research_extraction(task, principal=session("alice"))["execution_authorized"] is False


def test_apply_is_idempotent_even_when_the_receipt_is_reissued(world):
    svc, task = world
    pkg = package_of(svc, task)
    first = rr.synthetic_review(svc, pkg)
    assert svc.apply_research_review(task, first)["changed"] is True
    again = svc.apply_research_review(task, first)
    time.sleep(0.01)
    reissued = rr.synthetic_review(svc, pkg)
    assert reissued["issued_at"] != first["issued_at"] and reissued["receipt_digest"] == first["receipt_digest"]
    assert svc.apply_research_review(task, reissued)["changed"] is False and again["changed"] is False
    assert len(events(svc, task, "APPROVAL_GRANTED")) == 1


def test_synthetic_review_rejects_a_proposal_changed_after_packaging(world):
    svc, task = world
    pkg = package_of(svc, task)
    data = svc.queue._load()
    data[task]["action_params"]["extraction"]["selections"][0]["quote"] = "invented"
    svc.queue._save(data)
    receipt = rr.synthetic_review(svc, pkg)
    assert receipt["verdict"] == "REJECT"
    failed = {k for k, v in receipt["criteria_results"].items() if not v}
    assert {"C0_PACKAGE_CURRENT", "C1_SOURCE_BOUND", "C4_SEAL_INTACT"} <= failed
    with pytest.raises((ValueError, AssertionError)):
        svc.apply_research_review(task, receipt)
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL" and not events(svc, task, "APPROVAL_REJECTED")


# ---- authenticated reviewer, role separation ----------------------------------------------------------------------
def reviewer(user, state=None, kinds=("research_review",)):
    return session(user, state, kinds)


def test_principal_review_by_a_distinct_authenticated_reviewer(world):
    svc, task = world
    pkg = package_of(svc, task)
    bob = reviewer("bob")
    receipt = rr.review_as_principal(pkg, bob, verdict="APPROVE", reasons=["quotes match the source"],
                                     criteria_results={k: True for k in rr.ACCEPTANCE_CRITERIA})
    assert receipt["review_kind"] == "PRINCIPAL" and receipt["independence"] == "AUTHENTICATED_DISTINCT_PRINCIPAL"
    assert receipt["reviewer"]["subject_id"] == "bob"
    assert svc.apply_research_review(task, receipt, reviewer=bob)["state"] == "PROPOSAL_ACCEPTED"


def test_reject_path_records_a_rejection(world):
    svc, task = world
    pkg = package_of(svc, task)
    bob = reviewer("bob")
    receipt = rr.review_as_principal(pkg, bob, verdict="REJECT", reasons=["scope unclear"],
                                     criteria_results={"C1_SOURCE_BOUND": True, "C5_SCOPE": False})
    assert svc.apply_research_review(task, receipt, reviewer=bob)["state"] == "PROPOSAL_REJECTED"
    assert len(events(svc, task, "APPROVAL_REJECTED")) == 1 and not events(svc, task, "APPROVAL_GRANTED")


def test_self_approval_is_refused_at_creation_and_at_apply(world):
    svc, task = world
    pkg = package_of(svc, task)
    alice = reviewer("alice")
    with pytest.raises(PermissionError, match="self approval"):
        rr.review_as_principal(pkg, alice, verdict="APPROVE", reasons=["mine"],
                               criteria_results={k: True for k in rr.ACCEPTANCE_CRITERIA})
    identity = {"subject_id": "alice", "tenant_id": alice.tenant_id, "proof_kind": alice.proof_kind, "proof_id": alice.proof_id}
    forged = rr._receipt(pkg, reviewer=identity, verdict="APPROVE", reasons=["mine"],
                         criteria={k: True for k in rr.ACCEPTANCE_CRITERIA}, kind="PRINCIPAL")
    with pytest.raises(PermissionError, match="self approval"):
        svc.apply_research_review(task, forged, reviewer=alice)
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL" and not events(svc, task, "APPROVAL_GRANTED")


def test_a_principal_receipt_needs_the_presented_live_principal(world):
    svc, task = world
    pkg = package_of(svc, task)
    bob = reviewer("bob")
    receipt = rr.review_as_principal(pkg, bob, verdict="APPROVE", reasons=["ok"],
                                     criteria_results={k: True for k in rr.ACCEPTANCE_CRITERIA})
    with pytest.raises(PermissionError):
        svc.apply_research_review(task, receipt)                                   # nobody presented
    with pytest.raises(PermissionError):
        svc.apply_research_review(task, receipt, reviewer=reviewer("carol"))       # somebody else presented
    with pytest.raises(PermissionError):
        svc.apply_research_review(task, receipt, reviewer=reviewer("bob", kinds=("vault",)))   # no review scope
    revoked = {}
    live = reviewer("bob", revoked)
    revoked["revoked"] = True
    with pytest.raises(AdmissionDenied):
        svc.apply_research_review(task, receipt, reviewer=live)                    # revoked after issuing
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"


def test_a_synthetic_receipt_takes_no_principal_and_review_needs_a_session(world):
    svc, task = world
    pkg = package_of(svc, task)
    with pytest.raises(PermissionError):
        svc.apply_research_review(task, rr.synthetic_review(svc, pkg), reviewer=reviewer("bob"))
    for bad in (None, "bob", object()):
        with pytest.raises(PermissionError):
            rr.review_as_principal(pkg, bad, verdict="APPROVE", reasons=["x"], criteria_results={"C1_SOURCE_BOUND": True})


# ---- forged or stale receipts -------------------------------------------------------------------------------------
def _approved(svc, task):
    return rr.synthetic_review(svc, package_of(svc, task))


@pytest.mark.parametrize("mutation", ["verdict", "reasons", "criteria", "fingerprint_redigested", "content_redigested",
                                      "task_redigested", "extra_key", "missing_key", "bad_kind", "approve_with_failed"])
def test_forged_or_stale_receipts_are_refused(world, mutation):
    svc, task = world
    r = _approved(svc, task)
    if mutation == "verdict":
        r["verdict"] = "REJECT"
    elif mutation == "reasons":
        r["reasons"] = ["changed"]
    elif mutation == "criteria":
        r["criteria_results"]["C1_SOURCE_BOUND"] = False
    elif mutation == "fingerprint_redigested":
        r["proposal_fingerprint"] = "0" * 64
        r["receipt_digest"] = receipt_digest(r)
    elif mutation == "content_redigested":
        r["content_digest"] = "1" * 64
        r["receipt_digest"] = receipt_digest(r)
    elif mutation == "task_redigested":
        r["task_id"] = "OTHER"
        r["receipt_digest"] = receipt_digest(r)
    elif mutation == "extra_key":
        r["authorized"] = True
    elif mutation == "missing_key":
        del r["reasons"]
    elif mutation == "bad_kind":
        r["review_kind"] = "INDEPENDENT"
    elif mutation == "approve_with_failed":
        r["criteria_results"]["C1_SOURCE_BOUND"] = False
        r["receipt_digest"] = receipt_digest(r)
    with pytest.raises((ValueError, AssertionError, PermissionError)):
        svc.apply_research_review(task, r)
    rec = svc.queue.get(task)
    assert rec["state"] == "WAITING_APPROVAL" and "review_receipt" not in rec and not events(svc, task, "APPROVAL_GRANTED")


def test_a_second_different_decision_never_rewrites_the_first(world):
    svc, task = world
    pkg = package_of(svc, task)
    svc.apply_research_review(task, rr.synthetic_review(svc, pkg))
    bob = reviewer("bob")
    reject = rr.review_as_principal(pkg, bob, verdict="REJECT", reasons=["changed my mind"],
                                    criteria_results={"C5_SCOPE": False})
    with pytest.raises(AssertionError):
        svc.apply_research_review(task, reject, reviewer=bob)
    rec = svc.queue.get(task)
    assert rec["state"] == "PROPOSAL_ACCEPTED" and rec["review_receipt"]["verdict"] == "APPROVE"
    assert not events(svc, task, "APPROVAL_REJECTED")


def test_a_legacy_decision_without_a_receipt_is_not_overwritten(world):
    svc, task = world
    pkg = package_of(svc, task)
    svc.queue.decide_accept_only(task, "APPROVE")
    with pytest.raises(AssertionError, match="different receipt"):
        svc.apply_research_review(task, rr.synthetic_review(svc, pkg))
    assert "review_receipt" not in svc.queue.get(task)


def test_decision_and_receipt_are_one_transaction(world, monkeypatch):
    svc, task = world
    receipt = rr.synthetic_review(svc, package_of(svc, task))
    original = svc.queue.transition

    def boom(*a, **k):
        raise RuntimeError("storage failure")
    monkeypatch.setattr(svc.queue, "transition", boom)
    with pytest.raises(RuntimeError):
        svc.apply_research_review(task, receipt)
    monkeypatch.setattr(svc.queue, "transition", original)
    rec = svc.queue.get(task)
    assert rec["state"] == "WAITING_APPROVAL" and "review_receipt" not in rec and "proposal_decision" not in rec
    assert svc.apply_research_review(task, receipt)["changed"] is True


def test_a_crash_after_the_decision_is_repaired_by_a_repeat(world, monkeypatch):
    svc, task = world
    receipt = rr.synthetic_review(svc, package_of(svc, task))
    original = svc.ledger.append_once

    def die(*a, **k):
        raise RuntimeError("process stopped before the ledger write")
    monkeypatch.setattr(svc.ledger, "append_once", die)
    with pytest.raises(RuntimeError):
        svc.apply_research_review(task, receipt)
    assert svc.queue.get(task)["state"] == "PROPOSAL_ACCEPTED" and not events(svc, task, "APPROVAL_GRANTED")
    monkeypatch.setattr(svc.ledger, "append_once", original)
    assert svc.apply_research_review(task, receipt)["changed"] is False
    assert len(events(svc, task, "APPROVAL_GRANTED")) == 1
    svc.apply_research_review(task, receipt)
    assert len(events(svc, task, "APPROVAL_GRANTED")) == 1


def test_the_existing_jarvis_approval_path_repairs_a_missing_event_too(world, monkeypatch):
    svc, task = world
    message = {"message_id": "m1", "conversation_id": "c1", "user_id": "alice"}
    original = svc.ledger.append_once
    monkeypatch.setattr(svc.ledger, "append_once", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(RuntimeError):
        svc._decide_accept_only(message, task, svc.queue.get(task), "APPROVE")
    assert svc.queue.get(task)["state"] == "PROPOSAL_ACCEPTED" and not events(svc, task, "APPROVAL_GRANTED")
    monkeypatch.setattr(svc.ledger, "append_once", original)
    svc._decide_accept_only(message, task, svc.queue.get(task), "APPROVE")
    svc._decide_accept_only(message, task, svc.queue.get(task), "APPROVE")
    assert len(events(svc, task, "APPROVAL_GRANTED")) == 1


# ---- receipt contract ---------------------------------------------------------------------------------------------
def test_validate_receipt_rejects_non_receipts():
    for bad in (None, [], {}, "x", {"schema": "RESEARCH_REVIEW_RECEIPT_V1"}):
        with pytest.raises(ValueError):
            validate_receipt(bad)


def test_the_package_has_no_secret_material(world):
    svc, task = world
    text = json.dumps(package_of(svc, task)).lower()
    for needle in ("token", "secret", "password", "cookie"):
        assert needle not in text


# ---- gaps closed after the first mutation round ------------------------------------------------------------------
def test_a_synthetic_receipt_must_carry_the_synthetic_identity(world):
    svc, task = world
    pkg = package_of(svc, task)
    crit = {k: True for k in rr.ACCEPTANCE_CRITERIA}
    who = {"subject_id": "bob", "tenant_id": "t", "proof_kind": "SESSION", "proof_id": "p"}
    with pytest.raises(ValueError):                               # a named person cannot be filed as SYNTHETIC
        rr._receipt(pkg, reviewer=who, verdict="APPROVE", reasons=["x"], criteria=crit, kind="SYNTHETIC")
    synthetic = dict(who, subject_id=SYNTHETIC_REVIEWER_ID, proof_kind="SYNTHETIC")
    with pytest.raises(ValueError):                               # the synthetic identity cannot be filed as PRINCIPAL
        rr._receipt(pkg, reviewer=synthetic, verdict="APPROVE", reasons=["x"], criteria=crit, kind="PRINCIPAL")


def test_a_change_outside_the_seal_is_still_detected(world):
    svc, task = world
    pkg = package_of(svc, task)
    receipt = rr.synthetic_review(svc, pkg)
    data = svc.queue._load()
    data[task]["retry_count"] = 3                                 # not covered by the proposal seal, but part of the mission binding
    svc.queue._save(data)
    with pytest.raises(ValueError, match="does not match"):
        svc.apply_research_review(task, receipt)
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"


def test_synthetic_review_flags_an_execution_authorization(world):
    svc, task = world
    pkg = package_of(svc, task)
    data = svc.queue._load()
    data[task]["action_params"]["execution_authorized"] = True
    svc.queue._save(data)
    receipt = rr.synthetic_review(svc, pkg)
    assert receipt["verdict"] == "REJECT" and receipt["criteria_results"]["C3_NO_EXECUTION"] is False


def test_the_queue_itself_refuses_a_receipt_not_bound_to_the_proposal(world):
    svc, task = world
    receipt = rr.synthetic_review(svc, package_of(svc, task))
    other = dict(receipt, proposal_fingerprint="2" * 64)
    other["receipt_digest"] = receipt_digest(other)
    with pytest.raises(AssertionError, match="not bound"):
        svc.queue.decide_accept_only_bound(task, "APPROVE", other)
    with pytest.raises(AssertionError, match="verdict"):
        svc.queue.decide_accept_only_bound(task, "REJECT", receipt)
    with pytest.raises(AssertionError, match="invalid review receipt"):
        svc.queue.decide_accept_only_bound(task, "APPROVE", dict(receipt, reasons=[]))
    with pytest.raises(AssertionError):
        svc.queue.decide_accept_only_bound(task, "MAYBE", receipt)
    wrong_task = dict(receipt, task_id="OTHER")
    wrong_task["receipt_digest"] = receipt_digest(wrong_task)
    with pytest.raises(AssertionError, match="not bound"):
        svc.queue.decide_accept_only_bound(task, "APPROVE", wrong_task)
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"


def test_the_independence_label_cannot_be_forged(world):
    svc, task = world
    receipt = rr.synthetic_review(svc, package_of(svc, task))
    forged = dict(receipt, independence="AUTHENTICATED_DISTINCT_PRINCIPAL")
    forged["receipt_digest"] = receipt_digest(forged)
    with pytest.raises(ValueError):
        validate_receipt(forged)
    with pytest.raises(ValueError):
        svc.apply_research_review(task, forged)
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"


def test_a_task_created_by_the_synthetic_reviewer_cannot_be_approved_synthetically(tmp_path):
    svc, task = make_world(tmp_path, user=SYNTHETIC_REVIEWER_ID)
    receipt = rr.synthetic_review(svc, package_of(svc, task, user=SYNTHETIC_REVIEWER_ID))
    with pytest.raises(PermissionError, match="self approval"):
        svc.apply_research_review(task, receipt)
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"
