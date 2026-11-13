"""Versioned feed events. They reuse existing task states and add no second ledger."""
from __future__ import annotations

from orchestrator_v1.core.task_queue import STATES

SCHEMA_VERSION = 1
EVENT_TYPES = frozenset({
    "project_status", "agent", "task", "decision", "notification", "report", "opportunity",
})
EVIDENCE_LEVELS = frozenset({"real", "synthetic", "partial", "unverified"})
SEVERITIES = frozenset({"critical", "high", "normal", "info"})
FEED_STATUS = frozenset(STATES) | {"UNKNOWN", "OFFLINE", "STALE", "PROPOSED"}
REQUIRED = (
    "event_id", "schema_version", "event_type", "project_id", "source_id",
    "source_version", "occurred_at", "observed_at", "title", "summary", "status",
    "severity", "evidence_level", "evidence_ref", "requires_user_action",
    "action_type", "permissions_scope", "is_stale",
)


_FORBIDDEN = ("8765", "vault")
_CLOSED_ACTIONS = {"approve", "execute", "write"}


def _public_text(value, code: str) -> str:
    text = str(value)
    folded = text.casefold()
    if any(token in folded for token in _FORBIDDEN):
        raise ValueError(code)
    return text


def parse_event(raw: dict) -> dict:
    """Normalize one event. Arrival time is never accepted as the event time."""
    if not isinstance(raw, dict):
        raise ValueError("EVENT_INVALID")
    if "received_at" in raw and "occurred_at" not in raw:
        raise ValueError("OCCURRED_AT_REQUIRED")
    missing = [key for key in REQUIRED if key not in raw]
    if missing:
        raise ValueError("EVENT_INVALID")
    if raw["schema_version"] != SCHEMA_VERSION:
        raise ValueError("SCHEMA_VERSION")
    if raw["event_type"] not in EVENT_TYPES:
        raise ValueError("EVENT_TYPE")
    if raw["evidence_level"] not in EVIDENCE_LEVELS:
        raise ValueError("EVIDENCE_LEVEL")
    if raw["severity"] not in SEVERITIES:
        raise ValueError("SEVERITY")
    if raw["status"] not in FEED_STATUS:
        raise ValueError("STATUS")
    if not str(raw["occurred_at"]).strip():
        raise ValueError("OCCURRED_AT_REQUIRED")
    scope = raw["permissions_scope"]
    if not isinstance(scope, list) or any(str(item).casefold() in _CLOSED_ACTIONS for item in scope):
        raise ValueError("SCOPE")
    action = str(raw.get("action_type") or "none")
    if action.casefold() in _CLOSED_ACTIONS:
        raise ValueError("ACTION")
    agent_claim = (raw["event_type"] == "agent" and raw["status"] == "COMPLETED"
                   and raw["evidence_level"] != "real")
    verified_completion = raw["status"] == "COMPLETED" and raw["evidence_level"] == "real" and not agent_claim
    return {
        "event_id": _public_text(raw["event_id"], "EVENT_ID"),
        "schema_version": SCHEMA_VERSION,
        "event_type": raw["event_type"],
        "project_id": _public_text(raw["project_id"], "PROJECT_ID"),
        "task_id": raw.get("task_id"),
        "run_id": raw.get("run_id"),
        "source_id": _public_text(raw["source_id"], "SOURCE_ID"),
        "source_version": str(raw["source_version"]),
        "occurred_at": str(raw["occurred_at"]),
        "observed_at": str(raw["observed_at"]),
        "title": _public_text(raw["title"], "TITLE"),
        "summary": _public_text(raw["summary"], "SUMMARY"),
        "status": raw["status"],
        "severity": raw["severity"],
        "evidence_level": raw["evidence_level"],
        "evidence_ref": _public_text(raw["evidence_ref"], "EVIDENCE_REF"),
        "requires_user_action": bool(raw["requires_user_action"]),
        "action_type": action,
        "permissions_scope": list(scope),
        "is_stale": bool(raw["is_stale"]),
        "agent_claim_only": agent_claim,
        "verified_completion": verified_completion,
        "limitations": [_public_text(item, "LIMITATION") for item in (raw.get("limitations") or [])],
        "next_action": _public_text(raw.get("next_action") or "Nessuna azione automatica.", "NEXT_ACTION"),
    }
