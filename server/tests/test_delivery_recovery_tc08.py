"""TC-08 / M1 + M2 - delivery recovery and result identity.
M1: a TRANSIENT repair failure is retried a bounded number of times then parked TRANSIENT_EXHAUSTED (explicitly recoverable, same attempt only);
an UNREPAIRABLE receipt and an identity mismatch are blocked at once and never retried; no duplicate RESULT_DELIVERED in any path.
M2: the bridge-store job, its receipt, the queue record and the ledger event describe the SAME task/claim/attempt/bridge/result/digest; real concurrent
processes and kill points cannot produce two deliveries."""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from test_research_receipt_tc07 import ResearchBridge, RESPONSE, TASK, VER, events, job, world  # noqa: E402,F401

MAX = ResearchBridge.MAX_DELIVERY_REPAIR_ATTEMPTS


def completed_pending(tmp_path, monkeypatch):
    """A COMPLETED job with delivery PENDING: the result is applied, RESULT_DELIVERED has not been written."""
    orch, bridge, lease = world(tmp_path)
    monkeypatch.setattr(bridge, "_delivered", lambda *a, **k: (_ for _ in ()).throw(OSError("died before RESULT_DELIVERED")))
    with pytest.raises(OSError):
        bridge.submit_result(TASK, "pc-1", lease["token"], "r1", RESPONSE, VER)
    assert job(bridge)["delivery"] == "PENDING"
    return orch, ResearchBridge(orch, state_path=bridge.state_path, secret="s" * 48)


def flaky_repair(orch, failures):
    real, state = orch.repair_local_bridge_events, {"left": failures, "calls": 0}

    def repair(task_id):
        state["calls"] += 1
        if state["left"] > 0:
            state["left"] -= 1
            raise OSError("ledger unavailable: secret-path-should-not-leak")
        return real(task_id)
    orch.repair_local_bridge_events = repair
    return state


# ---- M1 ------------------------------------------------------------------------------------------------------------------------------------
def test_a_transient_repair_failure_is_retried_and_settles_once(tmp_path, monkeypatch):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    flaky_repair(orch, MAX - 1)
    for _ in range(MAX - 1):
        assert bridge.reconcile_delivery() == 0 and job(bridge)["delivery"] == "PENDING"       # still owed, still eligible
    assert bridge.reconcile_delivery() == 1 and job(bridge)["delivery"] == "DELIVERED"
    assert len(events(orch, "RESULT_DELIVERED")) == 1 and job(bridge)["delivery_attempts"] == MAX - 1


def test_the_transient_retry_is_bounded_and_the_exhausted_state_is_not_eligible_for_ordinary_replay(tmp_path, monkeypatch):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    state = flaky_repair(orch, 10 * MAX)
    for _ in range(MAX + 3):
        bridge.reconcile_delivery()
    j = job(bridge)
    assert j["delivery"] == "BLOCKED_EVENT_REPAIR" and j["delivery_blocked_reason"] == "TRANSIENT_EXHAUSTED" and j["delivery_attempts"] == MAX
    assert state["calls"] == MAX, "an exhausted delivery must not be retried indefinitely"
    assert events(orch, "RESULT_DELIVERED") == [] and "secret-path" not in json.dumps(j), "only the exception class is recorded"
    assert j["delivery_last_error"] == "OSError"                      # the class name, nothing else
    assert bridge.delivery_health()["blocked_retryable"] == 1


def test_explicit_recovery_of_the_same_attempt_settles_exactly_once_and_survives_a_restart(tmp_path, monkeypatch):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    state = flaky_repair(orch, MAX)
    for _ in range(MAX):
        bridge.reconcile_delivery()
    assert job(bridge)["delivery"] == "BLOCKED_EVENT_REPAIR"
    restarted = ResearchBridge(orch, state_path=bridge.state_path, secret="s" * 48)             # a restart does not lose the parked state
    assert restarted.reconcile_delivery() == 0 and job(restarted)["delivery"] == "BLOCKED_EVENT_REPAIR"
    assert restarted.retry_blocked_delivery(TASK, "r1") is True
    j = job(restarted)
    assert j["delivery"] == "DELIVERED" and j["delivery_recoveries"] == 1 and len(events(orch, "RESULT_DELIVERED")) == 1
    with pytest.raises(PermissionError):
        restarted.retry_blocked_delivery(TASK, "r1")                                              # nothing left to recover; no second event
    assert len(events(orch, "RESULT_DELIVERED")) == 1


def test_a_recovery_for_another_result_or_a_changed_record_is_refused(tmp_path, monkeypatch):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    flaky_repair(orch, 10 * MAX)
    for _ in range(MAX):
        bridge.reconcile_delivery()
    with pytest.raises(PermissionError):
        bridge.retry_blocked_delivery(TASK, "r-OTHER")
    rec = orch.queue.get(TASK)
    orch.queue.annotate(TASK, bridge_receipt=dict(rec["bridge_receipt"], attempt=rec["bridge_receipt"]["attempt"] + 5))   # the record no longer proves THIS attempt
    with pytest.raises(PermissionError):
        bridge.retry_blocked_delivery(TASK, "r1")
    assert job(bridge)["delivery"] == "BLOCKED_EVENT_REPAIR" and events(orch, "RESULT_DELIVERED") == []


def test_an_unrepairable_receipt_is_blocked_at_once_and_refuses_recovery(tmp_path, monkeypatch):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    orch.queue.annotate(TASK, bridge_receipt=dict(orch.queue.get(TASK)["bridge_receipt"], applied_state="BOGUS"))
    assert bridge.reconcile_delivery() == 0
    j = job(bridge)
    assert j["delivery"] == "BLOCKED_EVENT_REPAIR" and j["delivery_blocked_reason"] == "UNREPAIRABLE" and j.get("delivery_attempts", 0) == 0
    with pytest.raises(PermissionError):
        bridge.retry_blocked_delivery(TASK, "r1")
    assert bridge.delivery_health()["blocked_retryable"] == 0 and events(orch, "RESULT_DELIVERED") == []


# ---- M2 ------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("field,value", [("result_id", "r-FORGED"), ("result_digest", "0" * 64), ("result_bridge", "pc-EVIL")])
def test_a_job_whose_identity_fields_differ_from_its_receipt_is_never_delivered(tmp_path, monkeypatch, field, value):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    data = json.loads(Path(bridge.state_path).read_text(encoding="utf-8"))
    data["jobs"][TASK][field] = value
    Path(bridge.state_path).write_text(json.dumps(data), encoding="utf-8")
    forged = ResearchBridge(orch, state_path=bridge.state_path, secret="s" * 48)
    owed = forged._load()["jobs"][TASK]
    assert forged._deliver(TASK, owed.get("result_bridge"), owed.get("result_id")) is False
    assert job(forged)["delivery"] != "DELIVERED" and events(orch, "RESULT_DELIVERED") == []


def test_the_delivered_event_carries_the_bindings_it_was_delivered_under(tmp_path, monkeypatch):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    assert bridge.reconcile_delivery() == 1
    event = events(orch, "RESULT_DELIVERED")[0]["payload"]
    receipt = orch.queue.get(TASK)["bridge_receipt"]
    assert (event["result_id"], event["claim_id"], event["attempt"], event["result_digest"], event["bridge_id"]) == \
        (receipt["result_id"], receipt["claim_id"], receipt["attempt"], receipt["result_digest"], receipt["bridge_id"])


# ---- concurrency and kill points over real processes ---------------------------------------------------------------------------------------
WORKER = textwrap.dedent('''
    import sys
    from pathlib import Path
    SERVER = Path(sys.argv[1]); state = Path(sys.argv[2]); mode = sys.argv[3]
    for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
        sys.path.insert(0, p)
    from jarvis_v1.free_coding_worker import FreeCodingWorkerHandler
    from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1
    from orchestrator_v1.core.orchestrator import Orchestrator
    project = state / "project"
    orch = Orchestrator(state / "queue.json", state / "ledger.jsonl")
    orch.register_local_handler("conversational_programming", FreeCodingWorkerHandler(project_root=project, workspace_root=state / "workspaces"))
    bridge = LocalAgentBridgeV1(orch, state_path=state / "bridge.json", secret="s" * 48)
    orch.set_local_bridge(bridge)
    print("SETTLED=%d" % bridge.reconcile_delivery())
''')


def test_four_real_processes_reconciling_the_same_owed_delivery_write_one_event(tmp_path, monkeypatch):
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    state = Path(bridge.state_path).parent
    script = tmp_path / "w.py"; script.write_text(WORKER, encoding="utf-8")
    procs = [subprocess.Popen([sys.executable, "-I", str(script), str(SERVER), str(state), "x"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for _ in range(4)]
    outs = [p.communicate(timeout=300) for p in procs]
    assert all(p.returncode == 0 for p in procs), outs
    ledger = [json.loads(l) for l in (state / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len([e for e in ledger if e.get("task_id") == TASK and e.get("event_type") == "RESULT_DELIVERED"]) == 1
    data = json.loads((state / "bridge.json").read_text(encoding="utf-8"))["jobs"][TASK]
    assert data["delivery"] == "DELIVERED"


def test_a_kill_between_the_event_and_the_delivered_mark_leaves_one_event_after_recovery(tmp_path, monkeypatch):
    """The ledger event is written, the bridge store still says PENDING (the second store did not follow): recovery must not write a second event."""
    orch, bridge = completed_pending(tmp_path, monkeypatch)
    real_set = ResearchBridge._set_delivery
    monkeypatch.setattr(ResearchBridge, "_set_delivery", lambda self, *a, **k: (_ for _ in ()).throw(OSError("died after the event")))
    with pytest.raises(OSError):
        ResearchBridge(orch, state_path=bridge.state_path, secret="s" * 48).reconcile_delivery()
    assert len(events(orch, "RESULT_DELIVERED")) == 1 and job(bridge)["delivery"] == "PENDING"
    monkeypatch.setattr(ResearchBridge, "_set_delivery", real_set)
    assert ResearchBridge(orch, state_path=bridge.state_path, secret="s" * 48).reconcile_delivery() == 1
    assert len(events(orch, "RESULT_DELIVERED")) == 1 and job(bridge)["delivery"] == "DELIVERED"
