"""Isolated read-only project awareness for local Jarvis.

This package does not register an HTTP route, does not write the task queue
or the ledger, and does not send orders. Callers must pass an explicit grant.
"""

from .grant import ReadGrant, SessionStore
from .grounding import answer
from .skills import get_mission_report, get_nexus_status, list_active_missions

__all__ = [
    "ReadGrant",
    "SessionStore",
    "answer",
    "get_mission_report",
    "get_nexus_status",
    "list_active_missions",
]
