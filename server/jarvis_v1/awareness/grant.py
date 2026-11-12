"""Explicit read grants and per-session result isolation."""
from __future__ import annotations

import re
from dataclasses import dataclass

CALLER_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SKILLS = frozenset({"get_nexus_status", "list_active_missions", "get_mission_report"})


@dataclass(frozen=True)
class ReadGrant:
    caller_id: str
    session_id: str
    skills: frozenset
    session_generation: int = 1
    revoked: bool = False

    def __post_init__(self):
        if not CALLER_ID.fullmatch(self.caller_id) or not CALLER_ID.fullmatch(self.session_id):
            raise PermissionError("CALLER_REJECTED")
        if not isinstance(self.session_generation, int) or self.session_generation < 0:
            raise PermissionError("CALLER_REJECTED")
        unknown = set(self.skills) - SKILLS
        if unknown or not self.skills:
            raise PermissionError("SKILL_REJECTED")
        object.__setattr__(self, "skills", frozenset(self.skills))

    def require(self, skill: str) -> None:
        if self.revoked:
            raise PermissionError("GRANT_REVOKED")
        if skill not in self.skills:
            raise PermissionError("SKILL_REJECTED")


class SessionStore:
    """Packets are visible only to the same caller and session id."""

    def __init__(self):
        self._packets: dict[tuple[str, str, int], dict] = {}

    def put(self, grant: ReadGrant, packet: dict) -> None:
        self._packets[(grant.caller_id, grant.session_id, grant.session_generation)] = packet

    def get(self, grant: ReadGrant):
        return self._packets.get((grant.caller_id, grant.session_id, grant.session_generation))
