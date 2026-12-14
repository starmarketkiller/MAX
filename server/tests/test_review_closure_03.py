"""COR-21/22: the whole approval surface of an ACCEPT_ONLY proposal, not just the new path. Synthetic fixtures only.

Reproduced holes before the delta (see the A03 report): decide_accept_only() and a bare transition() could approve without a
receipt; transition() could attach any dict as review_receipt; annotate() could rewrite a recorded decision."""
import copy
import threading

import pytest

from jarvis_v1.service import JarvisService  # noqa: F401 - first: puts the `core` package on sys.path
from jarvis_v1 import research_review as rr
from test_research_review_01 import COMMIT, events, make_world, package_of, reviewer, session

CRIT = {k: True for k in rr.ACCEPTANCE_CRITERIA}
PROTECTED_DECISION_STATES = ("PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED")


def bind(svc):
    svc.queue.decision_mode = "RECEIPT_BOUND"


@pytest.fixture
def bound(tmp_path):
    return make_world(tmp_path / "bound", before_finalize=bind)


@pytest.fixture
def legacy(tmp_path):
    return make_world(tmp_path / "legacy")


def approve_by(svc, task, user="bob"):
    bob = reviewer(user)
    receipt = rr.review_as_principal(package_of(svc, task), bob, verdict="APPROVE", reasons=["quotes match"], criteria_results=CRIT)
    return receipt, bob


def snapshot(svc, task):
    return copy.deepcopy(svc.queue.get(task))


# ------------------------------------------------------------------ the mode
def test_mode_is_stamped_at_creation_and_cannot_be_downgraded(bound, legacy):
    assert bound[0].queue.get(bound[1])["decision_mode"] == "RECEIPT_BOUND"
    assert legacy[0].queue.get(legacy[1])["decision_mode"] == "LEGACY_UNBOUND"
    svc, task = bound
    before = snapshot(svc, task)
    with pytest.raises(AssertionError, match="immutable"):
        svc.queue.annotate(task, decision_mode="LEGACY_UNBOUND")
    with pytest.raises(AssertionError, match="immutable"):
        svc.queue.transition(task, "CANCELLED", decision_mode="LEGACY_UNBOUND")
    assert snapshot(svc, task) == before


def test_unknown_mode_is_refused(tmp_path):
    with pytest.raises(AssertionError, match="unknown decision mode"):
        make_world(tmp_path, before_finalize=lambda svc: setattr(svc.queue, "decision_mode", "WHATEVER"))


# ------------------------------------------------------------------ every alternative path is closed on a bound proposal
def test_legacy_decision_path_is_refused_on_a_bound_proposal(bound):
    svc, task = bound
    before = snapshot(svc, task)
    for action in ("APPROVE", "REJECT"):
        with pytest.raises(AssertionError, match="decide_accept_only_bound"):
            svc.queue.decide_accept_only(task, action)
    assert snapshot(svc, task) == before and not events(svc, task, "APPROVAL_GRANTED")


@pytest.mark.parametrize("target", PROTECTED_DECISION_STATES)
@pytest.mark.parametrize("variant", ["bare", "decision_only", "forged_receipt_only", "both_forged"])
def test_generic_transition_cannot_decide_a_bound_proposal(bound, target, variant):
    svc, task = bound
    before = snapshot(svc, task)
    forged = {"schema": "RESEARCH_REVIEW_RECEIPT_V1", "task_id": task, "verdict": "APPROVE", "receipt_digest": "0" * 64}
    decision = {"action": "APPROVE" if target == "PROPOSAL_ACCEPTED" else "REJECT", "decided_at": "now", "receipt_digest": "0" * 64}
    updates = {"bare": {}, "decision_only": {"proposal_decision": decision}, "forged_receipt_only": {"review_receipt": forged},
               "both_forged": {"proposal_decision": decision, "review_receipt": forged}}[variant]
    with pytest.raises(AssertionError):
        svc.queue.transition(task, target, **updates)
    assert snapshot(svc, task) == before


def test_a_receipt_cannot_be_planted_before_the_decision_in_either_mode(bound, legacy):
    for svc, task in (bound, legacy):
        before = snapshot(svc, task)
        for key in ("review_receipt", "proposal_decision"):
            with pytest.raises(AssertionError, match="immutable"):
                svc.queue.annotate(task, **{key: {"x": 1}})
        assert snapshot(svc, task) == before


def test_a_receipt_for_another_proposal_is_refused(bound, tmp_path):
    svc, task = bound
    other_svc, other = make_world(tmp_path / "other", task="TASK_OTHER", before_finalize=bind)
    receipt, _ = approve_by(other_svc, other)
    before = snapshot(svc, task)
    with pytest.raises(AssertionError, match="not bound|does not justify"):
        svc.queue.decide_accept_only_bound(task, "APPROVE", receipt)
    assert snapshot(svc, task) == before


def test_a_synthetic_review_cannot_approve_a_bound_proposal(bound):
    svc, task = bound
    receipt = rr.synthetic_review(svc, package_of(svc, task))
    assert receipt["verdict"] == "APPROVE" and receipt["review_kind"] == "SYNTHETIC"
    before = snapshot(svc, task)
    with pytest.raises(AssertionError, match="synthetic review cannot approve"):
        svc.apply_research_review(task, receipt)
    assert snapshot(svc, task) == before and not events(svc, task, "APPROVAL_GRANTED")


def test_the_creator_cannot_be_the_reviewer_even_when_the_service_layer_is_bypassed(bound):
    svc, task = bound
    alice = reviewer("alice")
    pkg = package_of(svc, task)
    identity = {"subject_id": "alice", "tenant_id": alice.tenant_id, "proof_kind": alice.proof_kind, "proof_id": alice.proof_id}
    forged = rr._receipt(pkg, reviewer=identity, verdict="APPROVE", reasons=["mine"], criteria=CRIT, kind="PRINCIPAL")
    before = snapshot(svc, task)
    with pytest.raises(AssertionError, match="self approval"):
        svc.queue.decide_accept_only_bound(task, "APPROVE", forged)          # straight to the queue
    assert snapshot(svc, task) == before


# ------------------------------------------------------------------ the legitimate path and what it records
def test_independent_principal_approval_passes_and_records_its_kind(bound):
    svc, task = bound
    receipt, bob = approve_by(svc, task)
    done = svc.apply_research_review(task, receipt, reviewer=bob)
    rec = svc.queue.get(task)
    assert done["state"] == "PROPOSAL_ACCEPTED" and rec["proposal_decision"]["independence"] == "AUTHENTICATED_DISTINCT_PRINCIPAL"
    assert rec["proposal_decision"]["review_kind"] == "PRINCIPAL" and rec["action_params"]["execution_authorized"] is False
    assert len(events(svc, task, "APPROVAL_GRANTED")) == 1


def test_decision_and_receipt_are_immutable_after_the_decision(bound):
    svc, task = bound
    receipt, bob = approve_by(svc, task)
    svc.apply_research_review(task, receipt, reviewer=bob)
    before = snapshot(svc, task)
    for key, val in (("review_receipt", {"x": 1}), ("proposal_decision", {"action": "REJECT"})):
        with pytest.raises(AssertionError, match="immutable"):
            svc.queue.annotate(task, **{key: val})
    with pytest.raises(AssertionError):
        svc.queue.transition(task, "PROPOSAL_REJECTED")
    assert snapshot(svc, task) == before


def test_replay_is_a_noop_and_a_different_receipt_after_the_decision_is_refused(bound):
    svc, task = bound
    receipt, bob = approve_by(svc, task)
    assert svc.apply_research_review(task, receipt, reviewer=bob)["changed"] is True
    assert svc.apply_research_review(task, receipt, reviewer=bob)["changed"] is False
    carol = reviewer("carol")
    reject = rr.review_as_principal(package_of(svc, task), carol, verdict="REJECT", reasons=["no"], criteria_results={"C5_SCOPE": False})
    before = snapshot(svc, task)
    with pytest.raises(AssertionError):
        svc.apply_research_review(task, reject, reviewer=carol)
    assert snapshot(svc, task) == before and len(events(svc, task, "APPROVAL_GRANTED")) == 1 and not events(svc, task, "APPROVAL_REJECTED")


def test_a_tampered_receipt_is_refused(bound):
    svc, task = bound
    receipt, bob = approve_by(svc, task)
    for field, value in (("verdict", "REJECT"), ("review_kind", "SYNTHETIC"), ("proposal_fingerprint", "f" * 64)):
        bad = dict(receipt, **{field: value})
        with pytest.raises((AssertionError, ValueError, PermissionError)):
            svc.apply_research_review(task, bad, reviewer=bob)
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"


def test_concurrent_conflicting_decisions_have_exactly_one_winner(bound):
    svc, task = bound
    pkg = package_of(svc, task)
    bob, carol = reviewer("bob"), reviewer("carol")
    yes = rr.review_as_principal(pkg, bob, verdict="APPROVE", reasons=["ok"], criteria_results=CRIT)
    no = rr.review_as_principal(pkg, carol, verdict="REJECT", reasons=["no"], criteria_results={"C5_SCOPE": False})
    barrier, outcome = threading.Barrier(2), {}

    def go(name, receipt, who):
        barrier.wait()
        try:
            outcome[name] = svc.apply_research_review(task, receipt, reviewer=who)["state"]
        except Exception as exc:                                              # noqa: BLE001 - the loser is expected to fail
            outcome[name] = type(exc).__name__

    threads = [threading.Thread(target=go, args=a) for a in (("yes", yes, bob), ("no", no, carol))]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    rec = svc.queue.get(task)
    winners = [k for k, v in outcome.items() if v in PROTECTED_DECISION_STATES]
    assert len(winners) == 1 and rec["state"] in PROTECTED_DECISION_STATES
    assert rec["review_receipt"]["receipt_digest"] == (yes if winners == ["yes"] else no)["receipt_digest"]
    assert len(events(svc, task, "APPROVAL_GRANTED")) + len(events(svc, task, "APPROVAL_REJECTED")) == 1


# ------------------------------------------------------------------ surface: nothing else reaches a decision
def test_no_other_queue_method_can_move_or_rewrite_a_waiting_bound_proposal(bound):
    svc, task = bound
    before = snapshot(svc, task)
    assert svc.queue.claim_next("worker") is None
    svc.queue.try_promote(task)
    svc.queue.recover_orphaned_running("worker")
    assert snapshot(svc, task) == before


def test_legacy_mode_stays_possible_but_is_labelled_and_cannot_carry_a_forged_receipt(legacy):
    svc, task = legacy
    forged = {"schema": "RESEARCH_REVIEW_RECEIPT_V1", "task_id": task, "verdict": "APPROVE", "receipt_digest": "0" * 64}
    with pytest.raises(AssertionError, match="invalid review receipt"):
        svc.queue.transition(task, "PROPOSAL_ACCEPTED", review_receipt=forged, proposal_decision={"action": "APPROVE", "receipt_digest": "0" * 64})
    assert svc.queue.get(task)["state"] == "WAITING_APPROVAL"
    rec, changed = svc.queue.decide_accept_only(task, "APPROVE")
    assert changed is True and rec["proposal_decision"]["decision_basis"] == "LEGACY_UNBOUND" and "review_receipt" not in rec


# ------------------------------------------------------------------ binding facets that must each be enforced alone
def test_a_receipt_with_a_valid_digest_but_another_fingerprint_is_refused_by_the_queue(bound):
    from core.review_receipt import receipt_digest
    svc, task = bound
    receipt, _ = approve_by(svc, task)
    other = dict(receipt, proposal_fingerprint="a" * 64)
    other["receipt_digest"] = receipt_digest(other)                 # internally consistent, bound to another proposal
    before = snapshot(svc, task)
    with pytest.raises(AssertionError, match="not bound"):
        svc.queue.decide_accept_only_bound(task, "APPROVE", other)
    assert snapshot(svc, task) == before


def test_a_receipt_bound_to_another_fingerprint_is_refused_by_the_generic_transition_too(legacy):
    from core.review_receipt import receipt_digest
    svc, task = legacy
    receipt, _ = approve_by(svc, task)
    other = dict(receipt, proposal_fingerprint="b" * 64)
    other["receipt_digest"] = receipt_digest(other)
    before = snapshot(svc, task)
    with pytest.raises(AssertionError, match="not bound"):
        svc.queue.transition(task, "PROPOSAL_ACCEPTED", review_receipt=other,
                             proposal_decision={"action": "APPROVE", "receipt_digest": other["receipt_digest"]})
    assert snapshot(svc, task) == before


def test_a_receipt_cannot_justify_the_opposite_decision_through_the_generic_transition(legacy):
    svc, task = legacy
    receipt, _ = approve_by(svc, task)                              # APPROVE receipt
    before = snapshot(svc, task)
    with pytest.raises(AssertionError, match="does not justify"):
        svc.queue.transition(task, "PROPOSAL_REJECTED", review_receipt=receipt,
                             proposal_decision={"action": "REJECT", "receipt_digest": receipt["receipt_digest"]})
    with pytest.raises(AssertionError, match="does not justify"):
        svc.queue.transition(task, "PROPOSAL_ACCEPTED", review_receipt=receipt,
                             proposal_decision={"action": "APPROVE", "receipt_digest": "0" * 64})
    assert snapshot(svc, task) == before
