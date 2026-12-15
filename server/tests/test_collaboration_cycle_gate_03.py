"""Gate 03 / Mission M: ONE local collaboration cycle over the original queue, dispatcher, ledger, the non-blocking policy and the runtime link.
What it proves: assignment, resource-aware deferral, independent work continuing, resume exactly once on a NEW condition, a single-attempt mission, honest
labelling. What it does NOT prove (and says so in the report row): a real model, a real external agent, or an independent reviewer."""
import sys
from pathlib import Path
from unittest.mock import Mock, patch

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1.runtime_link import run_bounded  # noqa: E402
from test_non_blocking_policy_gate_03 import Env  # noqa: E402

GOOD = lambda: {"available_mib": 9000.0, "commit_percent": 40.0}  # noqa: E731
LEASE = "jarvis_v1.cache_pilot.reserved_batch.model_load_allowed"


class Running:
    def stopped(self):
        return False


def packet_ok(result):
    return {"decision": "FIXTURE_EFFECT_OBSERVED", "confidence": "UNKNOWN", "result": result}


def test_one_collaboration_cycle(tmp_path):
    env = Env(tmp_path)
    # 1. Jarvis assigns a goal: a heavy part that needs the lease, and an independent deterministic part
    env.submit("TASK_GOAL_HEAVY")
    env.policy.block("TASK_GOAL_HEAVY", "RESOURCE", ["resource:heavy_lease"])
    env.submit("TASK_GOAL_LIGHT")
    # 2. independent work is not held up by the blocked part
    assert env.dispatcher.run_once() is True
    assert env.state("TASK_GOAL_LIGHT") == "COMPLETED" and env.state("TASK_GOAL_HEAVY") == "BLOCKED"
    # 3. the heavy part is attempted without the lease: deferred, nothing runs, nothing is retried
    mission = Mock(return_value="done")
    with patch(LEASE, return_value=(False, "NO_LEASE")):
        first = run_bounded(mission, packet_ok, mode="LOCAL_INFERENCE", state=Running(), measure=GOOD)
    assert first["status"] == "DEFERRED" and mission.call_count == 0
    assert env.policy.evaluate()["resumed"] == [] and env.state("TASK_GOAL_HEAVY") == "BLOCKED"          # no new condition: no resume, no busy retry
    # 4. the lease becomes available: the policy resumes the heavy part exactly once and the mission runs once
    env.flags.add("resource:heavy_lease")
    with patch(LEASE, return_value=(True, "LEASE_HOLDER")):
        resumed = env.policy.evaluate()
        out = run_bounded(mission, packet_ok, mode="LOCAL_INFERENCE", state=Running(), measure=GOOD)
        again = env.policy.evaluate()
    assert resumed["resumed"] == ["TASK_GOAL_HEAVY"] and again["resumed"] == []
    assert out["status"] == "EFFECT_OBSERVED" and mission.call_count == 1
    assert env.dispatcher.run_once() is True and env.state("TASK_GOAL_HEAVY") == "COMPLETED"
    # 5. honest labelling: a model was called, but nothing here is a real result or an independent review
    assert out["model_called"] is True and out["real_result"] is False and out["independent_review"] is False
    events = [e["event_type"] for e in env.ledger.read_for_task("TASK_GOAL_HEAVY")]
    assert "TASK_BLOCKED" in events and events.count("RETRY_STARTED") == 1


def test_a_failing_mission_is_reported_once_and_the_goal_is_not_marked_done(tmp_path):
    env = Env(tmp_path)
    env.submit("TASK_GOAL_X")
    mission = Mock(side_effect=RuntimeError("endpoint down"))
    out = run_bounded(mission, packet_ok, mode="SYNTHETIC_ENGINE", state=Running())
    assert out["status"] == "FAILED" and mission.call_count == 1
    assert env.state("TASK_GOAL_X") != "COMPLETED"                                              # a failed attempt never completes the task by itself
