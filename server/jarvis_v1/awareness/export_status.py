"""Build a JARVIS_STATUS_EXPORT_V1 revision 2 record from an awareness packet.

Mission payloads stay out of this document: revision 2 requires an empty
authorized list and empty capabilities.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .grant import ReadGrant


def _observed_bool(fact: dict, key: str) -> bool:
    value = fact.get(key)
    if not isinstance(value, bool):
        raise ValueError("OBSERVATION_UNKNOWN")
    return value


def status_export(packet: dict, grant: ReadGrant, *, generated_at: datetime, ttl_seconds: int = 60) -> dict:
    if not 1 <= ttl_seconds <= 300:
        raise ValueError("TTL_REJECTED")
    moment = generated_at.astimezone(timezone.utc)
    reachable = None
    ollama = None
    for fact in packet.get("facts") or []:
        if fact.get("subject") == "local_gateway":
            reachable = _observed_bool(fact, "reachable")
            ollama = _observed_bool(fact, "ollama_reachable")
    if not isinstance(reachable, bool) or not isinstance(ollama, bool):
        raise ValueError("OBSERVATION_UNKNOWN")
    gateway = {"reachable": reachable, "bind": "127.0.0.1:8765",
               "chat_auth_required": True, "ollama_reachable": ollama}
    return {
        "schema": "JARVIS_STATUS_EXPORT_V1",
        "revision": 2,
        "generated_at": moment.isoformat(timespec="seconds"),
        "expires_at": (moment + timedelta(seconds=ttl_seconds)).isoformat(timespec="seconds"),
        "ttl_seconds": ttl_seconds,
        "owner": "jarvis-local-awareness",
        "scope": "status-readonly",
        "session_generation": grant.session_generation,
        "revoked": bool(grant.revoked),
        "revoked_at": moment.isoformat(timespec="seconds") if grant.revoked else None,
        "source": "jv08-awareness",
        "gateway": gateway,
        "model": {"name": "ministral-3:3b", "available": ollama, "resident": False},
        "requests": {"last_ok": None, "last_error": None, "last_latency_ms": None,
                     "timeout_seconds": 90},
        "missions": {"read": False, "authorized": []},
        "capabilities": [],
    }
