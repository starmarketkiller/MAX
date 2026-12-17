"""TC-08 / M4 - the wait deadline is wired to the PRODUCTION caller (`Orchestrator._defer_for_resource`) and uses only a deadline that already exists
(the multi-stage plan of the task or of its parent). Expiry, resume, owner cancel, event duplication and restart-idempotence over the real queue + ledger.
Not wired: goal_engine's REVIEW wait (a human review has no existing deadline; none is invented)."""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import ollama_worker  # noqa: E402
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy  # noqa: E402
from test_durable_queue_dispatcher_v1 import build, manifest  # noqa: E402


def world(tmp_path, deadline_at, *, on="parent"):
    orch, _ = build(tmp_path)
    orch.submit(manifest("TASK_PARENT"), action="check_file_hash", action_params={})
    orch.submit(manifest("TASK_CHILD"), action="check_file_hash", action_params={"parent_task_id": "TASK_PARENT"})
    if deadline_at is not None:
        plan = {"task_absolute_deadline_at": deadline_at}
        orch.queue.annotate("TASK_PARENT" if on == "parent" else "TASK_CHILD", multi_stage_execution=plan)
    return orch


def iso(delta_seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).isoformat()


def expired(orch):
    return [e for e in orch.ledger.read_all() if e.get("task_id") == "TASK_CHILD" and e.get("event_type") == "TASK_BLOCKED"
            and (e.get("payload") or {}).get("reason") == "WAIT_DEADLINE_EXPIRED"]


def resumed(orch):
    return [e for e in orch.ledger.read_all() if e.get("task_id") == "TASK_CHILD" and e.get("event_type") == "RETRY_STARTED"]


@pytest.fixture
def resource(monkeypatch):
    state = {"free": False}
    monkeypatch.setattr(ollama_worker, "model_admission", lambda *a, **k: (state["free"], "x"))
    return state


def test_the_production_wait_takes_the_parents_existing_deadline(tmp_path, resource):
    at = iso(3600)
    orch = world(tmp_path, at)
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    block = orch.queue.get("TASK_CHILD")["block"]
    assert block["until"] == NonBlockingPolicy.until_from_iso(at) and orch.queue.get("TASK_CHILD")["state"] == "BLOCKED"


def test_the_tasks_own_plan_wins_and_no_plan_means_no_deadline(tmp_path, resource):
    orch = world(tmp_path, iso(7200), on="child")
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    assert orch.queue.get("TASK_CHILD")["block"]["until"] == pytest.approx(time.time() + 7200, abs=30)
    bare = world(tmp_path / "b", None)
    bare._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    assert "until" not in bare.queue.get("TASK_CHILD")["block"]                          # unchanged legacy behaviour: nothing invented


def test_an_unparsable_deadline_does_not_break_the_wait(tmp_path, resource):
    orch = world(tmp_path, "not-a-date")
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    assert orch.queue.get("TASK_CHILD")["state"] == "BLOCKED" and "until" not in orch.queue.get("TASK_CHILD")["block"]


def test_before_the_deadline_the_wait_resumes_once_when_the_resource_is_free(tmp_path, resource):
    orch = world(tmp_path, iso(3600))
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    policy = NonBlockingPolicy(orch.queue, orch.ledger)
    assert policy.evaluate()["waiting"] == ["TASK_CHILD"]
    resource["free"] = True
    assert policy.evaluate()["resumed"] == ["TASK_CHILD"] and orch.queue.get("TASK_CHILD")["state"] == "QUEUED"
    policy.evaluate(); policy.evaluate()
    assert len(resumed(orch)) == 1 and expired(orch) == []


def test_after_the_deadline_the_wait_is_never_resumed_even_when_the_resource_is_free_and_expiry_is_recorded_once_across_restarts(tmp_path, resource):
    orch = world(tmp_path, iso(-5))                                                      # the mission deadline already passed
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    resource["free"] = True
    for _ in range(3):
        out = NonBlockingPolicy(orch.queue, orch.ledger).evaluate()                      # a new policy object each time = a restart
        assert out["resumed"] == [] and "TASK_CHILD" in out["unresumable"]
    assert orch.queue.get("TASK_CHILD")["state"] == "BLOCKED" and len(expired(orch)) == 1 and resumed(orch) == []


def test_the_owner_can_still_cancel_an_expired_wait_and_nothing_resurrects_it(tmp_path, resource):
    orch = world(tmp_path, iso(-5))
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    NonBlockingPolicy(orch.queue, orch.ledger).evaluate()
    orch.queue.transition("TASK_CHILD", "CANCELLED")
    resource["free"] = True
    out = NonBlockingPolicy(orch.queue, orch.ledger).evaluate()
    assert "TASK_CHILD" not in out["resumed"] and orch.queue.get("TASK_CHILD")["state"] == "CANCELLED" and resumed(orch) == []


def test_deferring_twice_keeps_one_block_and_the_same_deadline(tmp_path, resource):
    orch = world(tmp_path, iso(3600))
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    first = dict(orch.queue.get("TASK_CHILD")["block"])
    orch._defer_for_resource("TASK_CHILD", "RESOURCE_RAM_LOW")
    assert orch.queue.get("TASK_CHILD")["block"]["until"] == first["until"] and orch.queue.get("TASK_CHILD")["block"]["fingerprint"] == first["fingerprint"]
