"""Gate 03 / Mission K: blocked missions are recorded with their needs, independent work continues, and a blocked task resumes exactly once
when a NEW condition holds. No second queue: everything is asserted on the original TaskQueue / dispatcher / ledger."""
import subprocess
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from orchestrator_v1.core.blocked_policy import NonBlockingPolicy, fingerprint  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402


def manifest(task_id):
    return {"task_id": task_id, "title": "policy test", "objective": "test", "task_type": "MAINTENANCE", "priority": "NORMAL",
            "risk_level": "A0", "scientific_risk": "NONE", "code_risk": "NONE", "financial_risk": "NONE",
            "required_capabilities": ["log_parsing"], "deterministic_tools_available": True, "repo_scope": "read-only",
            "files_allowed": [], "files_forbidden": ["MQL5/**"], "dependencies": [], "blockers": [],
            "expected_artifacts": ["RESULT_PACKET_V1"], "success_criteria": ["completed"], "verifier": "deterministic",
            "estimated_complexity": "TRIVIAL", "estimated_runtime": "1m", "premium_allowed": False,
            "preferred_executor": "TIER0_DETERMINISTIC", "fallback_executors": [], "approval_required": "AUTO",
            "created_by": "test", "created_at": datetime.now(timezone.utc).isoformat(), "tenant_id": "tenant-1", "account_scope_id": None}


class Env:
    def __init__(self, tmp_path, probe=None):
        self.orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))
        self.queue, self.ledger = self.orch.queue, self.orch.ledger
        self.flags = set()
        self.policy = NonBlockingPolicy(self.queue, self.ledger, probe=probe or (lambda need: need in self.flags))
        self.dispatcher = DurableQueueDispatcher(self.orch, poll_seconds=0.01, lease_seconds=30, shutdown_timeout_seconds=1,
                                                 policy=self.policy)

    def submit(self, task_id, dependencies=None):
        self.orch.submit(manifest(task_id), dependencies=dependencies or [], action="check_files_exist",
                         action_params={"paths": ["contracts/task-manifest.schema.json"]})

    def state(self, task_id):
        return self.queue.get(task_id)["state"]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def _blocked(env, task_id="TASK_B", needs=("env:codex_mcp",), reason="ENDPOINT"):
    env.submit(task_id)
    assert env.policy.block(task_id, reason, list(needs))["status"] == "BLOCKED"


def test_a_blocked_task_records_why_and_independent_work_continues(env):
    _blocked(env)
    env.submit("TASK_C")
    block = env.queue.get("TASK_B")["block"]
    assert env.state("TASK_B") == "BLOCKED" and block["reason"] == "ENDPOINT" and block["needs"] == ["env:codex_mcp"]
    assert block["fingerprint"] == fingerprint("ENDPOINT", ["env:codex_mcp"])
    assert env.dispatcher.run_once() is True                                   # the dispatcher goes on with unrelated work
    assert env.state("TASK_C") == "COMPLETED" and env.state("TASK_B") == "BLOCKED"
    assert [e for e in env.ledger.read_for_task("TASK_B") if e["event_type"] == "TASK_BLOCKED"]


def test_blocking_twice_with_the_same_needs_is_a_no_op(env):
    _blocked(env)
    before = env.queue.get("TASK_B")
    assert env.policy.block("TASK_B", "ENDPOINT", ["env:codex_mcp"])["status"] == "UNCHANGED"
    assert env.queue.get("TASK_B") == before                                  # not even updated_at moved
    assert len([e for e in env.ledger.read_for_task("TASK_B") if e["event_type"] == "TASK_BLOCKED"]) == 1


def test_no_retry_without_a_new_condition_and_no_writes_while_waiting(env):
    _blocked(env)
    before = env.queue.get("TASK_B")
    for _ in range(5):
        assert env.policy.evaluate()["waiting"] == ["TASK_B"]
    assert env.queue.get("TASK_B") == before and env.state("TASK_B") == "BLOCKED"
    assert env.ledger.read_for_task("TASK_B") == [e for e in env.ledger.read_for_task("TASK_B") if e["event_type"] != "RETRY_STARTED"]


def test_resumes_once_when_the_need_is_met_and_the_dispatcher_then_completes_it(env):
    _blocked(env)
    env.flags.add("env:codex_mcp")
    assert env.policy.evaluate()["resumed"] == ["TASK_B"]
    assert env.policy.evaluate()["resumed"] == []                              # already QUEUED: nothing more to do
    record = env.queue.get("TASK_B")
    assert record["state"] == "QUEUED" and record["block"] is None and record["block_history"][-1]["attempt"] == 1
    assert len([e for e in env.ledger.read_for_task("TASK_B") if e["event_type"] == "RETRY_STARTED"]) == 1
    assert env.dispatcher.run_once() is True and env.state("TASK_B") == "COMPLETED"


def test_the_dispatcher_hook_resumes_then_runs_in_one_tick(env):
    _blocked(env)
    env.flags.add("env:codex_mcp")
    assert env.dispatcher.run_once() is True
    assert env.state("TASK_B") == "COMPLETED"


def test_a_dependency_need_is_met_by_the_queue_itself(env):
    env.submit("TASK_A")
    _blocked(env, needs=("task:TASK_A:COMPLETED",), reason="DEPENDENCY")
    assert env.policy.evaluate()["waiting"] == ["TASK_B"]
    assert env.dispatcher.run_once() is True and env.state("TASK_A") == "COMPLETED"
    assert env.policy.evaluate()["resumed"] == ["TASK_B"]


@pytest.mark.parametrize("probe", [lambda need: None, lambda need: "yes", lambda need: 1, lambda need: (_ for _ in ()).throw(RuntimeError("down"))])
def test_an_unknown_or_failing_probe_never_resumes(tmp_path, probe):
    e = Env(tmp_path, probe=probe)
    _blocked(e)
    assert e.policy.evaluate()["resumed"] == [] and e.state("TASK_B") == "BLOCKED"


def test_only_all_needs_satisfied_resumes(env):
    _blocked(env, needs=("env:codex_mcp", "resource:ram_free_mib>=4096"), reason="RESOURCE")
    env.flags.add("env:codex_mcp")
    assert env.policy.evaluate()["resumed"] == []
    env.flags.add("resource:ram_free_mib>=4096")
    assert env.policy.evaluate()["resumed"] == ["TASK_B"]


def test_an_ambiguous_execution_is_never_auto_resumed(env):
    env.submit("TASK_X")
    env.queue.transition("TASK_X", "QUEUED") if env.state("TASK_X") == "CREATED" else None
    env.queue.transition("TASK_X", "RUNNING")
    env.queue.transition("TASK_X", "BLOCKED", dispatch_last_error="X", recovery={"classification": "DISPATCH_EXECUTION_AMBIGUOUS"})
    assert env.policy.block("TASK_X", "ENDPOINT", ["env:codex_mcp"])["status"] == "REFUSED"
    env.flags.add("env:codex_mcp")
    result = env.policy.evaluate()
    assert result["resumed"] == [] and "TASK_X" in result["unresumable"] and env.state("TASK_X") == "BLOCKED"


def test_a_managed_block_that_later_carries_an_ambiguous_recovery_is_not_resumed(env):
    """Defence in depth (gap found by mutation K02): the `recovery` marker alone must stop an auto-resume."""
    _blocked(env)
    env.queue.annotate("TASK_B", recovery={"classification": "ORPHANED_RUNNING_AFTER_RESTART"})
    env.flags.add("env:codex_mcp")
    result = env.policy.evaluate()
    assert result["resumed"] == [] and "TASK_B" in result["unresumable"] and env.state("TASK_B") == "BLOCKED"
    assert env.policy.report()["blocked"][0]["ambiguous_recovery"] is True


def test_a_crash_between_the_event_and_the_transition_leaves_exactly_one_event(env):
    """Gap found by mutation K14: the resume event is logged first and idempotently, so a retry after a crash never duplicates or loses it."""
    _blocked(env)
    env.flags.add("env:codex_mcp")
    real = env.queue.transition

    def crash(*args, **kwargs):
        raise OSError("simulated crash after the event")
    env.queue.transition = crash
    with pytest.raises(OSError):
        env.policy.evaluate()
    env.queue.transition = real
    assert env.state("TASK_B") == "BLOCKED"
    assert env.policy.evaluate()["resumed"] == ["TASK_B"]
    assert len([e for e in env.ledger.read_for_task("TASK_B") if e["event_type"] == "RETRY_STARTED"]) == 1


def test_an_authorization_perimeter_block_can_be_adopted_but_a_foreign_one_cannot(env):
    env.submit("TASK_P")
    env.queue.transition("TASK_P", "BLOCKED", dispatch_last_error="AUTHORIZATION_PERIMETER")
    assert env.policy.block("TASK_P", "AUTHORIZATION", ["authorization:grant-1"])["status"] == "BLOCKED"
    env.submit("TASK_Q")
    env.queue.transition("TASK_Q", "BLOCKED", dispatch_last_error="SOMETHING_ELSE")
    assert env.policy.block("TASK_Q", "AUTHORIZATION", ["authorization:grant-1"])["status"] == "REFUSED"


def test_the_same_block_after_two_resumes_stops_auto_resuming(env):
    _blocked(env)
    env.flags.add("env:codex_mcp")
    for attempt in (1, 2):
        assert env.policy.evaluate()["resumed"] == ["TASK_B"]
        env.queue.transition("TASK_B", "RUNNING") if env.state("TASK_B") == "QUEUED" else None
        status = env.policy.block("TASK_B", "ENDPOINT", ["env:codex_mcp"])
        assert status["status"] == "BLOCKED"
    assert status["auto_resume"] is False
    assert env.policy.evaluate()["resumed"] == [] and env.state("TASK_B") == "BLOCKED"
    assert env.policy.report()["blocked"][0]["auto_resume"] is False


def test_changed_needs_reset_the_retry_budget(env):
    _blocked(env)
    assert env.policy.block("TASK_B", "ENDPOINT", ["env:another_endpoint"])["status"] == "BLOCKED"
    assert env.queue.get("TASK_B")["block"]["needs"] == ["env:another_endpoint"]


@pytest.mark.parametrize("reason,needs", [("NOPE", ["env:x"]), ("ENDPOINT", []), ("ENDPOINT", ["x"]), ("ENDPOINT", ["env:a b"]),
                                          ("ENDPOINT", ["env:x"] * 2), ("ENDPOINT", ["env:%d" % i for i in range(9)]), ("ENDPOINT", "env:x")])
def test_invalid_blocks_are_rejected(env, reason, needs):
    env.submit("TASK_B")
    with pytest.raises(ValueError):
        env.policy.block("TASK_B", reason, needs)
    assert env.state("TASK_B") != "BLOCKED"


def test_a_terminal_task_cannot_be_blocked(env):
    env.submit("TASK_A")
    env.dispatcher.run_once()
    assert env.policy.block("TASK_A", "ENDPOINT", ["env:x"])["status"] == "REFUSED"


def test_report_lists_what_waits_behind_a_block_and_what_is_independent(env):
    _blocked(env)
    env.submit("TASK_D", dependencies=["TASK_B"])
    env.submit("TASK_E", dependencies=["TASK_D"])
    env.submit("TASK_F")
    report = env.policy.report()
    row = report["blocked"][0]
    assert row["task_id"] == "TASK_B" and row["managed"] and row["waiting_behind_it"] == ["TASK_D", "TASK_E"]
    assert "TASK_F" in report["independent_runnable"] and "TASK_D" not in report["independent_runnable"]


def test_delegation_needs_proof_and_is_exclusive(env):
    _blocked(env)
    assert env.policy.delegate_once("TASK_B", "codex", lambda t, x: False)["status"] == "REFUSED"
    assert env.policy.delegate_once("TASK_B", "codex", lambda t, x: (_ for _ in ()).throw(RuntimeError()))["status"] == "REFUSED"
    assert env.policy.delegate_once("TASK_B", "codex", lambda t, x: True)["status"] == "DELEGATED"
    assert env.policy.delegate_once("TASK_B", "codex", lambda t, x: True)["status"] == "UNCHANGED"
    assert env.policy.delegate_once("TASK_B", "cursor", lambda t, x: True)["status"] == "CONFLICT"
    assert env.queue.get("TASK_B")["delegated_to"] == "codex"


def test_two_processes_resume_a_task_exactly_once(env, tmp_path):
    env.submit("TASK_A")
    _blocked(env, needs=("task:TASK_A:COMPLETED",), reason="DEPENDENCY")
    assert env.dispatcher.run_once() is True                                   # TASK_A completes
    code = textwrap.dedent("""
        import sys
        sys.path.insert(0, %r)
        from orchestrator_v1.core.orchestrator import Orchestrator
        from orchestrator_v1.core.blocked_policy import NonBlockingPolicy
        o = Orchestrator(queue_path=%r, ledger_path=%r)
        print(NonBlockingPolicy(o.queue, o.ledger).evaluate()["resumed"])
    """) % (str(SERVER), str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl"))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, text=True) for _ in range(3)]
    outputs = [p.communicate(timeout=120)[0].strip() for p in procs]
    assert sorted(outputs) == ["['TASK_B']", "[]", "[]"], outputs
    assert len([e for e in env.ledger.read_for_task("TASK_B") if e["event_type"] == "RETRY_STARTED"]) == 1
    assert env.state("TASK_B") == "QUEUED"


def test_a_policy_failure_never_stops_the_dispatcher(tmp_path):
    e = Env(tmp_path)
    e.policy.evaluate = lambda: (_ for _ in ()).throw(RuntimeError("policy exploded"))
    e.submit("TASK_C")
    assert e.dispatcher.run_once() is True and e.state("TASK_C") == "COMPLETED"
