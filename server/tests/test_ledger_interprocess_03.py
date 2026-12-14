"""COR-23: every Event Ledger writer is serialized across processes (not just threads). Synthetic fixtures, no network.

Reproduced hazard before the delta: append() inspected the tail, truncated an "incomplete" fragment and appended under a
thread-only lock, so two processes that both saw the same crash fragment could truncate each other's fresh event away."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SERVER = str(Path(__file__).resolve().parents[1])
CHILD = r"""
import sys, time, os
sys.path.insert(0, sys.argv[1])
from orchestrator_v1.core.ledger import EventLedger
path, go, tag, n = sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
while not os.path.exists(go):
    time.sleep(0.001)
led = EventLedger(path=path)
for i in range(n):
    led.append("TASK_CREATED", "T_" + tag, {"i": i})
"""
ONCE_CHILD = r"""
import sys, time, os
sys.path.insert(0, sys.argv[1])
from orchestrator_v1.core.ledger import EventLedger
path, go = sys.argv[2], sys.argv[3]
while not os.path.exists(go):
    time.sleep(0.001)
ev, created = EventLedger(path=path).append_once("TASK_CREATED", "T_ONCE", {}, dedupe_key="same-key")
print("CREATED" if created else "EXISTING")
"""


def spawn(script, *args):
    return subprocess.Popen([sys.executable, "-I", "-c", script, SERVER, *map(str, args)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)


def finish(procs):
    out = []
    for p in procs:
        o, e = p.communicate(timeout=120)
        assert p.returncode == 0, e
        out.append(o.strip())
    return out


def lines(path):
    raw = Path(path).read_bytes().decode("utf-8")
    return [json.loads(x) for x in raw.split("\n") if x.strip()]


@pytest.mark.parametrize("round_", range(4))
def test_concurrent_processes_over_a_crash_fragment_lose_no_event(tmp_path, round_):
    path, go = tmp_path / "l.jsonl", tmp_path / "go"
    first = {"event_id": "evt_seed", "event_type": "TASK_CREATED", "task_id": "T_SEED", "timestamp": "2026-01-01T00:00:00Z",
             "tenant_id": "default", "payload": {"actor": "seed"}}
    path.write_bytes(json.dumps(first).encode() + b"\n" + b'{"event_id": "evt_half", "event_ty')   # crash left a fragment
    procs = [spawn(CHILD, path, go, f"P{k}", 1) for k in range(6)]
    time.sleep(1.0)                                   # all children are waiting at the barrier
    go.write_text("go")
    finish(procs)
    got = lines(path)
    tasks = sorted(e["task_id"] for e in got)
    assert tasks == sorted(["T_SEED"] + [f"T_P{k}" for k in range(6)])
    assert len({e["event_id"] for e in got}) == len(got)


def test_many_appends_from_many_processes_are_all_present_and_unmerged(tmp_path):
    path, go = tmp_path / "l.jsonl", tmp_path / "go"
    procs = [spawn(CHILD, path, go, f"P{k}", 30) for k in range(5)]
    time.sleep(1.0)
    go.write_text("go")
    finish(procs)
    got = lines(path)
    assert len(got) == 150
    for k in range(5):
        assert [e["payload"]["i"] for e in got if e["task_id"] == f"T_P{k}"] == list(range(30))   # per-writer order kept


def test_append_once_from_many_processes_creates_exactly_one_event(tmp_path):
    path, go = tmp_path / "l.jsonl", tmp_path / "go"
    procs = [spawn(ONCE_CHILD, path, go) for _ in range(6)]
    time.sleep(1.0)
    go.write_text("go")
    results = finish(procs)
    assert sorted(results).count("CREATED") == 1 and results.count("EXISTING") == 5
    assert len([e for e in lines(path) if e["task_id"] == "T_ONCE"]) == 1


def test_a_held_writer_lock_makes_append_fail_closed_without_writing(tmp_path):
    from orchestrator_v1.core.identity_lock import IdentityLock
    from orchestrator_v1.core.ledger import EventLedger
    led = EventLedger(path=str(tmp_path / "l.jsonl"))
    led.append_lock_timeout = 0.3
    before = Path(led.path).read_bytes() if Path(led.path).exists() else b""
    with IdentityLock(led.path + ".append", timeout=5.0, label="test-holder"):
        holder_ok = True
        child = subprocess.run([sys.executable, "-I", "-c", CHILD_ONE_TIMEOUT, SERVER, led.path], capture_output=True, text=True, timeout=60)
    assert holder_ok and "TIMEOUT" in child.stdout, child.stdout + child.stderr
    assert (Path(led.path).read_bytes() if Path(led.path).exists() else b"") == before     # nothing written
    led.append("TASK_CREATED", "T_AFTER", {})                                            # lock released -> works again
    assert [e["task_id"] for e in lines(led.path)] == ["T_AFTER"]


CHILD_ONE_TIMEOUT = r"""
import sys
sys.path.insert(0, sys.argv[1])
from orchestrator_v1.core.ledger import EventLedger
led = EventLedger(path=sys.argv[2])
led.append_lock_timeout = 0.3
try:
    led.append("TASK_CREATED", "T_BLOCKED", {})
    print("WROTE")
except TimeoutError:
    print("TIMEOUT")
"""
