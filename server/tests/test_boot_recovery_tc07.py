"""TC-07 / M3 - recovery through the CANONICAL BOOT. A first process works on the SAME state files the service uses and is killed at a chosen point;
then the real service module is booted in a fresh process (`import app`: the production boot path, isolated state dir, no network) and NOTHING in the test calls a
recovery function: the outcome is read from the files and from the boot witness. Boots the module, not an HTTP server (limit declared in the report)."""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
TASK = "TASK_BRIDGE"

FIRST = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path
    SERVER = Path(sys.argv[1]); state = Path(sys.argv[2]); crash = sys.argv[3]
    for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
        sys.path.insert(0, p)
    from test_local_agent_bridge_v1 import manifest
    from jarvis_v1.free_coding_worker import FreeCodingWorkerHandler
    from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1
    from orchestrator_v1.core.orchestrator import Orchestrator
    project = state.parent / "project"; (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "src" / "sample.py").write_text("VALUE = 1\\n", encoding="utf-8")
    orch = Orchestrator(state / "task_queue_v1.json", state / "event_ledger_v1.jsonl")
    orch.register_local_handler("conversational_programming", FreeCodingWorkerHandler(project_root=project, workspace_root=state.parent / "ws"))
    bridge = LocalAgentBridgeV1(orch, state_path=state / "local_agent_bridge_v1.json", secret="s" * 48)
    orch.set_local_bridge(bridge); bridge.heartbeat("pc-1", ["complex_code_change"])
    orch.submit(manifest(), action="conversational_programming", action_params={"execution_plan": {"intent": "PATCH"}, "test_commands": []})
    assert orch.process_task("TASK_BRIDGE")["state"] == "WAITING_PROVIDER"
    lease = bridge.claim("pc-1", ["complex_code_change"])["lease"]
    def die(): os._exit(77)
    if crash == "after_queue":
        real = orch.ledger.append_once
        orch.ledger.append_once = lambda et, *a, **k: die() if et == "APPROVAL_REQUIRED" else real(et, *a, **k)
    if crash == "after_bridge_state":
        bridge._delivered = lambda *a, **k: die()
    if crash == "no_receipt":                            # an applied state that carries NO receipt of this intent
        def other_path(task_id, **k):
            orch.queue.transition(task_id, "WAITING_APPROVAL", approval_effect="REQUEUE"); die()
        orch.accept_local_bridge_result = other_path
    RESPONSE = json.dumps({"summary": "bounded", "changes": [{"path": "src/sample.py", "content": "VALUE = 2\\n"}]})
    bridge.submit_result("TASK_BRIDGE", "pc-1", lease["token"], "r1", RESPONSE, {"passed": True, "model": "m", "test_results": []})
''')

BOOT = textwrap.dedent('''
    import json, sys
    sys.path.insert(0, sys.argv[1])
    import app                                            # the production boot path: recovery runs here, nowhere else
    print("HEALTH=" + json.dumps(app.BRIDGE_STARTUP_HEALTH))
''')


def run_first(tmp, crash):
    script = tmp / "first.py"; script.write_text(FIRST, encoding="utf-8")
    state = tmp / "jarvis"; state.mkdir(exist_ok=True)
    return subprocess.run([sys.executable, "-I", str(script), str(SERVER), str(state), crash], capture_output=True, text=True, timeout=240)


def boot(tmp):
    script = tmp / "boot.py"; script.write_text(BOOT, encoding="utf-8")
    env = {"PATH": __import__("os").environ.get("PATH", ""), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", ""), "TEMP": str(tmp), "TMP": str(tmp),
           "JARVIS_STATE_DIR": str(tmp / "jarvis"), "NEXUS_DB_PATH": str(tmp / "nexus.db"), "NEXUS_LOCAL_AGENT_BRIDGE_SECRET": "s" * 48}
    out = subprocess.run([sys.executable, "-I", str(script), str(SERVER)], capture_output=True, text=True, timeout=300, env=env, cwd=str(tmp))
    line = next((l for l in out.stdout.splitlines() if l.startswith("HEALTH=")), None)
    assert line, (out.stdout[-600:], out.stderr[-800:])
    return json.loads(line[7:])


def files(tmp):
    state = tmp / "jarvis"
    queue = json.loads((state / "task_queue_v1.json").read_text(encoding="utf-8"))
    tasks = queue.get("tasks", queue)
    record = tasks[TASK] if isinstance(tasks, dict) else next(t for t in tasks if t["task_id"] == TASK)
    events = [json.loads(l) for l in (state / "event_ledger_v1.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    job = json.loads((state / "local_agent_bridge_v1.json").read_text(encoding="utf-8"))["jobs"][TASK]
    count = lambda t: len([e for e in events if e.get("task_id") == TASK and e.get("event_type") == t])
    return record, job, count


def test_a_boot_settles_a_result_that_was_applied_but_never_reported(tmp_path):
    assert run_first(tmp_path, "after_queue").returncode == 77
    record, job, count = files(tmp_path)
    assert job["status"] == "FINALIZING" and count("APPROVAL_REQUIRED") == 0 and count("RESULT_DELIVERED") == 0
    health = boot(tmp_path)
    assert health["finalizing_reconcile"] == "OK" and health["delivery_reconcile"] == "OK" and health["delivery_health"] == "OK"
    record, job, count = files(tmp_path)
    assert job["status"] == "COMPLETED" and job["delivery"] == "DELIVERED" and (count("APPROVAL_REQUIRED"), count("RESULT_DELIVERED")) == (1, 1)
    boot(tmp_path)                                                                                    # a second boot changes nothing
    _, _, count = files(tmp_path)
    assert (count("APPROVAL_REQUIRED"), count("RESULT_DELIVERED")) == (1, 1)


def test_a_boot_settles_a_completed_job_whose_delivery_was_never_written(tmp_path):
    """The case VEGETA TC06 named: reconcile_finalizing never visits COMPLETED/PENDING jobs; only the delivery step of the boot can settle them."""
    assert run_first(tmp_path, "after_bridge_state").returncode == 77
    _, job, count = files(tmp_path)
    assert job["status"] == "COMPLETED" and job["delivery"] == "PENDING" and count("RESULT_DELIVERED") == 0
    health = boot(tmp_path)
    assert health["delivery_reconcile"] == "OK" and health["delivery_health"] == "OK"
    _, job, count = files(tmp_path)
    assert job["delivery"] == "DELIVERED" and count("RESULT_DELIVERED") == 1


def test_a_boot_never_delivers_an_applied_state_that_has_no_receipt(tmp_path):
    assert run_first(tmp_path, "no_receipt").returncode == 77
    record, job, count = files(tmp_path)
    assert job["status"] == "FINALIZING" and record["state"] == "WAITING_APPROVAL" and "bridge_receipt" not in record
    health = boot(tmp_path)
    assert health["delivery_health"].startswith("DEGRADED") and "finalizing_open=1" in health["delivery_health"]       # visible, not silent
    record, job, count = files(tmp_path)
    assert job["status"] == "FINALIZING" and count("RESULT_DELIVERED") == 0
