"""First autonomous mission 01: queue-ledger coherence for ordinary tasks (VEGETA ACC-01 finding 3), on the ORIGINAL queue/ledger/orchestrator."""
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
from orchestrator_v1.core.task_lifecycle_reconciler import ACTOR, reconcile_lifecycle  # noqa: E402
from test_non_blocking_policy_gate_03 import manifest  # noqa: E402


def world(tmp_path):
    orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))
    return orch, orch.queue, orch.ledger


def crash_after_queue(orch, task_id, dependencies=None, key="k1"):
    """The process stops right after the queue persisted the task and BEFORE any ledger event (the VEGETA window)."""
    record, created = orch.queue.submit_idempotent(manifest(task_id), idempotency_scope="scope-a", idempotency_key=key, dependencies=dependencies,
                                                   action="check_files_exist", action_params={"paths": ["contracts/task-manifest.schema.json"]})
    assert created is True
    return record


def types(ledger, task_id):
    return [e["event_type"] for e in ledger.read_for_task(task_id)]


def test_the_window_exists_and_a_replay_does_not_repair_it(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    assert types(ledger, "TASK_A") == []
    orch.submit_idempotent(manifest("TASK_A"), idempotency_scope="scope-a", idempotency_key="k1",
                           action="check_files_exist", action_params={"paths": ["contracts/task-manifest.schema.json"]})
    assert types(ledger, "TASK_A") == []                                        # the original defect: created=False appends nothing


def test_reconcile_rebuilds_creation_and_placement_once(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    report = reconcile_lifecycle(queue, ledger)
    assert sorted(types(ledger, "TASK_A")) == ["TASK_CREATED", "TASK_QUEUED"]
    assert {i["event_type"] for i in report["appended"]} == {"TASK_CREATED", "TASK_QUEUED"} and report["unrecoverable"] == []
    again = reconcile_lifecycle(queue, ledger)
    assert again["appended"] == [] and len(types(ledger, "TASK_A")) == 2           # idempotent
    assert all(e["payload"].get("actor") == ACTOR for e in ledger.read_for_task("TASK_A"))


def test_a_waiting_task_gets_a_blocked_event_not_a_queued_one(tmp_path):
    orch, queue, ledger = world(tmp_path)
    orch.submit(manifest("TASK_PARENT"))
    crash_after_queue(orch, "TASK_CHILD", dependencies=["TASK_PARENT"], key="k2")
    reconcile_lifecycle(queue, ledger)
    kinds = types(ledger, "TASK_CHILD")
    assert "TASK_CREATED" in kinds and "TASK_BLOCKED" in kinds and "TASK_QUEUED" not in kinds


def test_dry_run_reports_and_writes_nothing(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    before = (tmp_path / "ledger.jsonl").read_bytes() if (tmp_path / "ledger.jsonl").exists() else b""
    report = reconcile_lifecycle(queue, ledger, apply=False)
    after = (tmp_path / "ledger.jsonl").read_bytes() if (tmp_path / "ledger.jsonl").exists() else b""
    assert before == after and {i["event_type"] for i in report["missing"]} == {"TASK_CREATED", "TASK_QUEUED"} and report["applied"] is False


def test_it_never_writes_to_the_queue(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    before = (tmp_path / "queue.json").read_bytes()
    reconcile_lifecycle(queue, ledger)
    assert (tmp_path / "queue.json").read_bytes() == before


def test_original_events_are_never_duplicated(tmp_path):
    orch, queue, ledger = world(tmp_path)
    orch.submit(manifest("TASK_A"))                                             # the healthy path: the original events exist (no dedupe key)
    before = types(ledger, "TASK_A")
    report = reconcile_lifecycle(queue, ledger)
    assert types(ledger, "TASK_A") == before and report["appended"] == []


def test_a_task_that_moved_on_gets_only_the_creation_never_an_invented_history(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    queue.transition("TASK_A", "RUNNING")                                       # the history after creation is lost: it must not be invented
    report = reconcile_lifecycle(queue, ledger)
    assert types(ledger, "TASK_A") == ["TASK_CREATED"]
    assert report["unrecoverable"] == [{"task_id": "TASK_A", "event_type": "TASK_QUEUED|TASK_BLOCKED", "state": "RUNNING"}]


def test_a_malformed_record_gets_no_event(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    data = json.loads((tmp_path / "queue.json").read_text())
    tasks = data["tasks"] if "tasks" in data else data
    key = next(iter(tasks))
    tasks[key]["manifest"].pop("title")
    (tmp_path / "queue.json").write_text(json.dumps(data))
    report = reconcile_lifecycle(world(tmp_path)[1], ledger)
    assert types(ledger, "TASK_A") == [] and report["malformed"] == ["TASK_A"]


def test_events_without_a_task_are_reported_never_deleted(tmp_path):
    orch, queue, ledger = world(tmp_path)
    ledger.append("TASK_CREATED", "TASK_GHOST", {"title": "x", "task_type": "MAINTENANCE"})
    report = reconcile_lifecycle(queue, ledger)
    assert report["orphan_events"] == [{"task_id": "TASK_GHOST", "event_types": ["TASK_CREATED"]}] and types(ledger, "TASK_GHOST") == ["TASK_CREATED"]


def test_two_processes_reconciling_at_once_leave_exactly_one_event_each(tmp_path):
    orch, queue, ledger = world(tmp_path)
    for i in range(6):
        crash_after_queue(orch, "TASK_P%d" % i, key="k%d" % i)
    code = textwrap.dedent("""
        import sys
        sys.path.insert(0, %r)
        from orchestrator_v1.core.orchestrator import Orchestrator
        from orchestrator_v1.core.task_lifecycle_reconciler import reconcile_lifecycle
        o = Orchestrator(queue_path=%r, ledger_path=%r)
        reconcile_lifecycle(o.queue, o.ledger)
    """) % (str(SERVER), str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl"))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code]) for _ in range(3)]
    assert [p.wait(timeout=120) for p in procs] == [0, 0, 0]
    for i in range(6):
        assert sorted(types(ledger, "TASK_P%d" % i)) == ["TASK_CREATED", "TASK_QUEUED"]


def test_research_proposals_are_left_to_the_decision_reconciler(tmp_path):
    orch, queue, ledger = world(tmp_path)
    crash_after_queue(orch, "TASK_A")
    data = json.loads((tmp_path / "queue.json").read_text())
    tasks = data["tasks"] if "tasks" in data else data
    tasks[next(iter(tasks))]["approval_effect"] = "ACCEPT_ONLY"
    (tmp_path / "queue.json").write_text(json.dumps(data))
    reconcile_lifecycle(world(tmp_path)[1], ledger)
    assert types(ledger, "TASK_A") == []
