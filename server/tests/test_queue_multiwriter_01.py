"""Local cooperating writer qualification; no real queue or external services."""
import subprocess
import sys
from pathlib import Path

from orchestrator_v1.core.task_queue import TaskQueue
from test_durable_queue_dispatcher_v1 import manifest

SERVER = Path(__file__).resolve().parents[1]
CHILD = """
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/tests']
from orchestrator_v1.core.task_queue import TaskQueue
from test_durable_queue_dispatcher_v1 import manifest
q = TaskQueue(sys.argv[2])
print('READY', flush=True)
sys.stdin.readline()
for i in range(10):
    q.submit(manifest("TASK_" + sys.argv[3] + str(i)))
r = q.claim_next(sys.argv[3])
print(r['task_id'] if r else 'NONE', flush=True)
"""

def test_concurrent_processes_preserve_submissions_and_unique_claim(tmp_path):
    path = str(tmp_path / "queue.json")
    q = TaskQueue(path)
    q.submit(manifest("TASK_ONLY"))
    q.transition("TASK_ONLY", "QUEUED")
    children = [subprocess.Popen([sys.executable, "-c", CHILD, str(SERVER), path, prefix],
                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for prefix in ("A", "B")]
    try:
        for child in children:
            assert child.stdout.readline().strip() == "READY"
        for child in children:
            child.stdin.write("\n")
            child.stdin.flush()
        outputs = []
        for child in children:
            out, err = child.communicate(timeout=40)
            assert child.returncode == 0, err
            outputs.append(out.strip())
        assert sorted(outputs) == ["NONE", "TASK_ONLY"]
        assert len(q.list_all()) == 21
        assert {r["task_id"] for r in q.list_all()} == {"TASK_ONLY"} | {"TASK_" + p + str(i) for p in ("A", "B") for i in range(10)}
        assert q.get("TASK_ONLY")["dispatch_attempts"] == 1
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=10)

def test_nested_transactions_and_distinct_instances(tmp_path):
    path = str(tmp_path / "queue.json")
    q = TaskQueue(path)
    other = TaskQueue(path)
    q.submit(manifest("TASK_T"))
    q.transition("TASK_T", "WAITING_DEPENDENCY")
    assert q.try_promote("TASK_T")["state"] == "QUEUED"
    assert other.record_delivery_once("TASK_T", "key") is True
    assert q.record_delivery_once("TASK_T", "key") is False
