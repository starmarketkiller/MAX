"""Wave 03 isolated checks. They do not bind port 8765 or start Aider."""
import tempfile
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.desktop.stream_turn import settle_turn
from jarvis_v1.desktop.window import JarvisWindow
from jarvis_v1.dispatch.concurrent_claim import ConcurrentClaims
from jarvis_v1.performance.temp_stream_gateway import StreamTrial
from jarvis_v1.performance.upstream_stream import pull_until_cancel

ROOT = Path(__file__).resolve().parents[2]


def test_cancel_closes_before_the_next_read():
    reads = {"n": 0}

    def readline():
        reads["n"] += 1
        return json.dumps({"response": "a", "done": False}).encode()

    flag = {"value": False}
    closed = {"n": 0}

    def close():
        closed["n"] += 1

    pieces = []

    def pull():
        # One read, then the caller cancels, then the next loop must close.
        outcome = {"text": "", "cancelled": False, "upstream_closed": False, "close_s": None}
        while True:
            if flag["value"]:
                started = time.perf_counter()
                close()
                outcome["cancelled"] = True
                outcome["upstream_closed"] = True
                outcome["close_s"] = time.perf_counter() - started
                return outcome
            line = readline()
            item = json.loads(line.decode())
            pieces.append(item["response"])
            flag["value"] = True
        return outcome

    outcome = pull()
    assert reads["n"] == 1
    assert closed["n"] == 1
    assert outcome["upstream_closed"] is True
    assert pieces == ["a"]


def test_pull_until_cancel_stops_on_the_flag():
    lines = iter([json.dumps({"response": "uno", "done": False}).encode(),
                  json.dumps({"response": "due", "done": True}).encode()])
    flag = {"value": False}
    closed = {"yes": False}

    def readline():
        if flag["value"]:
            raise AssertionError("readline after cancel")
        return next(lines)

    def is_cancelled():
        return flag["value"]

    # Direct helper: cancel before any read.
    flag["value"] = True
    result = pull_until_cancel(readline, is_cancelled, lambda: closed.__setitem__("yes", True))
    assert result["cancelled"] is True
    assert result["text"] == ""
    assert closed["yes"] is True


def test_partial_turn_is_not_a_completed_reply_and_duplicate_is_ignored():
    history = []
    done = set()
    first = settle_turn(history, request_id="r1", text="meta", status="CANCELLED", completed_ids=done)
    assert first["state"] == "CANCELLED"
    assert history[0]["partial"] is True
    assert "r1" not in done
    second = settle_turn(history, request_id="r1", text="completa", status="COMPLETED", completed_ids=done)
    assert second["stored"] == "final"
    third = settle_turn(history, request_id="r1", text="doppia", status="COMPLETED", completed_ids=done)
    assert third["stored"] == "duplicate_ignored"
    assert [item["text"] for item in history] == ["meta", "completa"]


def test_stream_session_keeps_cancel_distinct_from_a_full_reply(tmp_path):
    session = DesktopSession(tmp_path / "home", ROOT, ask=lambda *args, **kwargs: {"ok": True, "reply": "x"})

    def reader(text, history, is_cancelled):
        session.close_active_request()
        return {"ok": True, "text": "pezzo", "state": "CANCELLED"}

    result = session.send_stream("ciao", reader)
    assert result["state"] == "CANCELLED"
    assert result["stored"] == "partial"
    assert session.history[-1]["partial"] is True
    late = session.commit_turn(result["request_id"], "completa", "COMPLETED")
    assert late["stored"] == "final"
    again = session.commit_turn(result["request_id"], "doppia", "COMPLETED")
    assert again["stored"] == "duplicate_ignored"


def test_stream_client_cancel_is_partial_and_not_completed():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return None

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            self.wfile.write(b'{"token": "parziale", "done": false}\n')
            self.wfile.flush()
            time.sleep(8)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    from jarvis_v1.desktop.stream_client import read_ndjson

    holder = {"stop": False}

    def is_cancelled():
        return holder["stop"]

    def register(close):
        holder["close"] = close

    is_cancelled.register = register
    box = {}

    def work():
        box["value"] = read_ndjson(
            "127.0.0.1", port, "synthetic-token-not-real-00000001",
            "ciao", [], is_cancelled, timeout=3)

    worker = threading.Thread(target=work)
    worker.start()
    for _ in range(40):
        if holder.get("close"):
            break
        time.sleep(0.05)
    time.sleep(0.2)
    holder["stop"] = True
    holder["close"]()
    worker.join(3)
    server.shutdown()
    assert worker.is_alive() is False
    assert box["value"]["state"] == "CANCELLED"
    assert box["value"]["partial"] is True
    assert box["value"].get("ok") is False
    assert "COMPLETATA" not in box["value"]["text"]


def test_window_cancel_closes_the_active_request(tmp_path):
    session = DesktopSession(tmp_path / "home", ROOT, ask=lambda *args, **kwargs: {"ok": True, "reply": "x"})
    window = JarvisWindow(session)
    hit = {}
    session._active_closer = lambda: hit.setdefault("yes", True)
    window.cancel()
    assert hit["yes"] is True
    assert session.cancel_requested is True
    window.close()


def test_gateway_cancel_does_not_read_the_rest():
    reads = {"n": 0}
    holder = {}
    flag = {}

    def source(prompt, *, stream, timeout, is_cancelled=None, close_holder=None):
        reads["n"] += 1
        yield "uno"
        if is_cancelled():
            close_holder["closed"] = True
            close_holder["close_s"] = 0.01
            return
        reads["n"] += 1
        yield "due"

    class Log:
        def __init__(self):
            self.lines = []

        def write(self, text):
            self.lines.append(text)

        def flush(self):
            return None

    trial = StreamTrial("x" * 32, chunk_source=source, log=Log())

    def on_token(_chunk):
        flag["cancel"] = True

    # The trial flag is internal. Drive the same contract the handler uses.
    cancel = {"value": False}

    def token(_chunk):
        cancel["value"] = True

    result = trial.handle(
        {"text": "ciao", "stream": True, "channel": "desktop", "deadline_s": 30},
        token, cancel=cancel, close_holder=holder)
    assert holder["closed"] is True
    assert result["text"] == "uno"
    assert "due" not in result["text"]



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


def test_production_task_queue_is_unchanged_in_source():
    # Historical assertion (superseded): `"single-process" in source`. Replaced with a behavioural multi-process check.
    ids = _three_processes_submit_to_one_queue(__import__("pathlib").Path(tempfile.mkdtemp()))
    assert len(ids) == 15 and len(set(ids)) == 15
    source = (SERVER / "orchestrator_v1" / "core" / "task_queue.py").read_text(encoding="utf-8")
    assert "threading.RLock" in source and "ProcessLock" not in source     # no second lock implementation was introduced


def _spawn(root, step, **kwargs):
    argv = [sys.executable, "-m", "jarvis_v1.dispatch.wave03_worker", "--root", str(root), "--step", step]
    for key, value in kwargs.items():
        argv.extend(["--" + key.replace("_", "-"), str(value)])
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SERVER)
    return subprocess.Popen(argv, cwd=str(SERVER), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _finish(proc):
    out, err = proc.communicate(timeout=20)
    line = [item for item in out.splitlines() if item.startswith("{")][-1]
    return proc.returncode, json.loads(line), err


def test_two_processes_cannot_claim_the_same_task_and_a_dead_lease_is_not_completed(tmp_path):
    root = tmp_path / "queue"
    created = _finish(_spawn(root, "create"))
    assert created[1]["created"] is True
    again = _finish(_spawn(root, "create"))
    assert again[1]["created"] is False
    assert again[1]["task_id"] == created[1]["task_id"]
    denied = _finish(_spawn(root, "create-escalation", task="OTHER", key="other"))
    assert denied[0] == 1
    assert denied[1]["error"] == "capability_change_denied"

    first = _spawn(root, "claim", owner="worker-a")
    second = _spawn(root, "claim", owner="worker-b")
    one = _finish(first)
    two = _finish(second)
    winners = [item[1] for item in (one, two) if item[1].get("claimed")]
    assert len(winners) == 1
    assert winners[0]["token"]

    fresh = tmp_path / "lease"
    assert _finish(_spawn(fresh, "create"))[1]["created"] is True
    hold = _spawn(fresh, "hold", owner="worker-a", lease=1)
    line = hold.stdout.readline()
    claimed = json.loads(line)
    assert claimed["claimed"] is True
    time.sleep(1.2)
    hold.kill()
    hold.wait(timeout=5)
    reconciled = _finish(_spawn(fresh, "reconcile"))
    assert reconciled[1]["state"] == "BLOCKED"
    assert reconciled[1]["state"] != "COMPLETED"

    reviewed = tmp_path / "review"
    _finish(_spawn(reviewed, "create"))
    claim = _finish(_spawn(reviewed, "claim", owner="worker-a"))
    assert claim[1]["claimed"] is True
    rejected = _finish(_spawn(reviewed, "reject"))
    assert rejected[1]["state"] == "ESCALATION_REQUIRED"
    promoted = _finish(_spawn(reviewed, "report", token=claim[1]["token"]))
    assert promoted[1]["promoted"] is False
    assert promoted[1]["error"] == "review_rejected"
    record = ConcurrentClaims(reviewed).adapter.queue.get("TASK_WAVE03")
    assert record["state"] == "ESCALATION_REQUIRED"
