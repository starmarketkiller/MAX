"""First autonomous mission 01: Goal-to-Mission Engine on the ORIGINAL queue, dispatcher, work graph and non-blocking policy."""
import copy
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1.goal_engine import GoalEngine, GoalError, plan_goal, validate_goal  # noqa: E402
from orchestrator_v1.core.execution_control import ExecutionControl  # noqa: E402
from orchestrator_v1.core.shared_cognitive_state import SharedCognitiveState  # noqa: E402
from test_non_blocking_policy_gate_03 import Env  # noqa: E402

GOAL = {"goal_id": "GOAL_Fam01", "title": "Close the lifecycle gap", "objective": "Rebuild missing creation events", "template": "capability_gap_fix",
        "created_by": "owner", "tenant_id": "tenant-1", "premium_allowed": False,
        "params": {"target_files": ["server/orchestrator_v1/core/task_lifecycle_reconciler.py"],
                   "test_files": ["server/tests/test_task_lifecycle_reconciler_fam01.py"]}}


def build(tmp_path, with_policy=True):
    env = Env(tmp_path)
    control = ExecutionControl(SharedCognitiveState(tmp_path / "state.json", lock_timeout_seconds=5))
    return env, control, GoalEngine(env.orch, control, env.policy if with_policy else None)


def test_the_plan_is_pure_deterministic_and_linear():
    a, b = plan_goal(GOAL), plan_goal(copy.deepcopy(GOAL))
    assert a == b
    assert [m["step"] for m in a] == ["ANALYZE", "PROPOSE", "IMPLEMENT", "TEST", "REVIEW", "DELIVER"]
    assert all(m["deps"] == ([] if i == 0 else [a[i - 1]["id"]]) for i, m in enumerate(a))
    assert [m["action"] for m in a] == ["check_files_exist", None, None, "run_pytest", None, "check_files_exist"]


def test_instantiation_uses_the_same_id_in_the_queue_and_the_work_graph(tmp_path):
    env, control, engine = build(tmp_path)
    out = engine.instantiate(GOAL)
    graph = control.shared_state.snapshot()["work_graph"]
    ids = [w["id"] for w in graph["workstreams"]]
    assert ids == out["missions"] and all(env.queue.get(i)["task_id"] == i for i in ids)
    assert [w["owner"]["agent_id"] for w in graph["workstreams"]] == ["role:" + r for r in ("analyst", "architect", "implementer", "tester", "reviewer", "deliverer")]
    assert all(w["completion_criteria"] for w in graph["workstreams"]) and len(out["created"]) == 6


def test_instantiation_is_idempotent(tmp_path):
    env, control, engine = build(tmp_path)
    engine.instantiate(GOAL)
    again = engine.instantiate(GOAL)
    assert again["created"] == [] and len(again["existing"]) == 6
    assert len(control.shared_state.snapshot()["work_graph"]["workstreams"]) == 6
    assert len([t for t in env.queue.list_all()]) == 6


def test_only_the_deterministic_head_runs_by_itself_and_nothing_completes_review(tmp_path):
    env, control, engine = build(tmp_path)
    engine.instantiate(GOAL)
    for _ in range(8):
        if env.dispatcher.run_once() is not True:
            break
    state = {r["step"]: r["state"] for r in engine.status(GOAL)["missions"]}
    assert state["ANALYZE"] == "COMPLETED"
    assert state["PROPOSE"] != "COMPLETED"                                  # needs judgement: escalated, never faked
    assert all(state[s] != "COMPLETED" for s in ("IMPLEMENT", "TEST", "REVIEW", "DELIVER"))
    assert engine.status(GOAL)["done"] == 1


def test_the_review_is_blocked_on_an_independent_reviewer_and_never_self_resumed(tmp_path):
    env, control, engine = build(tmp_path)
    out = engine.instantiate(GOAL)
    assert out["review_block"]["status"] == "BLOCKED"
    review = env.queue.get("TASK_Fam01_REVIEW")
    assert review["block"]["needs"] == ["review:independent"] and review["state"] == "BLOCKED"
    env.policy.evaluate()
    assert env.queue.get("TASK_Fam01_REVIEW")["state"] == "BLOCKED"          # nobody satisfied the need: it stays blocked
    assert env.queue.get("TASK_Fam01_REVIEW")["manifest"]["approval_required"] == "EXPLICIT_USER_APPROVAL"


@pytest.mark.parametrize("mutate", [
    lambda g: g.update(template="free_text"), lambda g: g.update(goal_id="goal_lower"), lambda g: g.update(goal_id="GOAL_has space"),
    lambda g: g.update(premium_allowed=True), lambda g: g.update(title=""), lambda g: g.update(params={}),
    lambda g: g["params"].update(target_files=[]), lambda g: g["params"].update(target_files=["MQL5/Experts/NEXUS_EA_v2.mq5"]),
    lambda g: g["params"].update(target_files=["../outside.py"]), lambda g: g["params"].update(target_files=["/etc/passwd.py"]),
    lambda g: g["params"].update(target_files=["server/jarvis_v1/credential_token.py"]), lambda g: g["params"].update(target_files=["a.txt"]),
    lambda g: g["params"].update(test_files=["server/other/test_x.py"]), lambda g: g["params"].update(target_files=["a.py"] * 2),
    lambda g: g["params"].update(target_files=["f%d.py" % i for i in range(9)]), lambda g: g["params"].update(target_files=["C:\\x.py"]),
])
def test_invalid_or_dangerous_goals_are_refused_before_anything_is_created(tmp_path, mutate):
    env, control, engine = build(tmp_path)
    goal = copy.deepcopy(GOAL)
    mutate(goal)
    with pytest.raises(GoalError):
        engine.instantiate(goal)
    assert env.queue.list_all() == [] and control.shared_state.snapshot()["work_graph"]["workstreams"] == []


def test_a_non_object_goal_is_refused():
    for bad in (None, [], "goal", 3):
        with pytest.raises(GoalError):
            validate_goal(bad)


def test_no_premium_and_no_forbidden_scope_in_any_manifest(tmp_path):
    env, control, engine = build(tmp_path)
    engine.instantiate(GOAL)
    for record in env.queue.list_all():
        manifest = record["manifest"]
        assert manifest["premium_allowed"] is False and manifest["financial_risk"] == "NONE" and "MQL5/**" in manifest["files_forbidden"]


GOOD_ARGS = ["-p", "no:cacheprovider", "--basetemp=C:\\Users\\User\\work\\tmp\\bt"]


def test_runner_flags_reach_only_the_test_mission():
    plan = plan_goal(GOAL, GOOD_ARGS)
    test = next(m for m in plan if m["step"] == "TEST")
    assert test["params"]["extra_args"][-3:] == GOOD_ARGS
    assert all(m["params"] is None or "extra_args" not in m["params"] for m in plan if m["step"] != "TEST")


@pytest.mark.parametrize("bad", [
    ["-c", "evil.ini"], ["--rootdir=C:\\x"], ["-p", "evil_plugin", "--basetemp=C:\\a\\b\\c"], ["-p", "no:cacheprovider", "--basetemp=relative\\dir"],
    ["-p", "no:cacheprovider", "--basetemp=C:\\a\\..\\b\\c"], ["-p", "no:cacheprovider", "--basetemp=C:\\a\\b;calc"],
    ["-p", "no:cacheprovider", "--basetemp=C:\\a\\b\"c"], ["-p", "no:cacheprovider"], ["-x"],
])
def test_unsafe_runner_flags_are_refused(bad):
    from jarvis_v1.goal_engine import validate_test_args
    with pytest.raises(GoalError):
        validate_test_args(bad)
