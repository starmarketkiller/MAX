"""Bounded dispatcher window. No model calls and no permanent service."""
import json
import tempfile
from pathlib import Path

from jarvis_v1.local_harness import aider_command
from jarvis_v1.nexus60_window import AUTHORIZED, REFUSED, git_oid, reconcile, run_window

WORK = Path(r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\harness-test")


def _workspace() -> Path:
    WORK.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=WORK))


def test_aider_file_parameter_is_explicit_and_confined():
    bare = aider_command("bounded check")
    filed = aider_command("bounded check", source_file="clamp.py")
    assert "--file" not in bare
    assert filed[filed.index("--file") + 1] == "clamp.py"
    assert "--yes-always" not in filed
    try:
        aider_command("bounded check", source_file=r"C:\clamp.py")
    except ValueError:
        rejected = True
    else:
        rejected = False
    assert rejected is True


def test_queue_and_ledger_are_not_reported_as_atomic():
    workspace = _workspace()
    queue = workspace / "queue.json"
    ledger = workspace / "ledger.jsonl"
    queue.write_text(json.dumps({"TASK_ONLY": {"task_id": "TASK_ONLY", "state": "COMPLETED"}}), encoding="utf-8")
    ledger.write_text("", encoding="utf-8")
    report = reconcile(queue, ledger)
    assert report["atomic"] is False
    assert report["gaps"][0]["missing_event"] == "TASK_COMPLETED"


def test_window_runs_three_activities_and_refuses_the_others():
    report = run_window(_workspace())
    assert len(report["base_oid"]) == 40
    assert report["manual_interventions"] == 0
    assert report["model_calls"] == 0
    assert report["premium_calls"] == 0
    assert report["duplicate_created"] is False
    assert report["standing_service"] is False
    assert report["next_started"] is False
    assert report["watcher_approved"] is False
    assert report["reconciliation"]["atomic"] is False
    assert report["reconciliation"]["gaps"] == []
    assert report["pending_before_projection"] > 0
    assert report["pending_after_projection"] == 0
    completed = [task for task, state in report["states"].items() if state == "COMPLETED"]
    assert len(completed) >= 3
    for task_id in AUTHORIZED:
        assert report["states"][task_id] == "COMPLETED"
    for task_id in REFUSED:
        assert report["states"][task_id] == "BLOCKED"
    assert report["refused_started"] == []
    assert set(AUTHORIZED).issubset(report["remaining_after_stop"])
    assert "TASK_BACKLOG_TRADING_LIVE" not in report["remaining_after_stop"]
    assert report["thread_started"] is True
    assert report["thread_stopped"] is True
    git_oid()
