"""Lifecycle 02: one real deterministic pass, no production dispatcher, no second Evolution 08."""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from evolution_intake import project_mission_drafts
from jarvis_v1.authorized_mission_lifecycle import execute_claimed, run_authorized, waiting_provider_context
from jarvis_v1.operational_cycle import _manifest
from jarvis_v1.protective_state import ProtectiveState
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy
from orchestrator_v1.core.orchestrator import Orchestrator
from test_authorized_mission_lifecycle import _grant, _owner, _sources, _world

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent


def test_evolution_08_drafts_stay_non_executable():
    projected = project_mission_drafts({"drafts": [{
        "id": "gap-1", "work_item_id": "WI-1", "department_id": "research",
        "source_status": "blocked", "research_first": "PENDING",
        "body": {"requires": ["HUMAN_APPROVAL"]}, "asset_coverage": {}}]})
    assert projected["executable"] is False
    mission = projected["missions"][0]
    assert mission["executable"] is False
    assert mission["authorization_level"] == "NONE_DRAFT"
    assert mission["state"] == "PLANNED_NOT_AUTHORIZED"
    refused = run_authorized(
        mission, orchestrator=None, store=None, owner=_owner(), protective=None,
        plan_root=ROOT, sources=None, requirement_id="NEW-01")
    assert refused["reason"] == "DRAFT_NOT_AUTHORIZED"
    assert refused["enqueued"] is False


def test_a_deterministic_task_crosses_process_task_once(tmp_path):
    fixture = tmp_path / "fixture.txt"
    fixture.write_text("isolated", encoding="utf-8")
    digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
    orch, owner, store, protective = _world(tmp_path)
    execution = {"path": str(fixture), "expected_sha256": digest, "run": True}
    result = run_authorized(
        _grant(owner, "M2"), orchestrator=orch, store=store, owner=owner, protective=protective,
        plan_root=tmp_path / "plan", sources=_sources(tmp_path), requirement_id="NEW-01",
        execution=execution)
    assert result["execution_truth"] == "OBSERVED"
    assert result["process_task_called"] is True
    assert result["production_dispatcher_started"] is False
    assert result["atomic_result_commit"] == "WITHHELD"
    assert result["execution"]["result_packet_is_atomic_commit"] is False
    assert result["execution"]["resource_governor"]["blocked_tier0"] is False
    assert result["execution"]["review"]["approved"] is False
    assert result["execution"]["review"]["sent"] is False
    assert result["review_packet"]["approved"] is False
    assert result["review_packet"]["sent"] is False
    assert result["review_packet"]["invocation"] == "manual-handoff"
    assert result["measurement"]["production"] == "NOT_DONE"
    assert result["measurement"]["duplicate_claims"] == 0
    events = [row["event_type"] for row in orch.ledger.read_for_task(result["task_id"])]
    assert events.index("TASK_STARTED") > 0
    assert "TOOL_USED" in events
    reviews = [row for row in orch.ledger.read_for_task(result["task_id"]) if row["event_type"] == "REVIEW_COMPLETED"]
    assert len(reviews) == 2
    assert all(row["payload"]["approves"] is False for row in reviews)
    assert "APPROVAL_GRANTED" not in events
    context = waiting_provider_context(result)
    assert "token" not in json.dumps(context)
    again = run_authorized(
        _grant(owner, "M2"), orchestrator=orch, store=store, owner=owner, protective=protective,
        plan_root=tmp_path / "plan", sources=_sources(tmp_path), requirement_id="NEW-01",
        execution=execution)
    assert again["created"] is False
    assert again["execution"]["replay"] is False
    assert again["execution"]["process_task_called"] is False
    assert events.count("TASK_STARTED") == 1 or [row["event_type"] for row in orch.ledger.read_for_task(result["task_id"])].count("TASK_STARTED") == 1


def test_stop_before_execution_does_not_call_process_task(tmp_path):
    orch, owner, store, protective = _world(tmp_path)
    result = run_authorized(
        _grant(owner, "M3"), orchestrator=orch, store=store, owner=owner, protective=protective,
        plan_root=tmp_path / "plan", sources=_sources(tmp_path), requirement_id="NEW-01")
    protective_stop = ProtectiveState(tmp_path / "stop.json")
    (tmp_path / "stop.json").write_text(json.dumps({"mode": "STOP", "generation": 1}), encoding="utf-8")
    blocked = execute_claimed(orch, result["task_id"], orch.queue.get(result["task_id"])["dispatch_claim"]["token"],
                              protective=protective_stop)
    assert blocked["reason"] == "STOP"
    assert blocked["process_task_called"] is False
    assert orch.queue.get(result["task_id"])["state"] == "QUEUED"


def test_an_expired_wait_does_not_resume(tmp_path):
    orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    manifest = _manifest({"task_id": "TASK_WAIT", "title": "wait", "objective": "Compare evidence", "fixture": "fixture.txt"})
    orch.submit_idempotent(manifest, idempotency_scope="wait", idempotency_key="k")
    policy = NonBlockingPolicy(orch.queue, orch.ledger, probe=lambda _need: True, clock=lambda: 100)
    policy.block("TASK_WAIT", "RESOURCE", ["resource:model_load"], until=50)
    assert policy.evaluate()["resumed"] == []
    assert policy.evaluate()["unresumable"] == ["TASK_WAIT"]


def test_the_dispatcher_claim_event_is_idempotent(tmp_path):
    from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
    orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    manifest = _manifest({"task_id": "TASK_ONCE", "title": "once", "objective": "Compare evidence", "fixture": "fixture.txt"})
    orch.submit_idempotent(manifest, idempotency_scope="once", idempotency_key="k")
    dispatcher = DurableQueueDispatcher(orch, admit=lambda _task_id: False)
    assert dispatcher._dispatch_once() is True
    record = orch.queue.get("TASK_ONCE")
    attempt = record["dispatch_attempts"]
    _event, created = orch.ledger.append_once(
        "TASK_CLAIMED", "TASK_ONCE", {"owner_id": dispatcher.owner_id, "attempt": attempt},
        actor="durable_queue_dispatcher_v1", dedupe_key="TASK_CLAIMED:%s:%s" % ("TASK_ONCE", attempt))
    assert created is False
    claimed = [row for row in orch.ledger.read_all() if row["event_type"] == "TASK_CLAIMED"]
    assert len(claimed) == 1
    assert record["state"] == "BLOCKED"
    assert "TASK_STARTED" not in {row["event_type"] for row in orch.ledger.read_all()}


def test_the_bridge_completion_is_recorded_after_the_queue():
    source = (SERVER / "orchestrator_v1" / "core" / "dispatcher.py").read_text(encoding="utf-8")
    assert 'append_once("TASK_CLAIMED"' in source
    assert 'self.ledger.append("TASK_CLAIMED"' not in source
    bridge = (SERVER / "orchestrator_v1" / "core" / "orchestrator.py").read_text(encoding="utf-8")
    chunk = bridge.split("def accept_local_bridge_result", 1)[1].split("def _apply_lock", 1)[0]
    completed = chunk.split('decision="COMPLETED"', 1)[1]
    assert completed.find("self.queue.transition") < completed.find("append_once")


def test_two_processes_cannot_both_claim(tmp_path):
    orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    manifest = _manifest({"task_id": "TASK_RACE", "title": "race", "objective": "Compare evidence", "fixture": "fixture.txt"})
    orch.submit_idempotent(manifest, idempotency_scope="race", idempotency_key="k")
    code = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from orchestrator_v1.core.task_queue import TaskQueue\n"
        "got = TaskQueue(sys.argv[2]).claim_next(sys.argv[3])\n"
        "open(sys.argv[4], 'w', encoding='utf-8').write(got['task_id'] if got else '')\n"
    )
    marks = []
    procs = []
    for name in ("a", "b"):
        mark = tmp_path / (name + ".txt")
        marks.append(mark)
        procs.append(subprocess.Popen(
            [sys.executable, "-c", code, str(SERVER), str(tmp_path / "q.json"), name, str(mark)]))
    for proc in procs:
        assert proc.wait(timeout=30) == 0
    winners = [mark.read_text(encoding="utf-8") for mark in marks if mark.read_text(encoding="utf-8")]
    assert winners == ["TASK_RACE"]


def test_killing_the_claimer_does_not_replay_execution(tmp_path):
    orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    manifest = _manifest({"task_id": "TASK_KILL", "title": "kill", "objective": "Compare evidence", "fixture": "fixture.txt"})
    orch.submit_idempotent(manifest, idempotency_scope="kill", idempotency_key="k")
    code = (
        "import sys, time\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from orchestrator_v1.core.task_queue import TaskQueue\n"
        "got = TaskQueue(sys.argv[2]).claim_next('child')\n"
        "open(sys.argv[3], 'w', encoding='utf-8').write('claimed' if got else 'none')\n"
        "time.sleep(30)\n"
    )
    mark = tmp_path / "child.txt"
    proc = subprocess.Popen([sys.executable, "-c", code, str(SERVER), str(tmp_path / "q.json"), str(mark)])
    for _ in range(50):
        if mark.exists():
            break
        time.sleep(0.05)
    proc.kill()
    proc.wait(timeout=10)
    assert mark.read_text(encoding="utf-8") == "claimed"
    assert orch.queue.claim_next("parent") is None
    assert orch.queue.get("TASK_KILL")["dispatch_attempts"] == 1
    assert [row for row in orch.ledger.read_all() if row["event_type"] == "TASK_STARTED"] == []
    queue_path = tmp_path / "q.json"
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    data["TASK_KILL"]["dispatch_claim"]["lease_expires_at"] = "2000-01-01T00:00:00+00:00"
    queue_path.write_text(json.dumps(data), encoding="utf-8")
    recovered = orch.queue.claim_next("parent")
    assert recovered["task_id"] == "TASK_KILL"
    assert recovered["dispatch_attempts"] == 2
    assert [row for row in orch.ledger.read_all() if row["event_type"] == "TASK_STARTED"] == []
