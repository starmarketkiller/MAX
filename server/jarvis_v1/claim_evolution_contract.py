"""Claim and Evolution convergence. Decision only.

Two claims stay distinct. This module does not claim, enqueue, approve, or call a model.
It does not modify the dispatcher, the bridge, the queue, identity, or evolution intake.
"""
from __future__ import annotations

DECISION = "DISTINCT_UNDER_ONE_CONTRACT"
UNIFY_STORES = False
UNIFY_TOKENS = False

COMMON_FIELDS = (
    "holder",
    "secret_not_in_events",
    "expires_at",
    "attempt",
    "task_binding",
    "revocable",
    "admit_again_before_effect",
)

DURABLE_DISPATCH = {
    "kind": "DURABLE_DISPATCH",
    "store": "task_record.dispatch_claim",
    "holder": "dispatcher.owner_id",
    "secret": "dispatch_claim.token",
    "public_event": "TASK_CLAIMED by durable_queue_dispatcher_v1",
    "admit": "jarvis_v1.dispatch_admission.claim_admit",
    "identity": "jarvis_v1.principal_admission.admit_from_claim",
    "active_states": ("QUEUED", "RUNNING"),
    "service_delegation": True,
    "mission_team": True,
    "recovery": "recover_orphaned_running -> BLOCKED, claim cleared, no replay",
    "stop": "ProtectiveState composed by build_dispatch_admit after the claim",
    "revocation": "release_claim or a newer claim token fails assert_claim and admit_from_claim",
    "resource_governor": "not consulted; model_admission stays inside call_local_model",
    "ace": "knowledge-reuse ACE gates are advisory and are not authority for this claim",
}

BRIDGE_PICKUP = {
    "kind": "BRIDGE_PICKUP",
    "store": "local_agent_bridge job.lease",
    "holder": "bridge_id",
    "secret": "lease.token",
    "public_id": "lease.claim_id",
    "admit": "jarvis_v1.dispatch_admission.owner_admit",
    "required_task_state": "WAITING_PROVIDER",
    "identity_v2": False,
    "proof_task_claim": False,
    "bridge_scheme": "NEXUS-BRIDGE-2",
    "service_delegation": False,
    "mission_team": False,
    "recovery": "An expired LEASED pickup returns to QUEUED. A FINALIZING pickup is not returned to QUEUED; reconcile_finalizing closes it. That fence is TC05 and is not reimplemented here.",
    "stop": "claim, renew and result all re-check admit",
    "revocation": "revoke_pickup sets REVOKED and drops the token, and returns False while the job is FINALIZING",
    "resource_governor": "not consulted; a model wait returns the bridge attempt",
    "ace": "knowledge-reuse ACE gates are advisory and are not authority for this claim",
}

RECOVERED = {
    "mission_planner": "jarvis_v1.mission_planner.consult_plan",
    "mission_team": "jarvis_v1.team_collaboration.MissionTeam",
    "team_exchange": "jarvis_v1.team_collaboration.TeamExchange",
    "evolution_intake": "evolution_intake.project_gaps",
    "evolution_08": "evolution_intake.project_mission_drafts",
}

# What still needs the owner. Nothing here performs the step.
OWNER_STEPS = (
    "APPROVE_DRAFT",
    "CONSULT_EXISTING_PLAN",
    "ENQUEUE_TASK",
    "START_DISPATCHER",
)

MISSING_LINKS = (
    "An evolution draft is not a mission and is not queued.",
    "MissionTeam binds only a live durable dispatch claim. WAITING_PROVIDER is not an active identity state.",
    "A bridge pickup token is not a dispatch claim token.",
    "Dispatcher TASK_CLAIMED is append_once on task id and attempt. A crash between a queue transition and the ledger event is still not one transaction, and observe() does not repair it.",
    "Neither claim asks the Resource Governor. A busy model stays a wait inside the call, not a failed claim.",
)


def contract():
    return {
        "decision": DECISION,
        "unify_stores": UNIFY_STORES,
        "unify_tokens": UNIFY_TOKENS,
        "common_fields": list(COMMON_FIELDS),
        "claims": [DURABLE_DISPATCH, BRIDGE_PICKUP],
        "recovered": dict(RECOVERED),
        "owner_steps_remaining": list(OWNER_STEPS),
        "missing_links": list(MISSING_LINKS),
        "automatic_execution": False,
    }


def tokens_interchangeable():
    return False


def factory_handoff(draft):
    """Say what an owner may do next with one evolution draft. Never enqueue it."""
    if not isinstance(draft, dict):
        raise ValueError("draft required")
    body = draft.get("body") if isinstance(draft.get("body"), dict) else {}
    if draft.get("state") != "DRAFT_ONLY" or draft.get("executable") is not False:
        return {"accepted": False, "reason": "NOT_A_DRAFT", "enqueued": False}
    if draft.get("verification") == "VERIFIED":
        return {"accepted": False, "reason": "INTAKE_CANNOT_SELF_VERIFY", "enqueued": False}
    requires = body.get("requires") if isinstance(body.get("requires"), list) else []
    if "HUMAN_APPROVAL" not in requires:
        return {"accepted": False, "reason": "APPROVAL_REQUIRED", "enqueued": False}
    return {
        "accepted": True,
        "enqueued": False,
        "executable": False,
        "team_on_bridge_token": False,
        "planner": RECOVERED["mission_planner"],
        "team": RECOVERED["mission_team"],
        "exchange": RECOVERED["team_exchange"],
        "next_owner_action": "APPROVE_DRAFT",
        "later_owner_actions": list(OWNER_STEPS[1:]),
        "while_dispatch_claim_held": ["MissionTeam", "TeamExchange"],
        "after_waiting_provider": "BRIDGE_PICKUP",
    }
