"""Level-2 copilot gate. Decisions are code, not model instructions."""
from __future__ import annotations

from dataclasses import dataclass

MAX_AUTONOMY = 2

EXPLICIT_LOCAL = frozenset({
    "create_local_reminder",
    "edit_local_reminder",
    "organize_provided_notes",
    "update_confirmed_preference",
    "prepare_synthetic_task",
    "read_project_status",
    "open_panel",
    "process_user_supplied_document",
})

ALWAYS_DENIED = frozenset({
    "push",
    "merge",
    "deploy",
    "send_email",
    "send_message",
    "payment",
    "important_delete",
    "install",
    "windows_config",
    "credential_change",
    "read_unauthorized_personal_data",
    "cloud_provider",
    "start_real_agent",
    "trading",
    "mt5_operation",
    "start_dispatcher",
    "read_vault",
})


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


def effective_level(autonomy_level, verification: str) -> int:
    if verification != "CONFIRMED":
        return 1
    try:
        level = int(autonomy_level)
    except (TypeError, ValueError):
        return 1
    if level < 1:
        return 1
    return min(level, MAX_AUTONOMY)


def decide(action: str, *, explicit: bool, autonomy_level, verification: str,
           emergency_stop: bool) -> Decision:
    if action in ALWAYS_DENIED:
        return Decision(False, "always_denied")
    if emergency_stop and action != "read_project_status":
        return Decision(False, "emergency_stop")
    if action not in EXPLICIT_LOCAL:
        return Decision(False, "not_allow_listed")
    if effective_level(autonomy_level, verification) < 2 and action != "read_project_status":
        return Decision(False, "below_confirmed_level")
    if action != "read_project_status" and not explicit:
        return Decision(False, "explicit_authorization_required")
    return Decision(True, "explicit_local_grant")
