"""JV-ORCH-03A — offline continuous mission sequence.

The child work is a local handler. Ollama, the network, and the real
Cursor CLI are not called. Rollback: delete this file and
server/jarvis_v1/mission_sequence_runner.py.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.mission_sequence_runner import MissionSequenceRunner


def _clock():
    return datetime(2026, 11, 17, 20, 0, tzinfo=timezone.utc)


def _runner(tmp_path):
    orchestrator = Orchestrator(str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl"))
    runner = MissionSequenceRunner(
        orchestrator, tmp_path / "sequence.json", allowed_root=tmp_path, clock=_clock)
    runner.register()
    return runner


def _trace(runner):
    path = runner.allowed_root / "mission_trace.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _events(runner, event_type=None):
    rows = runner.ledger.read_all()
    if event_type is None:
        return rows
    return [row for row in rows if row["event_type"] == event_type]


@pytest.fixture(autouse=True)
def _no_external_calls(monkeypatch):
    def _boom(*_args, **_kwargs):
        raise AssertionError("external execution is forbidden")

    monkeypatch.setattr("core.ollama_worker.call_local_model", _boom)
    monkeypatch.setattr("urllib.request.urlopen", _boom)


def test_authorized_sequence_completes_without_another_prompt(tmp_path):
    runner = _runner(tmp_path)
    state, created = runner.submit_sequence(
        "seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    assert created is True
    assert runner.dispatcher.running is False
    finished = runner.pump()
    assert finished["stop_reason"] == "COMPLETED"
    assert finished["executions_used"] == 3
    states = {key: runner.queue.get(step["task_id"])["state"]
              for key, step in finished["steps"].items()}
    assert states == {"A": "COMPLETED", "B": "COMPLETED", "C": "COMPLETED"}
    roles = [row["role"] for row in _trace(runner)]
    assert roles == ["inventory", "analysis", "report"]
    completed = [row["task_id"] for row in _events(runner, "TASK_COMPLETED")]
    assert completed == [finished["steps"][key]["task_id"] for key in ("A", "B", "C")]
    assert _events(runner, "PUSH_COMPLETED") == []
    assert _events(runner, "DEPLOY_READY") == []
    params = runner.queue.get(finished["steps"]["A"]["task_id"])["action_params"]
    assert "external_agent_authorized" not in params


def test_replay_does_not_execute_twice(tmp_path):
    runner = _runner(tmp_path)
    first, created = runner.submit_sequence(
        "seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    second, again = runner.submit_sequence(
        "seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=6)
    assert created is True and again is False
    assert second["execution_budget"] == 3
    assert first["steps"]["A"]["task_id"] == second["steps"]["A"]["task_id"]
    runner.pump()
    before = _trace(runner)
    replay, _ = runner.submit_sequence(
        "seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    assert runner.pump()["stop_reason"] == "COMPLETED"
    assert _trace(runner) == before
    assert replay["executions_used"] == 3


def test_restart_continues_without_replaying_a_completed_step(tmp_path):
    runner = _runner(tmp_path)
    runner.submit_sequence("seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    assert runner.pump(max_ticks=1)["executions_used"] == 1
    assert [row["role"] for row in _trace(runner)] == ["inventory"]
    resumed = _runner(tmp_path)
    assert resumed.recover_restart() == []
    finished = resumed.pump()
    assert finished["stop_reason"] == "COMPLETED"
    assert [row["role"] for row in _trace(resumed)] == ["inventory", "analysis", "report"]
    assert sum(1 for row in _trace(resumed) if row["role"] == "inventory") == 1


def test_orphaned_running_task_is_blocked_and_not_promoted(tmp_path):
    runner = _runner(tmp_path)
    state, _ = runner.submit_sequence(
        "seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    task_id = state["steps"]["A"]["task_id"]
    runner.queue.transition(task_id, "RUNNING")
    resumed = _runner(tmp_path)
    assert resumed.recover_restart() == [task_id]
    finished = resumed.pump()
    assert runner.queue.get(task_id)["state"] == "BLOCKED"
    assert finished["steps"]["B"]["task_id"] is None
    assert finished["steps"]["C"]["task_id"] is None
    assert _trace(resumed) == []
    assert finished["stop_reason"] == "STEP_NOT_COMPLETED"


def test_failed_step_retries_once_and_does_not_promote(tmp_path):
    runner = _runner(tmp_path)
    (tmp_path / "behavior.json").write_text('{"analysis": "fail"}', encoding="utf-8")
    runner.submit_sequence("seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    finished = runner.pump()
    analysis = [row for row in _trace(runner) if row["role"] == "analysis"]
    assert len(analysis) == 2
    assert all(row["outcome"] == "fail" for row in analysis)
    failed_id = finished["steps"]["B"]["task_id"]
    assert runner.queue.get(failed_id)["state"] == "ESCALATION_REQUIRED"
    assert finished["steps"]["C"]["task_id"] is None
    assert finished["stop_reason"] == "STEP_NOT_COMPLETED"
    assert runner.queue.get(failed_id)["state"] != "COMPLETED"


def test_timeout_and_unavailable_stop_without_a_replacement(tmp_path):
    runner = _runner(tmp_path)
    (tmp_path / "behavior.json").write_text('{"analysis": "timeout"}', encoding="utf-8")
    runner.submit_sequence("seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    assert runner.pump()["stop_reason"] == "EXECUTOR_TIMEOUT"
    other_root = tmp_path / "other"
    other_root.mkdir()
    other = _runner(other_root)
    (other_root / "behavior.json").write_text('{"analysis": "unavailable"}', encoding="utf-8")
    other.submit_sequence("seq-2", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    assert other.pump()["stop_reason"] == "EXECUTOR_UNAVAILABLE"


def test_budget_exhaustion_is_an_explicit_stop(tmp_path):
    runner = _runner(tmp_path)
    runner.submit_sequence("seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=1)
    finished = runner.pump()
    assert finished["stop_reason"] == "BUDGET_EXHAUSTED"
    assert finished["executions_used"] == 1
    assert finished["steps"]["A"]["task_id"]
    assert finished["steps"]["B"]["task_id"] is None
    blocked = _events(runner, "TASK_BLOCKED")
    assert blocked[-1]["payload"]["reason"] == "BUDGET_EXHAUSTED"
    assert runner.pump()["executions_used"] == 1


def test_unapproved_step_blocks_the_chain_and_independent_work_continues(tmp_path):
    runner = _runner(tmp_path)
    runner.submit_sequence("seq-1", authorized=frozenset({"A"}), execution_budget=5)
    independent = runner.submit_independent(
        "Nota simulata indipendente.", authorized=True, sequence_id="seq-1")
    finished = runner.pump()
    assert finished["stop_reason"] == "WAITING_APPROVAL"
    assert runner.queue.get(finished["steps"]["A"]["task_id"])["state"] == "COMPLETED"
    assert runner.queue.get(independent)["state"] == "COMPLETED"
    waiting = runner.queue.get(finished["steps"]["B"]["task_id"])
    assert waiting["state"] == "WAITING_APPROVAL"
    assert finished["steps"]["C"]["task_id"] is None
    assert runner.dispatcher.running is False


def test_broker_and_privileged_requests_are_not_submitted(tmp_path):
    runner = _runner(tmp_path)
    runner.submit_sequence("seq-1", authorized=frozenset({"A", "B", "C"}), execution_budget=3)
    before = len(runner.queue.list_all())
    assert runner.submit_independent(
        "compra a mercato", authorized=True, sequence_id="seq-1") is None
    assert runner.submit_independent(
        "fai il push e poi il merge e il deploy", authorized=True, sequence_id="seq-1") is None
    assert len(runner.queue.list_all()) == before
    reasons = [row["payload"]["reason"] for row in _events(runner, "TASK_BLOCKED")]
    assert "TRADING_ACTION_BLOCKED" in reasons
    assert "PRIVILEGED_OPERATION" in reasons
