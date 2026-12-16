"""TC-05 / E - the bridge finalisation is fenced to the CURRENT pickup (VEGETA TC04: 'finalizzazione non vincolata atomicamente al pickup corrente').
Real queue, real ledger, real bridge; the EFFECT is a stub that moves the real queue record exactly like accept_local_bridge_result does. No model, no network."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import dispatch_admission as da  # noqa: E402
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1  # noqa: E402
from test_bridge_authority_tc02 import CAP, build, job, state, waiting  # noqa: E402

TASK = "TASK_F1"


class Effect:
    """Stands in for orchestrator.accept_local_bridge_result: same preconditions (WAITING_PROVIDER), same destination state, optional fault AFTER the effect."""

    def __init__(self, orch, *, then=None, fail_before=None, with_receipt=True):
        self.orch, self.calls, self.then, self.fail_before, self.with_receipt = orch, 0, then, fail_before, with_receipt

    def __call__(self, task_id, **kwargs):
        self.calls += 1
        if self.fail_before is not None:
            raise self.fail_before
        if self.orch.queue.get(task_id)["state"] != "WAITING_PROVIDER":
            raise AssertionError("local bridge result requires WAITING_PROVIDER")
        # TC-06: like the real orchestrator, the exact receipt is written by the SAME transition that applies the result.
        # with_receipt=False simulates a legacy/other path that applied the result without one (it must never be reconciled as delivered).
        extra = {"bridge_receipt": dict(kwargs["receipt"], applied_state="COMPLETED")} if self.with_receipt and kwargs.get("receipt") else {}
        self.orch.queue.transition(task_id, "COMPLETED", local_bridge={"status": "COMPLETED", "bridge_id": kwargs.get("bridge_id")}, **extra)
        if self.then is not None:
            self.then()
        return self.orch.queue.get(task_id)


def delivered(orch, task_id=TASK):
    return [e for e in orch.ledger.read_all() if e.get("event_type") == "RESULT_DELIVERED" and e.get("task_id") == task_id]


@pytest.fixture
def world(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, TASK)
    lease = bridge.claim("pc-1", [CAP])["lease"]
    return orch, bridge, lease, tmp_path


def expire(bridge, task_id=TASK):
    with bridge._txn():
        data = bridge._load()
        data["jobs"][task_id]["lease"]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        bridge._save(data)


# ---- the normal path is unchanged ------------------------------------------------------------------------------------------------------
def test_a_normal_submission_completes_once_and_leaves_no_marker(world, monkeypatch):
    orch, bridge, lease, _ = world
    effect = Effect(orch)
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    out = bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert out["state"] == "COMPLETED" and effect.calls == 1
    j = job(bridge, TASK)
    assert j["status"] == "COMPLETED" and j["lease"] is None and j.get("finalizing") is None and j["result_id"] == "r1"
    assert len(delivered(orch)) == 1


def test_a_second_submission_of_the_same_result_is_idempotent(world, monkeypatch):
    orch, bridge, lease, _ = world
    effect = Effect(orch)
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert effect.calls == 1 and len(delivered(orch)) == 1
    with pytest.raises(PermissionError, match="different payload"):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "OTHER", {})


# ---- while the effect is in commit, the pickup cannot be taken from underneath it --------------------------------------------------------
def test_during_the_effect_the_job_is_in_commit_and_nothing_can_displace_it(world, monkeypatch):
    orch, bridge, lease, _ = world
    seen = {}

    def during():
        seen["status"] = job(bridge, TASK)["status"]
        seen["job_status"] = bridge.job_status(TASK)
        seen["revoke"] = bridge.revoke_pickup(TASK, "TOO_LATE")
        expire(bridge)                                            # the lease runs out while the effect is being applied
        bridge.heartbeat("pc-2", [CAP])
        seen["second_claim"] = bridge.claim("pc-2", [CAP])
        for name, call in (("renew", lambda: bridge.renew(TASK, "pc-1", lease["token"])),
                           ("fail", lambda: bridge.report_failure(TASK, "pc-1", lease["token"], "X"))):
            with pytest.raises(PermissionError):
                call()
            seen[name] = "refused"

    effect = Effect(orch, then=during)
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert seen == {"status": "FINALIZING", "job_status": "FINALIZING", "revoke": False, "second_claim": None, "renew": "refused", "fail": "refused"}
    assert job(bridge, TASK)["status"] == "COMPLETED" and effect.calls == 1 and len(delivered(orch)) == 1
    assert "FINALIZING" in LocalAgentBridgeV1.ACTIVE_JOB_STATES


# ---- an effect that was rejected hands the pickup back exactly as before -------------------------------------------------------------------
def test_a_rejected_result_returns_the_job_to_leased_with_the_same_token(world, monkeypatch):
    orch, bridge, lease, _ = world
    monkeypatch.setattr(orch, "accept_local_bridge_result", Effect(orch, fail_before=AssertionError("local bridge verifier receipt rejected")))
    with pytest.raises(AssertionError, match="rejected"):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "bad", {})
    j = job(bridge, TASK)
    assert j["status"] == "LEASED" and j.get("finalizing") is None and j["lease"]["token"] == lease["token"] and delivered(orch) == []
    monkeypatch.setattr(orch, "accept_local_bridge_result", Effect(orch))
    assert bridge.submit_result(TASK, "pc-1", lease["token"], "r2", "good", {})["state"] == "COMPLETED"


def test_an_unexpected_error_before_any_effect_also_hands_the_job_back(world, monkeypatch):
    orch, bridge, lease, _ = world
    monkeypatch.setattr(orch, "accept_local_bridge_result", Effect(orch, fail_before=RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "x", {})
    assert job(bridge, TASK)["status"] == "LEASED"


# ---- a crash AFTER the effect: replay and reconciliation ---------------------------------------------------------------------------------------
def crash_after_effect(world, monkeypatch):
    orch, bridge, lease, tmp = world
    effect = Effect(orch, then=lambda: (_ for _ in ()).throw(OSError("process died after the effect")))
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    with pytest.raises(OSError):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert job(bridge, TASK)["status"] == "FINALIZING" and orch.queue.get(TASK)["state"] == "COMPLETED" and delivered(orch) == []
    return effect


def test_replay_of_the_same_intent_completes_without_applying_the_effect_twice(world, monkeypatch):
    orch, bridge, lease, _ = world
    effect = crash_after_effect(world, monkeypatch)
    out = bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert out["state"] == "COMPLETED" and effect.calls == 1
    assert job(bridge, TASK)["status"] == "COMPLETED" and len(delivered(orch)) == 1


@pytest.mark.parametrize("args,match", [(("pc-1", "TOKEN", "r1", "text"), "another result"),
                                         (("pc-1", None, "r9", "text"), "another result"),
                                         (("pc-1", None, "r1", "OTHER"), "another result"),
                                         (("pc-2", None, "r1", "text"), "another result")])
def test_only_the_same_intent_may_resume(world, monkeypatch, args, match):
    orch, bridge, lease, _ = world
    crash_after_effect(world, monkeypatch)
    bridge_id, token, result_id, text = args
    with pytest.raises(PermissionError, match=match):
        bridge.submit_result(TASK, bridge_id, token or lease["token"], result_id, text, {})
    assert job(bridge, TASK)["status"] == "FINALIZING" and delivered(orch) == []


def test_reconciliation_after_a_restart_completes_exactly_once_and_is_idempotent(world, monkeypatch):
    orch, bridge, lease, tmp = world
    crash_after_effect(world, monkeypatch)
    restarted = LocalAgentBridgeV1(orch, state_path=tmp / "bridge.json", secret="s" * 48)      # a new instance over the same persisted state
    assert restarted.reconcile_finalizing() == {"completed": 1, "reverted": 0, "revoked": 0, "undecided": 0, "unverified": 0}
    j = job(restarted, TASK)
    assert j["status"] == "COMPLETED" and j["reconciled"] is True and j["result_id"] == "r1" and len(delivered(orch)) == 1
    assert restarted.reconcile_finalizing() == {"completed": 0, "reverted": 0, "revoked": 0, "undecided": 0, "unverified": 0}
    assert len(delivered(orch)) == 1


def test_reconciliation_of_an_intent_whose_effect_never_happened_hands_the_pickup_back(world):
    orch, bridge, lease, _ = world
    with bridge._txn():
        data = bridge._load()
        data["jobs"][TASK]["status"] = "FINALIZING"
        data["jobs"][TASK]["finalizing"] = {"claim_id": lease["claim_id"], "attempt": 1, "bridge_id": "pc-1", "result_id": "r1", "digest": "d" * 64, "since": "x"}
        bridge._save(data)
    assert bridge.reconcile_finalizing()["reverted"] == 1
    j = job(bridge, TASK)
    assert j["status"] == "LEASED" and j.get("finalizing") is None and delivered(orch) == []


def test_reconciliation_never_reports_delivery_when_the_task_went_elsewhere(world):
    orch, bridge, lease, _ = world
    orch.queue.transition(TASK, "BLOCKED", reason="owner cancelled")
    with bridge._txn():
        data = bridge._load()
        data["jobs"][TASK]["status"] = "FINALIZING"
        data["jobs"][TASK]["finalizing"] = {"claim_id": lease["claim_id"], "attempt": 1, "bridge_id": "pc-1", "result_id": "r1", "digest": "d" * 64, "since": "x"}
        bridge._save(data)
    assert bridge.reconcile_finalizing()["revoked"] == 1
    assert job(bridge, TASK)["status"] == "REVOKED" and delivered(orch) == []


def test_an_undecidable_intent_is_left_alone_and_counted(world):
    orch, bridge, lease, _ = world
    with bridge._txn():
        data = bridge._load()
        ghost = dict(data["jobs"][TASK], task_id="GHOST", status="FINALIZING", finalizing={"result_id": "r1", "digest": "d", "bridge_id": "pc-1"})
        data["jobs"]["GHOST"] = ghost
        bridge._save(data)
    assert bridge.reconcile_finalizing()["undecided"] == 1
    assert job(bridge, "GHOST")["status"] == "FINALIZING"


# ---- the authority is re-checked before a replay applies an effect -------------------------------------------------------------------------------
def test_a_replay_before_the_effect_needs_the_authority_and_is_not_lost_when_it_is_withdrawn(tmp_path, monkeypatch):
    orch, bridge = build(tmp_path)
    path = state(tmp_path, "RUN")
    bridge.admit = da.build_dispatch_admit(orch.queue, state_path=path, base=da.owner_admit(orch.queue))
    waiting(orch, TASK)
    lease = bridge.claim("pc-1", [CAP])["lease"]
    with bridge._txn():                                           # an intent accepted, then the process died BEFORE the effect
        data = bridge._load()
        data["jobs"][TASK]["status"] = "FINALIZING"
        data["jobs"][TASK]["finalizing"] = {"claim_id": lease["claim_id"], "attempt": 1, "bridge_id": "pc-1", "result_id": "r1",
                                            "digest": __import__("hashlib").sha256(json.dumps({"response_text": "text", "verification": {}}, sort_keys=True).encode()).hexdigest(),
                                            "since": "x"}
        bridge._save(data)
    effect = Effect(orch)
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    with pytest.raises(PermissionError, match="authority withdrawn"):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert effect.calls == 0 and job(bridge, TASK)["status"] == "FINALIZING"
    path.write_text(json.dumps({"mode": "RUN", "generation": 3}), encoding="utf-8")
    assert bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})["state"] == "COMPLETED" and effect.calls == 1


def test_a_stop_after_the_claim_refuses_the_result_and_leaves_no_marker(tmp_path, monkeypatch):
    orch, bridge = build(tmp_path)
    path = state(tmp_path, "RUN")
    bridge.admit = da.build_dispatch_admit(orch.queue, state_path=path, base=da.owner_admit(orch.queue))
    waiting(orch, TASK)
    lease = bridge.claim("pc-1", [CAP])["lease"]
    effect = Effect(orch)
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    with pytest.raises(PermissionError, match="authority withdrawn"):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    j = job(bridge, TASK)
    assert effect.calls == 0 and j["status"] == "LEASED" and j.get("finalizing") is None and delivered(orch) == []


# ---- two finalisers of the same intent ---------------------------------------------------------------------------------------------------------------
def test_a_concurrent_finaliser_of_the_same_intent_is_idempotent(world, monkeypatch):
    orch, bridge, lease, _ = world
    inner = {}

    def during():
        inner["out"] = bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})       # the same intent arrives while the first is committing

    effect = Effect(orch, then=during)
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)
    out = bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert effect.calls == 1 and inner["out"]["state"] == "COMPLETED" and out["state"] == "COMPLETED"
    assert job(bridge, TASK)["status"] == "COMPLETED" and len(delivered(orch)) == 1


def test_a_finaliser_that_lost_the_race_but_finds_the_effect_applied_succeeds(world, monkeypatch):
    orch, bridge, lease, _ = world
    effect = Effect(orch, then=lambda: (_ for _ in ()).throw(AssertionError("local bridge result requires WAITING_PROVIDER")))
    monkeypatch.setattr(orch, "accept_local_bridge_result", effect)       # the effect IS applied, then the call reports the 'already moved' assertion
    out = bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert out["state"] == "COMPLETED" and job(bridge, TASK)["status"] == "COMPLETED" and len(delivered(orch)) == 1


def test_a_job_that_is_no_longer_owned_when_the_effect_returns_is_never_marked_completed(world, monkeypatch):
    orch, bridge, lease, _ = world

    def during():
        with bridge._txn():                                       # something else rewrites the job (state damage / foreign writer)
            data = bridge._load()
            data["jobs"][TASK].update({"status": "REVOKED", "finalizing": None})
            bridge._save(data)

    monkeypatch.setattr(orch, "accept_local_bridge_result", Effect(orch, then=during))
    with pytest.raises(PermissionError, match="no longer owned"):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", "text", {})
    assert job(bridge, TASK)["status"] == "REVOKED" and delivered(orch) == []


# ---- start-up recovery is per step and visible --------------------------------------------------------------------------------------------------------
def app_source():
    return (SERVER / "app.py").read_text(encoding="utf-8")


def test_startup_runs_each_recovery_step_on_its_own_and_exposes_the_result():
    src = app_source()
    for step in ("dispatcher_config_witness", "identity_config_witness", "claim_events_reconcile", "finalizing_reconcile"):
        assert '"%s"' % step in src
    assert "BRIDGE_STARTUP_HEALTH[_step] =" in src and '"startup": dict(BRIDGE_STARTUP_HEALTH)' in src
    assert "reconcile_finalizing()" in src
    assert '"FAILED:" + type(_exc).__name__' in src                    # a failed step is recorded, never silent (static: importing app.py boots the server)
