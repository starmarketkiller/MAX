"""Wave 02 synthetic checks. They do not bind port 8765 or start Aider."""
import tempfile
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from jarvis_v1.performance.temp_stream_gateway import run_generation
from jarvis_v1.dispatch.wave02_worker import main as worker_main


def test_timeout_drains_every_chunk():
    seen = []

    def chunks():
        yield "a"
        yield "b"
        seen.append("finished")

    result = run_generation(chunks(), authorized=True, deadline_s=0, on_token=lambda _chunk: None)
    assert seen == ["finished"]
    assert result["text"] == "ab"
    assert result["timed_out"] is True


def test_unauthorized_generation_does_not_start():
    started = {"value": False}

    def chunks():
        started["value"] = True
        yield "x"

    result = run_generation(chunks(), authorized=False, deadline_s=5, on_token=lambda _chunk: None)
    assert result["started"] is False
    assert started["value"] is False



_CHILD_SUBMIT = (
    "import sys; sys.path[:0] = [sys.argv[1], sys.argv[1] + '/tests']\n"
    "from orchestrator_v1.core.task_queue import TaskQueue\n"
    "from test_durable_queue_dispatcher_v1 import manifest\n"
    "q = TaskQueue(sys.argv[2])\n"
    "[q.submit(manifest('TASK_' + sys.argv[3] + str(i))) for i in range(5)]\n"
)


def _three_processes_submit_to_one_queue(tmp_path):
    """BEHAVIOUR (replaces the textual claim): three real OS processes submit 5 tasks each to the SAME queue file."""
    import subprocess
    import sys as _sys
    from pathlib import Path as _Path
    from orchestrator_v1.core.task_queue import TaskQueue
    server = str(_Path(__file__).resolve().parents[1])
    path = str(tmp_path / "queue.json")
    TaskQueue(path)
    children = [subprocess.Popen([_sys.executable, "-B", "-c", _CHILD_SUBMIT, server, path, name], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True) for name in ("A", "B", "C")]
    outputs = [c.communicate(timeout=120) for c in children]
    assert [c.returncode for c in children] == [0, 0, 0], outputs
    stored = TaskQueue(path)._load()
    return sorted(stored)


def test_production_queue_lock_is_in_process_only():  # name kept for history; the lock is now also cross-process
    # Historical assertion (superseded by the multi-writer protection, 362fd475 / COR-23): `"single-process" in source`.
    # Replaced with a behavioural check: no submission is lost across real processes sharing one queue file.
    ids = _three_processes_submit_to_one_queue(__import__("pathlib").Path(tempfile.mkdtemp()))
    assert ids == sorted("TASK_%s%d" % (n, i) for n in "ABC" for i in range(5))
    source = (SERVER / "orchestrator_v1" / "core" / "task_queue.py").read_text(encoding="utf-8")
    assert "threading.RLock" in source and "IdentityLock" in source        # in-process guard AND cross-process writer lock
    worker = (SERVER / "jarvis_v1" / "dispatch" / "wave02_worker.py").read_text(encoding="utf-8")
    assert "DurableQueueDispatcher" not in worker


def _run(root, step, **kwargs):
    argv = ["--root", str(root), "--step", step]
    for key, value in kwargs.items():
        argv.extend(["--" + key.replace("_", "-"), str(value)])
    code = worker_main(argv)
    return code


def _spawn(root, step, **kwargs):
    argv = [sys.executable, "-m", "jarvis_v1.dispatch.wave02_worker", "--root", str(root), "--step", step]
    for key, value in kwargs.items():
        argv.extend(["--" + key.replace("_", "-"), str(value)])
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SERVER)
    return subprocess.Popen(argv, cwd=str(SERVER), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _finish(proc):
    out, err = proc.communicate(timeout=20)
    line = [item for item in out.splitlines() if item.startswith("{")][-1]
    return proc.returncode, json.loads(line), err


def test_multiprocess_handoff_permissions_timeout_and_conflict(tmp_path):
    root = tmp_path / "handoff"
    root.mkdir()
    assert _run(root, "create-escalation") == 1
    assert _run(root, "create") == 0
    assert _run(root, "approve-implicit") == 1
    assert _run(root, "approve") == 0
    go = root / "go.flag"
    first = _spawn(root, "claim", owner="worker-a", wait_file=go)
    second = _spawn(root, "claim", owner="worker-b", wait_file=go)
    time.sleep(0.2)
    go.write_text("go", encoding="utf-8")
    code_a, body_a, _err_a = _finish(first)
    code_b, body_b, _err_b = _finish(second)
    claimed = [body for code, body in ((code_a, body_a), (code_b, body_b)) if body.get("claimed")]
    missed = [body for code, body in ((code_a, body_a), (code_b, body_b)) if not body.get("claimed")]
    assert len(claimed) == 1 and len(missed) == 1
    winner = "worker-a" if body_a.get("claimed") else "worker-b"
    assert _run(root, "timeout", owner=winner) == 1
    state = json.loads((root / "queue.json").read_text(encoding="utf-8"))
    assert state["TASK_WAVE02"]["state"] == "FAILED"
    assert state["TASK_WAVE02"]["result_packet"]["error"] == "TIMEOUT"


def test_review_duplicate_and_interrupted_restart(tmp_path):
    review = tmp_path / "review"
    review.mkdir()
    assert _run(review, "create", task="TASK_REVIEW") == 0
    assert _run(review, "approve", task="TASK_REVIEW") == 0
    assert _run(review, "claim", task="TASK_REVIEW", owner="worker-a") == 0
    assert _run(review, "mark-running", task="TASK_REVIEW", owner="worker-a") == 0
    assert _run(review, "review-reject", task="TASK_REVIEW", owner="worker-a") == 0
    status = json.loads((review / "queue.json").read_text(encoding="utf-8"))["TASK_REVIEW"]["state"]
    assert status == "ESCALATION_REQUIRED"

    reports = tmp_path / "reports"
    reports.mkdir()
    assert _run(reports, "create", task="TASK_REPORT") == 0
    assert _run(reports, "approve", task="TASK_REPORT") == 0
    assert _run(reports, "claim", task="TASK_REPORT", owner="worker-a") == 0
    assert _run(reports, "mark-running", task="TASK_REPORT", owner="worker-a") == 0
    go = reports / "go.flag"
    one = _spawn(reports, "report-message", task="TASK_REPORT", owner="worker-a", wait_file=go)
    two = _spawn(reports, "report-message", task="TASK_REPORT", owner="worker-a",
                 correlation="corr-wave02", wait_file=go)
    time.sleep(0.2)
    go.write_text("go", encoding="utf-8")
    _code1, body1, _err1 = _finish(one)
    _code2, body2, _err2 = _finish(two)
    reasons = {body1["reason"], body2["reason"]}
    assert "report_recorded" in reasons
    assert "duplicate" in reasons

    interrupted = tmp_path / "interrupted"
    interrupted.mkdir()
    assert _run(interrupted, "create", task="TASK_INTERRUPT") == 0
    assert _run(interrupted, "approve", task="TASK_INTERRUPT") == 0
    assert _run(interrupted, "claim", task="TASK_INTERRUPT", owner="worker-a") == 0
    proc = _spawn(interrupted, "hold-running", task="TASK_INTERRUPT", owner="worker-a")
    for _ in range(50):
        queue = json.loads((interrupted / "queue.json").read_text(encoding="utf-8"))
        if queue["TASK_INTERRUPT"]["state"] == "RUNNING":
            break
        time.sleep(0.05)
    proc.kill()
    proc.wait(timeout=5)
    assert _run(interrupted, "recover", task="TASK_INTERRUPT", owner="restart") == 0
    final = json.loads((interrupted / "queue.json").read_text(encoding="utf-8"))["TASK_INTERRUPT"]
    assert final["state"] == "BLOCKED"
    assert final["recovery"]["classification"] == "ORPHANED_RUNNING_AFTER_RESTART"
