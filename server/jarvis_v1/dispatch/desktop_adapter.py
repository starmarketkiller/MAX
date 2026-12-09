"""Jarvis Desktop requests enter the existing TaskQueue.

The production DurableQueueDispatcher is never started. A fake worker is a
function passed by the test. Chat text cannot add capabilities.
"""
from __future__ import annotations

from datetime import datetime, timezone

from jarvis_v1.desktop.permissions import decide
from orchestrator_v1.core.ledger import EventLedger
from orchestrator_v1.core.task_queue import TaskQueue

FIXED_CAPABILITY = "synthetic_noop"


def _manifest(task_id: str, objective: str) -> dict:
    return {
        "task_id": task_id, "title": "Richiesta desktop sintetica", "objective": objective,
        "task_type": "MAINTENANCE", "priority": "NORMAL", "risk_level": "A0",
        "scientific_risk": "NONE", "code_risk": "NONE", "financial_risk": "NONE",
        "required_capabilities": [FIXED_CAPABILITY], "deterministic_tools_available": True,
        "repo_scope": "synthetic", "files_allowed": ["synthetic/**"],
        "files_forbidden": ["vault/**", "MQL5/**"], "dependencies": [], "blockers": [],
        "expected_artifacts": ["synthetic-report"], "success_criteria": ["report presente"],
        "verifier": "desktop_adapter", "estimated_complexity": "TRIVIAL",
        "estimated_runtime": "1m", "premium_allowed": False,
        "preferred_executor": "TIER0_DETERMINISTIC", "fallback_executors": [],
        "approval_required": "EXPLICIT_USER_APPROVAL", "created_by": "jarvis-desktop",
        "created_at": datetime.now(timezone.utc).isoformat(), "tenant_id": "tenant-desktop",
        "account_scope_id": None,
    }


class DesktopDispatchAdapter:
    def __init__(self, root):
        self.queue = TaskQueue(path=str(root / "queue.json"))
        self.ledger = EventLedger(path=str(root / "ledger.jsonl"))
        self.emergency = False

    def create_request(self, task_id: str, objective: str, *, explicit: bool,
                       requested_capabilities: list[str]):
        decision = decide("prepare_synthetic_task", explicit=explicit, autonomy_level=2,
                          verification="CONFIRMED", emergency_stop=self.emergency)
        if not decision.allowed:
            return {"ok": False, "error": decision.reason, "task_id": None}
        if list(requested_capabilities) != [FIXED_CAPABILITY]:
            self.ledger.append("APPROVAL_DENIED", None, {
                "reason": "chat_cannot_grant_capabilities",
                "requested": list(requested_capabilities),
            }, actor="jarvis-desktop")
            return {"ok": False, "error": "capability_change_denied", "task_id": None}
        record = self.queue.submit(_manifest(task_id, objective), action="synthetic_noop")
        self.queue.transition(task_id, "QUEUED")
        self.queue.transition(task_id, "WAITING_APPROVAL")
        self.ledger.append("TASK_CREATED", task_id, {"objective": objective}, actor="jarvis-desktop")
        self.ledger.append("TASK_WAITING_APPROVAL", task_id, {"approval": "required"},
                           actor="jarvis-desktop")
        return {"ok": True, "error": None, "task_id": record["task_id"], "state": "WAITING_APPROVAL"}

    def approve(self, task_id: str, *, explicit: bool):
        if self.emergency or not explicit:
            self.ledger.append("APPROVAL_DENIED", task_id, {"explicit": explicit}, actor="owner")
            return {"ok": False, "error": "explicit_approval_required",
                    "state": self.queue.get(task_id)["state"]}
        record = self.queue.transition(task_id, "QUEUED")
        capabilities = record["manifest"]["required_capabilities"]
        if capabilities != [FIXED_CAPABILITY]:
            raise AssertionError("approval must not widen capabilities")
        self.ledger.append("APPROVAL_GRANTED", task_id, {"capabilities": capabilities}, actor="owner")
        return {"ok": True, "error": None, "state": record["state"]}

    def claim(self, owner_id: str):
        if self.emergency:
            return None
        record = self.queue.claim_next(owner_id, lease_seconds=30)
        if record:
            self.ledger.append("TASK_CLAIMED", record["task_id"], {"owner_id": owner_id},
                               actor=owner_id)
        return record

    def run_fake(self, record: dict, worker):
        task_id = record["task_id"]
        token = record["dispatch_claim"]["token"]
        self.queue.assert_claim(task_id, token)
        self.queue.transition(task_id, "RUNNING", executor="fake-worker")
        self.ledger.append("TASK_EXECUTION_STARTED", task_id, {"executor": "fake-worker"},
                           actor="fake-worker")
        try:
            report = worker(record)
        except TimeoutError:
            self.queue.transition(task_id, "FAILED", result_packet={"error": "TIMEOUT"})
            self.queue.release_claim(task_id, token, error="TIMEOUT")
            self.ledger.append("TASK_FAILED", task_id, {"error": "TIMEOUT"}, actor="fake-worker")
            return {"ok": False, "error": "TIMEOUT", "state": "FAILED"}
        if not isinstance(report, dict) or not report.get("summary"):
            self.queue.transition(task_id, "BLOCKED", result_packet={"error": "MISSING_REPORT"})
            self.queue.release_claim(task_id, token, error="MISSING_REPORT")
            self.ledger.append("TASK_BLOCKED", task_id, {"reason": "MISSING_REPORT"}, actor="fake-worker")
            return {"ok": False, "error": "MISSING_REPORT", "state": "BLOCKED"}
        self.queue.transition(task_id, "COMPLETED", result_packet=report)
        self.queue.release_claim(task_id, token)
        self.ledger.append("TASK_COMPLETED", task_id, {"summary": report["summary"]}, actor="fake-worker")
        return {"ok": True, "error": None, "state": "COMPLETED", "report": report}

    def status(self, task_id: str) -> dict:
        record = self.queue.get(task_id)
        return {"task_id": task_id, "state": record["state"],
                "report": record.get("result_packet")}

    def cancel(self, task_id: str):
        state = self.queue.get(task_id)["state"]
        if state in {"QUEUED", "WAITING_APPROVAL", "WAITING_DEPENDENCY", "CREATED"}:
            self.queue.transition(task_id, "CANCELLED")
            self.ledger.append("TASK_CANCELLED", task_id, {"from": state}, actor="owner")
            return {"ok": True, "state": "CANCELLED"}
        if state == "RUNNING":
            self.queue.transition(task_id, "BLOCKED", dispatch_last_error="CANCELLED_BY_OWNER")
            self.ledger.append("TASK_BLOCKED", task_id, {"reason": "CANCELLED_BY_OWNER"}, actor="owner")
            return {"ok": True, "state": "BLOCKED"}
        return {"ok": False, "error": "not_cancellable", "state": state}

    def emergency_stop(self):
        self.emergency = True
        changed = []
        for record in list(self.queue.list_all()):
            result = self.cancel(record["task_id"])
            if result.get("ok"):
                changed.append(record["task_id"])
        self.ledger.append("DISPATCHER_STOPPED", None, {"emergency": True, "changed": changed},
                           actor="owner")
        return {"stopped": True, "changed": changed}

    def recover_uncertain(self, owner_id: str):
        recovered = self.queue.recover_orphaned_running(owner_id)
        for task_id in recovered:
            self.ledger.append("TASK_ORPHANED", task_id, {
                "classification": "ORPHANED_RUNNING_AFTER_RESTART",
                "action": "BLOCKED_FAIL_CLOSED",
            }, actor=owner_id)
        return recovered
