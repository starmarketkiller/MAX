"""TC-07 / M5 - a wait deadline built ONLY from an existing absolute deadline: no new threshold, no auto-resume after expiry, expiry observable once,
no schema change. Real TaskQueue + ledger; the clock is injected."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core.blocked_policy import NonBlockingPolicy  # noqa: E402
from test_durable_queue_dispatcher_v1 import build, manifest  # noqa: E402


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def world(tmp_path, ready):
    orch, _ = build(tmp_path)
    orch.submit(manifest("TASK_WAIT"), action="check_file_hash", action_params={})
    clock = Clock(1_000_000.0)
    policy = NonBlockingPolicy(orch.queue, orch.ledger, probe=lambda need: ready["v"], clock=clock)
    return orch, policy, clock


def expired(orch):
    return [e for e in orch.ledger.read_all() if e.get("task_id") == "TASK_WAIT" and e.get("event_type") == "TASK_BLOCKED"
            and (e.get("payload") or {}).get("reason") == "WAIT_DEADLINE_EXPIRED"]


def test_no_deadline_in_means_no_deadline_out_and_the_wait_is_unbounded_as_before(tmp_path):
    assert NonBlockingPolicy.until_from_iso(None) is None and NonBlockingPolicy.until_from_iso("") is None
    ready = {"v": False}
    orch, policy, clock = world(tmp_path, ready)
    policy.block("TASK_WAIT", "RESOURCE", ["resource:x"])
    clock.now += 10 ** 9
    assert policy.evaluate()["waiting"] == ["TASK_WAIT"] and expired(orch) == []


def test_the_existing_absolute_deadline_becomes_the_until_without_a_new_number(tmp_path):
    at = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    assert NonBlockingPolicy.until_from_iso(at.isoformat()) == at.timestamp()
    assert NonBlockingPolicy.until_from_iso(at.replace(tzinfo=None).isoformat()) == at.timestamp()      # naive = UTC, as the plan stores it


def test_an_expired_wait_is_not_resumed_even_when_the_need_is_now_satisfied_and_is_recorded_once(tmp_path):
    ready = {"v": False}
    orch, policy, clock = world(tmp_path, ready)
    policy.block("TASK_WAIT", "RESOURCE", ["resource:x"], until=clock.now + 60)
    assert policy.evaluate()["waiting"] == ["TASK_WAIT"]
    clock.now += 61
    ready["v"] = True                                                # the resource came back, but too late
    first = policy.evaluate()
    assert first["resumed"] == [] and first["unresumable"] == ["TASK_WAIT"]
    assert orch.queue.get("TASK_WAIT")["state"] == "BLOCKED"          # stays with the owner, nothing is repeated
    for _ in range(3):
        clock.now += 7                                               # the clock moves: a key that depended on it would write again
        policy.evaluate()
    assert len(expired(orch)) == 1                                    # one event, however many passes


def test_a_wait_before_its_deadline_still_resumes_exactly_once(tmp_path):
    ready = {"v": False}
    orch, policy, clock = world(tmp_path, ready)
    policy.block("TASK_WAIT", "RESOURCE", ["resource:x"], until=clock.now + 60)
    clock.now += 30
    ready["v"] = True
    assert policy.evaluate()["resumed"] == ["TASK_WAIT"] and orch.queue.get("TASK_WAIT")["state"] == "QUEUED" and expired(orch) == []
