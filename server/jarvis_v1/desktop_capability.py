"""Allowlist for the candidate desktop. The graph does not add entries.

Only a row with exposed true can be executed. This module is data: it does
not import the service and it does not open a socket.
"""
from __future__ import annotations

PLAN_BODY = b'{"command":"/mission run plan"}'

EXPOSED = (
    {
        "version": "jv-orch-11",
        "capability_id": "mission_plan_consult",
        "operation": "/mission run plan",
        "body": PLAN_BODY.decode("ascii"),
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["command"],
            "properties": {"command": {"const": "/mission run plan"}},
        },
        "output_schema": {
            "type": "object",
            "additionalProperties": True,
            "required": ["ok", "task_id", "status", "capability_id", "provenance"],
        },
        "provider_id": "workflow:plan_consult",
        "permissions": [],
        "budget": {"premium": 0, "numeric": "UNKNOWN"},
        "timeout_seconds": 30,
        "idempotency": "scope plan-consult:{operator}; key ALL",
        "provenance": "local_deterministic",
        "executor_state": "existing_service",
        "exposed": True,
    },
)


def exposed_bodies() -> set[bytes]:
    return {row["body"].encode("ascii") for row in EXPOSED if row.get("exposed") is True}
