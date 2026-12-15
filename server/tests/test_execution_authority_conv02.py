"""Convergence 02 / Mission A (deterministic path): the claim is re-validated where the RESULT is recorded, and a completion event is a fact, not an intention.
Reproduced first on the unfixed tip: a claim lost during the action still produced COMPLETED + TASK_COMPLETED."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402,F401  (puts the `core` package on sys.path first)
from core import deterministic_worker  # noqa: E402  (the module object the orchestrator really calls: `orchestrator_v1.core.*` would be a different one)
from orchestrator_v1.core.task_lifecycle_reconciler import reconcile_lifecycle  # noqa: E402
from test_non_blocking_policy_gate_03 import Env  # noqa: E402


def kinds(env, task_id):
    return [e["event_type"] for e in env.ledger.read_for_task(task_id)]


def run_with(env, task_id, during_action):
    """Dispatch one task through the ORIGINAL dispatcher; `during_action(token)` runs in the middle of the real worker call."""
    real = deterministic_worker.execute

    def patched(action, params):
        token = env.queue.get(task_id)["dispatch_claim"]["token"]
        during_action(token)
        return real(action, params)
    deterministic_worker.execute = patched
    try:
        env.submit(task_id)
        env.dispatcher.run_once()
    finally:
        deterministic_worker.execute = real


def expire_claim(env, task_id):
    with env.queue._write_transaction():
        data = env.queue._load()
        data[task_id]["dispatch_claim"]["lease_expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        env.queue._save(data)
    stored = datetime.fromisoformat(env.queue.get(task_id)["dispatch_claim"]["lease_expires_at"])
    assert stored < datetime.now(timezone.utc)                         # the expiry really is persisted: the helper itself is checked


def test_normal_completion_is_unchanged_and_the_completion_event_follows_the_state(tmp_path):
    env = Env(tmp_path)
    seen = []
    real = env.ledger.append

    def spy(event_type, task_id, payload, actor="x", **k):
        if event_type == "TASK_COMPLETED":
            seen.append(env.queue.get(task_id)["state"])            # what the queue says at the moment the completion event is written
        return real(event_type, task_id, payload, actor=actor, **k) if actor != "x" else real(event_type, task_id, payload)
    env.ledger.append = spy
    env.submit("TASK_OK")
    env.dispatcher.run_once()
    assert env.state("TASK_OK") == "COMPLETED" and kinds(env, "TASK_OK").count("TASK_COMPLETED") == 1
    assert seen == ["COMPLETED"]                                     # never an announcement before the fact


def test_a_claim_released_during_the_action_blocks_fail_closed_and_writes_no_completion(tmp_path):
    env = Env(tmp_path)
    run_with(env, "TASK_LOST", lambda token: env.queue.release_claim("TASK_LOST", token))
    record = env.queue.get("TASK_LOST")
    assert record["state"] == "BLOCKED" and record["dispatch_last_error"] == "CLAIM_LOST_DURING_EXECUTION"
    assert record["recovery"]["classification"] == "CLAIM_LOST_AFTER_EFFECT" and record["recovery"]["action"] == "BLOCKED_FAIL_CLOSED"
    assert "TASK_COMPLETED" not in kinds(env, "TASK_LOST") and kinds(env, "TASK_LOST").count("TASK_BLOCKED") >= 1
    assert record.get("result_packet") is None


def test_a_lease_that_expired_during_the_action_blocks_fail_closed(tmp_path):
    env = Env(tmp_path)
    run_with(env, "TASK_EXP", lambda token: expire_claim(env, "TASK_EXP"))
    record = env.queue.get("TASK_EXP")
    assert record["state"] == "BLOCKED" and record["dispatch_last_error"] == "CLAIM_LOST_DURING_EXECUTION"
    assert "TASK_COMPLETED" not in kinds(env, "TASK_EXP")


def test_the_effects_that_did_happen_stay_on_the_record(tmp_path):
    """The action ran: the facts about it (tool intent, files read) are kept, only the completion claim is withheld."""
    env = Env(tmp_path)
    run_with(env, "TASK_FACT", lambda token: env.queue.release_claim("TASK_FACT", token))
    seen = kinds(env, "TASK_FACT")
    assert "TOOL_USED" in seen and "FILE_READ" in seen and "TASK_COMPLETED" not in seen


def test_the_tool_event_is_marked_as_intent_before_execution(tmp_path):
    env = Env(tmp_path)
    env.submit("TASK_INT")
    env.dispatcher.run_once()
    tool = [e for e in env.ledger.read_for_task("TASK_INT") if e["event_type"] == "TOOL_USED"]
    assert len(tool) == 1 and tool[0]["payload"]["phase"] == "INTENT_BEFORE_EXECUTION"


def test_a_failed_completion_transition_leaves_no_completion_event(tmp_path):
    env = Env(tmp_path)
    real = env.queue.transition

    def refuse(task_id, state, **k):
        if state == "COMPLETED":
            raise RuntimeError("induced: the transition could not be persisted")
        return real(task_id, state, **k)
    env.queue.transition = refuse
    env.submit("TASK_TX")
    env.dispatcher.run_once()
    assert env.queue.get("TASK_TX")["state"] != "COMPLETED" and "TASK_COMPLETED" not in kinds(env, "TASK_TX")


def test_a_stop_between_the_completed_state_and_its_event_is_reconciled_once_never_invented(tmp_path):
    env = Env(tmp_path)
    env.submit("TASK_STOP")
    env.dispatcher.run_once()
    assert env.state("TASK_STOP") == "COMPLETED"
    # simulate the stop: the state is durable, the completion event never made it to the ledger
    lines = Path(env.ledger.path).read_text(encoding="utf-8").splitlines()
    kept = [l for l in lines if '"event_type": "TASK_COMPLETED"' not in l]
    Path(env.ledger.path).write_text("\n".join(kept) + "\n", encoding="utf-8")
    assert "TASK_COMPLETED" not in kinds(env, "TASK_STOP")
    first = reconcile_lifecycle(env.queue, env.ledger, apply=True)
    again = reconcile_lifecycle(env.queue, env.ledger, apply=True)
    assert kinds(env, "TASK_STOP").count("TASK_COMPLETED") == 1 and again["appended"] == []
    assert any(a["event_type"] == "TASK_COMPLETED" for a in first["appended"])


def test_a_task_that_is_not_completed_never_gets_a_completion_event_from_the_reconciler(tmp_path):
    env = Env(tmp_path)
    env.submit("TASK_Q")
    reconcile_lifecycle(env.queue, env.ledger, apply=True)
    assert "TASK_COMPLETED" not in kinds(env, "TASK_Q")
