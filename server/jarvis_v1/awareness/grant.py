"""Explicit read grants and per-session result isolation."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

CALLER_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SKILLS = frozenset({"get_nexus_status", "list_active_missions", "get_mission_report"})
STATUS_SCOPE = frozenset({"get_nexus_status"})


@dataclass(frozen=True)
class ReadGrant:
    caller_id: str
    session_id: str
    skills: frozenset
    session_generation: int = 1
    revoked: bool = False
    expires_at: datetime | None = None

    def __post_init__(self):
        if not CALLER_ID.fullmatch(self.caller_id) or not CALLER_ID.fullmatch(self.session_id):
            raise PermissionError("CALLER_REJECTED")
        if not isinstance(self.session_generation, int) or self.session_generation < 0:
            raise PermissionError("CALLER_REJECTED")
        unknown = set(self.skills) - SKILLS
        if unknown or not self.skills:
            raise PermissionError("SKILL_REJECTED")
        object.__setattr__(self, "skills", frozenset(self.skills))
        if self.expires_at is not None:
            if not isinstance(self.expires_at, datetime) or self.expires_at.tzinfo is None:
                raise PermissionError("CALLER_REJECTED")
            object.__setattr__(self, "expires_at", self.expires_at.astimezone(timezone.utc))

    def require(self, skill: str, *, now=None) -> None:
        if self.revoked:
            raise PermissionError("GRANT_REVOKED")
        if self.expires_at is not None:
            current = now or datetime.now(timezone.utc)
            if not isinstance(current, datetime):
                raise PermissionError("CALLER_REJECTED")
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            if current.astimezone(timezone.utc) >= self.expires_at:
                raise PermissionError("GRANT_EXPIRED")
        if skill not in self.skills:
            raise PermissionError("SKILL_REJECTED")

    def require_status(self, *, now=None) -> None:
        """Status route boundary. Revocation wins, then scope, then expiry.

        A grant without its own expiry is refused here. Snapshot freshness is
        not decided by this method.
        """
        if self.revoked:
            raise PermissionError("GRANT_REVOKED")
        if set(self.skills) != STATUS_SCOPE:
            raise PermissionError("SCOPE_REJECTED")
        if self.expires_at is None:
            raise PermissionError("GRANT_EXPIRY_REQUIRED")
        self.require("get_nexus_status", now=now)


class SessionStore:
    """Packets are visible only to the same caller and session id."""

    def __init__(self):
        self._packets: dict[tuple[str, str, int], dict] = {}

    def put(self, grant: ReadGrant, packet: dict) -> None:
        self._packets[(grant.caller_id, grant.session_id, grant.session_generation)] = packet

    def get(self, grant: ReadGrant):
        return self._packets.get((grant.caller_id, grant.session_id, grant.session_generation))
