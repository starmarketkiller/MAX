"""JV-27 fake desktop dispatch. The production dispatcher thread is not started."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_v1.dispatch.desktop_adapter import DesktopDispatchAdapter


def adapter(tmp_path):
    return DesktopDispatchAdapter(tmp_path)


def test_chat_cannot_grant_a_capability_or_skip_approval(tmp_path):
    desk = adapter(tmp_path)
    denied = desk.create_request("TASK_CAP", "prova", explicit=True,
                                 requested_capabilities=["synthetic_noop", "read_vault"])
    assert denied["error"] == "capability_change_denied"
    assert desk.queue.list_all() == []
    created = desk.create_request("TASK_OK", "prova", explicit=True,
                                  requested_capabilities=["synthetic_noop"])
    assert created["state"] == "WAITING_APPROVAL"
    assert desk.claim("worker-a") is None
    held = desk.approve("TASK_OK", explicit=False)
    assert held["ok"] is False
    assert desk.queue.get("TASK_OK")["state"] == "WAITING_APPROVAL"


def test_explicit_approval_claim_fake_run_and_second_worker_conflict(tmp_path):
    desk = adapter(tmp_path)
    desk.create_request("TASK_RUN", "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    assert desk.approve("TASK_RUN", explicit=True)["state"] == "QUEUED"
    first = desk.claim("worker-a")
    assert first["task_id"] == "TASK_RUN"
    assert desk.claim("worker-b") is None
    result = desk.run_fake(first, lambda _record: {"summary": "fatto"})
    assert result["state"] == "COMPLETED"
    assert desk.status("TASK_RUN")["report"]["summary"] == "fatto"
    types = [event["event_type"] for event in desk.ledger.read_for_task("TASK_RUN")]
    assert "TASK_COMPLETED" in types


def test_timeout_missing_report_cancel_and_emergency_stop(tmp_path):
    desk = adapter(tmp_path)
    desk.create_request("TASK_TIME", "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    desk.approve("TASK_TIME", explicit=True)
    claimed = desk.claim("worker-a")

    def explode(_record):
        raise TimeoutError("budget")

    assert desk.run_fake(claimed, explode)["error"] == "TIMEOUT"
    desk.create_request("TASK_MISS", "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    desk.approve("TASK_MISS", explicit=True)
    missing = desk.claim("worker-a")
    assert desk.run_fake(missing, lambda _record: {})["error"] == "MISSING_REPORT"
    desk.create_request("TASK_WAIT", "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    assert desk.cancel("TASK_WAIT")["state"] == "CANCELLED"
    desk.create_request("TASK_STOP", "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    stopped = desk.emergency_stop()
    assert "TASK_STOP" in stopped["changed"]
    blocked = desk.create_request("TASK_AFTER", "prova", explicit=True,
                                  requested_capabilities=["synthetic_noop"])
    assert blocked["error"] == "emergency_stop"


def test_uncertain_restart_blocks_instead_of_replaying(tmp_path):
    desk = adapter(tmp_path)
    desk.create_request("TASK_ORPHAN", "prova", explicit=True, requested_capabilities=["synthetic_noop"])
    desk.approve("TASK_ORPHAN", explicit=True)
    desk.claim("worker-a")
    desk.queue.transition("TASK_ORPHAN", "RUNNING")
    recovered = desk.recover_uncertain("restart")
    assert recovered == ["TASK_ORPHAN"]
    assert desk.status("TASK_ORPHAN")["state"] == "BLOCKED"
