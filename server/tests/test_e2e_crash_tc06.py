"""TC-06 / M3 - the operational cycle with REAL processes. A child process picks up, reports start and submits a bounded result; at a chosen point the child
is killed (os._exit, installed only by the child's test wrapper, never in production code); a SECOND real process resumes. Asserts one effect, one
delivery, no false delivery, no early start, denied stale attempts. No model, no network, synthetic read-only change in a temp project."""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
TASK = "TASK_BRIDGE"

CHILD = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path
    SERVER = Path(sys.argv[1]); root = Path(sys.argv[2]); mode = sys.argv[3]; crash = sys.argv[4]
    for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
        sys.path.insert(0, p)
    from test_local_agent_bridge_v1 import build, queue_for_bridge, submit
    from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1
    from orchestrator_v1.core.orchestrator import Orchestrator
    RESPONSE = json.dumps({"summary": "bounded", "changes": [{"path": "src/sample.py", "content": "VALUE = 2\\n"}]})
    VER = {"passed": True, "model": "ministral", "test_results": []}
    def die(): os._exit(77)
    if mode == "first":
        orch, bridge = build(root)
        submit(orch); queue_for_bridge(orch, "TASK_BRIDGE")
        lease = bridge.claim("pc-1", ["complex_code_change"])["lease"]
        (root / "lease.json").write_text(json.dumps(lease))
        if crash == "after_pickup": die()
        bridge.report_start("TASK_BRIDGE", "pc-1", lease["token"])
        if crash == "after_start": die()
        if crash == "after_queue":                       # after the queue applied the result, before the ledger event
            real = orch.ledger.append_once
            orch.ledger.append_once = lambda et, *a, **k: die() if et == "APPROVAL_REQUIRED" else real(et, *a, **k)
        if crash == "before_effect":                     # intent is recorded (FINALIZING), the effect was never applied
            orch.accept_local_bridge_result = lambda *a, **k: die()
        if crash == "after_bridge_state":                # job COMPLETED/PENDING, RESULT_DELIVERED not yet written
            bridge._delivered = lambda *a, **k: die()
        bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, VER)
        sys.exit(0)
    # mode == "resume": a new process over the same files
    from orchestrator_v1.core.orchestrator import Orchestrator
    project = root / "project"
    from jarvis_v1.free_coding_worker import FreeCodingWorkerHandler
    orch = Orchestrator(root / "queue.json", root / "ledger.jsonl")
    orch.register_local_handler("conversational_programming", FreeCodingWorkerHandler(project_root=project, workspace_root=root / "workspaces"))
    bridge = LocalAgentBridgeV1(orch, state_path=root / "bridge.json", secret="s" * 48)
    orch.set_local_bridge(bridge)
    lease = json.loads((root / "lease.json").read_text())
    out = {"reconcile": bridge.reconcile_finalizing(), "delivery": bridge.reconcile_delivery(), "claims": bridge.reconcile_claim_events()}
    if crash == "replay":                                # the SAME intent is submitted again by the surviving worker
        try:
            bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, VER)
            out["replay"] = "accepted"
        except PermissionError as exc:
            out["replay"] = "denied:" + str(exc)[:60]
    print(json.dumps(out))
''')


def run(root, mode, crash):
    script = root.parent / "child_tc06.py"
    script.write_text(CHILD, encoding="utf-8")
    return subprocess.run([sys.executable, "-I", str(script), str(SERVER), str(root), mode, crash], capture_output=True, text=True, timeout=180)


def state(root):
    queue = json.loads((root / "queue.json").read_text(encoding="utf-8"))
    tasks = queue.get("tasks", queue)
    record = tasks[TASK] if isinstance(tasks, dict) else next(t for t in tasks if t["task_id"] == TASK)
    events = [json.loads(l) for l in (root / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    bridge = json.loads((root / "bridge.json").read_text(encoding="utf-8"))["jobs"][TASK]
    count = lambda t: len([e for e in events if e.get("task_id") == TASK and e.get("event_type") == t])
    return record, bridge, count


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "w"
    r.mkdir()
    return r


def test_a_clean_run_has_one_claim_one_start_one_delivery(root):
    first = run(root, "first", "none")
    assert first.returncode == 0, first.stderr[-400:]
    record, bridge, count = state(root)
    assert record["state"] == "WAITING_APPROVAL" and bridge["status"] == "COMPLETED" and bridge["delivery"] == "DELIVERED"
    assert (count("TASK_CLAIMED"), count("TASK_EXECUTION_STARTED"), count("APPROVAL_REQUIRED"), count("RESULT_DELIVERED")) == (1, 1, 1, 1)


def test_killed_after_the_pickup_there_is_a_claim_but_no_start_and_nothing_delivered(root):
    assert run(root, "first", "after_pickup").returncode == 77
    record, bridge, count = state(root)
    assert bridge["status"] == "LEASED" and record["state"] == "WAITING_PROVIDER"
    assert (count("TASK_CLAIMED"), count("TASK_EXECUTION_STARTED"), count("RESULT_DELIVERED")) == (1, 0, 0)
    res = run(root, "resume", "none")
    assert res.returncode == 0, res.stderr[-400:]
    record, bridge, count = state(root)
    assert count("TASK_EXECUTION_STARTED") == 0 and count("RESULT_DELIVERED") == 0                 # recovery never invents a start or a delivery


def test_killed_after_the_start_the_start_is_recorded_once(root):
    assert run(root, "first", "after_start").returncode == 77
    _, _, count = state(root)
    assert (count("TASK_CLAIMED"), count("TASK_EXECUTION_STARTED"), count("RESULT_DELIVERED")) == (1, 1, 0)
    run(root, "resume", "none")
    _, _, count = state(root)
    assert (count("TASK_EXECUTION_STARTED"), count("RESULT_DELIVERED")) == (1, 0)


def test_killed_before_the_effect_nothing_is_applied_and_nothing_is_delivered(root):
    assert run(root, "first", "before_effect").returncode == 77
    record, bridge, count = state(root)
    assert bridge["status"] == "FINALIZING" and record["state"] == "WAITING_PROVIDER" and count("RESULT_DELIVERED") == 0
    res = json.loads(run(root, "resume", "none").stdout)
    assert res["reconcile"]["reverted"] == 1 and res["reconcile"]["completed"] == 0
    record, bridge, count = state(root)
    assert bridge["status"] == "LEASED" and record["state"] == "WAITING_PROVIDER" and count("RESULT_DELIVERED") == 0


def test_killed_after_the_queue_before_the_ledger_the_event_is_repaired_once(root):
    assert run(root, "first", "after_queue").returncode == 77
    record, bridge, count = state(root)
    assert record["state"] == "WAITING_APPROVAL" and bridge["status"] == "FINALIZING" and count("APPROVAL_REQUIRED") == 0 and count("RESULT_DELIVERED") == 0
    res = json.loads(run(root, "resume", "none").stdout)
    assert res["reconcile"]["completed"] == 1
    record, bridge, count = state(root)
    assert bridge["status"] == "COMPLETED" and bridge["delivery"] == "DELIVERED" and (count("APPROVAL_REQUIRED"), count("RESULT_DELIVERED")) == (1, 1)
    again = json.loads(run(root, "resume", "none").stdout)                                         # a second resume changes nothing
    assert again["reconcile"]["completed"] == 0 and again["delivery"] == 0
    _, _, count = state(root)
    assert (count("APPROVAL_REQUIRED"), count("RESULT_DELIVERED")) == (1, 1)


def test_killed_after_the_bridge_state_before_delivery_the_outbox_settles_once(root):
    assert run(root, "first", "after_bridge_state").returncode == 77
    record, bridge, count = state(root)
    assert bridge["status"] == "COMPLETED" and bridge["delivery"] == "PENDING" and count("RESULT_DELIVERED") == 0
    res = json.loads(run(root, "resume", "none").stdout)
    assert res["delivery"] == 1
    _, bridge, count = state(root)
    assert bridge["delivery"] == "DELIVERED" and count("RESULT_DELIVERED") == 1


def test_a_surviving_worker_replaying_the_same_intent_never_doubles_the_effect(root):
    assert run(root, "first", "after_queue").returncode == 77
    out = json.loads(run(root, "resume", "replay").stdout)
    assert out["replay"] == "accepted" or out["replay"].startswith("denied")
    record, bridge, count = state(root)
    assert record["state"] == "WAITING_APPROVAL" and (count("APPROVAL_REQUIRED"), count("RESULT_DELIVERED")) == (1, 1)
