"""Receipt around JARVIS_STATUS_EXPORT_V1 revision 2.

Revision 2 stays a boolean document. A value that was not observed is not
written into that document as false. The receipt keeps the observation and
its source beside the export, and leaves the export empty when revision 2
would have to invent a boolean.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .export_status import status_export
from .grant import ReadGrant

RECEIPT_SCHEMA = "JARVIS_STATUS_READ_RECEIPT_V1"
OBSERVATION_STATES = (
    "OBSERVED_POSITIVE",
    "OBSERVED_NEGATIVE",
    "UNKNOWN",
    "SOURCE_ABSENT",
    "SOURCE_STALE",
    "AUTHORIZATION_DENIED",
    "TRANSPORT_ERROR",
)
_DEGRADED = {"UNKNOWN", "SOURCE_ABSENT", "SOURCE_STALE", "TRANSPORT_ERROR"}
_REQUIRED_SUBJECTS = {"repository.head", "gateway.reachable", "gateway.ollama_reachable"}
_OBSERVED = {"OBSERVED_POSITIVE", "OBSERVED_NEGATIVE"}
_LIMIT = __import__("re").compile(r"^[A-Z][A-Z0-9_]{0,63}$")
CONTRACT_CONSTANTS = (
    {"field": "model.resident", "value": False, "state": "UNKNOWN", "note": "REV2_CONSTANT"},
    {"field": "missions.read", "value": False, "state": "UNKNOWN", "note": "REV2_CONSTANT"},
    {"field": "capabilities", "value": [], "state": "UNKNOWN", "note": "REV2_CONSTANT"},
)


def classify_bool(value, *, present, stale=False, denied=False, transport=False) -> str:
    if denied:
        return "AUTHORIZATION_DENIED"
    if transport:
        return "TRANSPORT_ERROR"
    if not present:
        return "SOURCE_ABSENT"
    if stale:
        return "SOURCE_STALE"
    if value is True:
        return "OBSERVED_POSITIVE"
    if value is False:
        return "OBSERVED_NEGATIVE"
    return "UNKNOWN"


def _observation(subject: str, state: str, value, source: str, verification: str) -> dict:
    if state not in OBSERVATION_STATES:
        raise ValueError("OBSERVATION_STATE")
    if value is not None and not isinstance(value, (bool, str)):
        value = None
    if isinstance(value, str):
        value = value[:64]
    return {
        "subject": subject,
        "state": state,
        "value": value,
        "source": source[:64],
        "verification": verification,
    }


def observations_from_packet(packet: dict | None) -> list[dict]:
    packet = packet or {}
    facts = [item for item in (packet.get("facts") or []) if isinstance(item, dict)]
    limits = set(packet.get("limits") or [])
    found = []
    head = next((item for item in facts if item.get("subject") == "repository"), None)
    if head is None or "HEAD_ABSENT" in limits and head is None:
        found.append(_observation("repository.head", "SOURCE_ABSENT", None, ".git/HEAD", "absent"))
    elif head.get("commit"):
        found.append(_observation(
            "repository.head", "OBSERVED_POSITIVE", str(head.get("commit")), ".git/HEAD", "verified"))
    else:
        found.append(_observation("repository.head", "UNKNOWN", None, ".git/HEAD", "verified"))
    gateway = next((item for item in facts if item.get("subject") == "local_gateway"), None)
    timed_out = "SOURCE_TIMEOUT" in limits or (gateway or {}).get("error") == "SOURCE_TIMEOUT"
    if gateway is None:
        found.append(_observation(
            "gateway.reachable", "SOURCE_ABSENT", None, "local-gateway", "absent"))
        found.append(_observation(
            "gateway.ollama_reachable", "SOURCE_ABSENT", None, "local-gateway", "absent"))
    else:
        source = str(gateway.get("source") or "local-gateway")
        found.append(_observation(
            "gateway.reachable",
            classify_bool(gateway.get("reachable"), present=True, transport=timed_out),
            gateway.get("reachable") if isinstance(gateway.get("reachable"), bool) and not timed_out else None,
            source,
            "verified",
        ))
        found.append(_observation(
            "gateway.ollama_reachable",
            classify_bool(gateway.get("ollama_reachable"), present=True, transport=timed_out),
            gateway.get("ollama_reachable") if isinstance(gateway.get("ollama_reachable"), bool) and not timed_out else None,
            source,
            "verified",
        ))
    missions = next((item for item in facts if item.get("subject") == "missions"), None)
    if missions and missions.get("reason") == "QUEUE_ABSENT":
        found.append(_observation("missions.queue", "SOURCE_ABSENT", None, "task_queue", "verified"))
    return found


def _limits(packet: dict | None) -> list[str]:
    raw = (packet or {}).get("limits") or []
    return [item for item in raw if isinstance(item, str) and _LIMIT.fullmatch(item)][:16]


def _moment(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def build_receipt(packet: dict, grant: ReadGrant, *, request_id: str, generated_at: datetime,
                  now: datetime | None = None, ttl_seconds: int = 60, schema=None,
                  export_fn=status_export) -> dict:
    current = _moment(now or generated_at)
    observed = observations_from_packet(packet)
    export = None
    incompatible = False
    try:
        candidate = export_fn(packet, grant, generated_at=_moment(generated_at), ttl_seconds=ttl_seconds)
    except ValueError as exc:
        candidate = None
        incompatible = str(exc) == "TTL_REJECTED"
    if candidate is not None and schema is not None:
        try:
            import jsonschema
            jsonschema.validate(candidate, schema)
            export = candidate
        except Exception:
            export = None
            incompatible = True
    elif candidate is not None:
        export = candidate
    snapshot = {"state": "SOURCE_ABSENT", "generated_at": None, "expires_at": None}
    if export is not None:
        snapshot["generated_at"] = export["generated_at"]
        snapshot["expires_at"] = export["expires_at"]
        expires = datetime.fromisoformat(export["expires_at"])
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        snapshot["state"] = "SOURCE_STALE" if current >= expires.astimezone(timezone.utc) else "FRESH"
        if snapshot["state"] == "SOURCE_STALE":
            for item in observed:
                if item["state"] in {"OBSERVED_POSITIVE", "OBSERVED_NEGATIVE"}:
                    item["state"] = "SOURCE_STALE"
    required = [item for item in observed if item["subject"] in _REQUIRED_SUBJECTS]
    incomplete = any(item["state"] not in _OBSERVED for item in required) or snapshot["state"] != "FRESH"
    if incompatible:
        outcome = "INCOMPATIBLE"
        export = None
    elif incomplete:
        outcome = "DEGRADED"
    else:
        outcome = "OK"
    return {
        "schema": RECEIPT_SCHEMA,
        "revision": 1,
        "request_id": request_id,
        "outcome": outcome,
        "scope": "status-readonly",
        "identity": grant.caller_id,
        "grant": {
            "state": "VALID",
            "expires_at": grant.expires_at.astimezone(timezone.utc).isoformat(timespec="seconds") if grant.expires_at else None,
            "revoked": False,
        },
        "snapshot": snapshot,
        "export": export,
        "observations": observed,
        "limits": _limits(packet),
        "retries": 0,
        "contract_constants": [dict(item) for item in CONTRACT_CONSTANTS],
    }


def denied_receipt(*, request_id: str, outcome: str, identity: str, grant_state: str,
                   expires_at: str | None = None, revoked: bool = False) -> dict:
    return {
        "schema": RECEIPT_SCHEMA,
        "revision": 1,
        "request_id": request_id,
        "outcome": outcome,
        "scope": "status-readonly",
        "identity": identity,
        "grant": {"state": grant_state, "expires_at": expires_at, "revoked": revoked},
        "snapshot": {"state": "SOURCE_ABSENT", "generated_at": None, "expires_at": None},
        "export": None,
        "observations": [_observation("authorization", "AUTHORIZATION_DENIED", None, "read-grant", "verified")],
        "limits": [outcome] if _LIMIT.fullmatch(outcome) else [],
        "retries": 0,
        "contract_constants": [dict(item) for item in CONTRACT_CONSTANTS],
    }
