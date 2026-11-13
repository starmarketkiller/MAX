"""Structured worker messages over a DesktopDispatchAdapter task.

Two workers having touched a task is not an approval. Sender identity comes
from the verified registry passed by the caller, never from the message body.
"""
from __future__ import annotations

import hashlib
import json

PROTOCOL_VERSION = 1


def artifact_digest(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_message(*, task_id: str, execution_id: str, sender_id: str, recipient: str,
                  permissions: list[str], baseline: str, artifact: dict, state: str,
                  correlation_id: str) -> dict:
    body = {
        "version": PROTOCOL_VERSION,
        "task_id": task_id,
        "execution_id": execution_id,
        "sender_id": sender_id,
        "recipient": recipient,
        "permissions": list(permissions),
        "baseline": baseline,
        "state": state,
        "correlation_id": correlation_id,
    }
    body["artifact_digest"] = artifact_digest(artifact)
    return body


def workers_do_not_approve(worker_ids: list[str]) -> bool:
    """Distinct workers never create an approval by themselves."""
    del worker_ids
    return False


class AgentProtocol:
    def __init__(self, adapter, verified_senders: dict[str, str]):
        self.adapter = adapter
        self.verified_senders = dict(verified_senders)

    def deliver(self, message: dict, *, connected: bool, artifact: dict | None = None):
        if not connected:
            return {"applied": False, "reason": "connection_lost"}
        if message.get("version") != PROTOCOL_VERSION:
            return {"applied": False, "reason": "version_rejected"}
        sender = message.get("sender_id")
        if sender not in self.verified_senders or message.get("verified") is True:
            return {"applied": False, "reason": "sender_unverified"}
        task_id = message.get("task_id")
        try:
            record = self.adapter.queue.get(task_id)
        except KeyError:
            return {"applied": False, "reason": "unknown_task"}
        allowed = set(record["manifest"]["required_capabilities"])
        requested = set(message.get("permissions") or [])
        if not requested.issubset(allowed):
            self.adapter.ledger.append("APPROVAL_DENIED", task_id, {
                "reason": "privilege_escalation", "requested": sorted(requested),
            }, actor=self.verified_senders[sender])
            return {"applied": False, "reason": "privilege_escalation", "state": record["state"]}
        claim = record.get("dispatch_claim") or {}
        if message.get("execution_id") and claim and message["execution_id"] != claim.get("token"):
            return {"applied": False, "reason": "execution_conflict", "state": record["state"]}
        seen = dict(record.get("agent_messages") or {})
        key = message.get("correlation_id")
        if key in seen:
            return {"applied": False, "reason": "duplicate", "prior": seen[key], "state": record["state"]}
        if record["state"] in {"COMPLETED", "FAILED", "CANCELLED", "BLOCKED", "PROPOSAL_ACCEPTED",
                               "PROPOSAL_REJECTED"}:
            return {"applied": False, "reason": "late_message", "state": record["state"]}
        outcome = self._apply(record, message, artifact)
        seen[key] = outcome["reason"]
        self.adapter.queue.annotate(task_id, agent_messages=seen)
        return outcome

    def _apply(self, record, message, artifact):
        task_id = record["task_id"]
        state = message.get("state")
        actor = self.verified_senders[message["sender_id"]]
        if state == "report":
            if not artifact or artifact_digest(artifact) != message.get("artifact_digest"):
                self.adapter.queue.transition(task_id, "BLOCKED", result_packet={"error": "MISSING_REPORT"})
                self.adapter.ledger.append("TASK_BLOCKED", task_id, {"reason": "MISSING_REPORT"}, actor=actor)
                return {"applied": True, "reason": "missing_report", "state": "BLOCKED"}
            if record["state"] != "RUNNING":
                return {"applied": False, "reason": "report_without_running", "state": record["state"]}
            self.adapter.queue.transition(task_id, "COMPLETED", result_packet=artifact)
            self.adapter.ledger.append("TASK_COMPLETED", task_id, {"digest": message["artifact_digest"]},
                                       actor=actor)
            return {"applied": True, "reason": "report_recorded", "state": "COMPLETED"}
        if state == "review_rejected":
            if record["state"] == "RUNNING":
                self.adapter.queue.transition(task_id, "ESCALATION_REQUIRED")
            self.adapter.ledger.append("HUMAN_REJECTED", task_id, {"correlation_id": message["correlation_id"]},
                                       actor=actor)
            current = self.adapter.queue.get(task_id)["state"]
            return {"applied": True, "reason": "review_rejected", "state": current,
                    "approved": workers_do_not_approve([actor, "other-worker"])}
        return {"applied": False, "reason": "unsupported_state", "state": record["state"]}
