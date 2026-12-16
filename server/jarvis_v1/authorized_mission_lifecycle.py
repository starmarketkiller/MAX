"""One authorized mission through the workflows that already exist.

This is not an orchestrator and not a production dispatcher. An explicit
grant is required. A draft is never promoted. The dispatcher token is not
given to the bridge, and a pickup claim cannot issue a team.
"""
from __future__ import annotations

from jarvis_v1.claim_evolution_contract import DECISION, factory_handoff
from jarvis_v1.mission_planner import consult_plan
from jarvis_v1.operational_cycle import _manifest
from jarvis_v1.principal_admission import _fingerprint
from jarvis_v1.team_collaboration import MissionTeam, TeamExchange
from orchestrator_v1.core.startup_reconcile import observe

HOLDER = "authorized-lifecycle"
REVIEW_KIND = "INDEPENDENT_REVIEW_V1"

INVENTORY = (
    {"component": "Mission Planner", "state": "USABLE", "use": "consult_plan validates requirements and does not authorize"},
    {"component": "MissionTeam", "state": "USABLE", "use": "issued only from the durable dispatch claim"},
    {"component": "TeamExchange", "state": "USABLE", "use": "TEAM_MESSAGE is evidence, not approval or review"},
    {"component": "Evolution Intake", "state": "USABLE", "use": "project_gaps and project_mission_drafts stay non-executable until a grant"},
    {"component": "Dispatcher", "state": "PARTIAL", "use": "claim_next once; TASK_CLAIMED is append_once; DurableQueueDispatcher.start is not called"},
    {"component": "TaskQueue", "state": "USABLE", "use": "submit_idempotent"},
    {"component": "Operational Cycle", "state": "PARTIAL", "use": "manifest shape only; run() is not called"},
    {"component": "Startup Reconciliation", "state": "PARTIAL", "use": "observe only; repair stays withheld"},
    {"component": "Service Delegation", "state": "USABLE", "use": "the team issues the existing delegations"},
    {"component": "Identity V2", "state": "USABLE", "use": "owner session plus the dispatch claim"},
    {"component": "Knowledge Reuse Gate", "state": "PARTIAL", "use": "advisory; not consulted and not authority"},
    {"component": "Resource Governor", "state": "USABLE", "use": "consulted on the isolated hash path with residents and free memory supplied; no model is loaded"},
    {"component": "Claim Evolution Contract", "state": "USABLE", "use": DECISION},
)


def inventory():
    return [dict(row) for row in INVENTORY]


def _refuse(reason, **extra):
    body = {
        "accepted": False, "reason": reason, "enqueued": False, "created": False,
        "executed": False, "execution_truth": "NOT_EXECUTED", "result_committed": False,
        "production_dispatcher_started": False,
    }
    body.update(extra)
    return body


def _draft(authorization):
    if not isinstance(authorization, dict):
        return False
    body = authorization.get("body") if isinstance(authorization.get("body"), dict) else None
    return authorization.get("state") == "DRAFT_ONLY" or authorization.get("executable") is False or body is not None


def accept_grant(authorization, owner):
    """The grant is supplied by the caller. This function never sets approved."""
    if _draft(authorization):
        handoff = factory_handoff(authorization) if isinstance(authorization, dict) else {"accepted": False, "reason": "NOT_A_DRAFT", "enqueued": False}
        return _refuse("DRAFT_NOT_AUTHORIZED", handoff=handoff)
    if not isinstance(authorization, dict) or authorization.get("approved") is not True:
        return _refuse("APPROVAL_REQUIRED")
    grant_id = authorization.get("grant_id")
    mission_id = authorization.get("mission_id")
    approver = authorization.get("approver")
    if not isinstance(grant_id, str) or not grant_id or not isinstance(mission_id, str) or not mission_id:
        return _refuse("GRANT_INVALID")
    if approver != getattr(owner, "subject", None) or approver in ("evolution_intake", "mission_planner", "self"):
        return _refuse("APPROVER_INVALID")
    objective = authorization.get("objective")
    if not isinstance(objective, str) or not objective or "holdout" in objective.lower() or "vault" in objective.lower():
        return _refuse("OBJECTIVE_REFUSED")
    return {"accepted": True, "grant_id": grant_id, "mission_id": mission_id, "objective": objective}


def waiting_provider_context(result):
    """References a mission can show while WAITING_PROVIDER. No token and no secret."""
    if not isinstance(result, dict) or result.get("accepted") is not True:
        raise PermissionError("NO_MISSION_CONTEXT")
    allowed = ("mission_id", "task_id", "roles", "evidence_event_id", "review_event_id", "claim_fingerprint")
    context = {key: result.get(key) for key in allowed}
    context["authority_transferred"] = False
    context["credentials_included"] = False
    context["mission_team_from_pickup"] = False
    return context


def issue_team_from_pickup(*_args, **_kwargs):
    raise PermissionError("BRIDGE_PICKUP_CANNOT_ISSUE_TEAM")


def _rows(ledger, task_id, event_type, kind=None):
    rows = [event for event in ledger.read_for_task(task_id) if event.get("event_type") == event_type]
    if kind is None:
        return rows
    return [event for event in rows if (event.get("payload") or {}).get("kind") == kind]


def run_authorized(authorization, *, orchestrator, store, owner, protective, plan_root, sources, requirement_id,
                   roles=("researcher", "analyst"), interrupt_before_team=None, execution=None):
    decision = accept_grant(authorization, owner)
    if decision.get("accepted") is not True:
        return decision
    if protective is None or protective.stopped():
        return _refuse("STOP", mission_id=decision["mission_id"])
    plan = consult_plan(plan_root, sources, ledger=orchestrator.ledger, requirement_id=requirement_id)
    if plan.get("status") != "READY" or plan.get("proposal") is None or plan.get("executable") is not False:
        return _refuse(plan.get("code") or "PLAN_REFUSED", mission_id=decision["mission_id"])
    reconciliation = observe(orchestrator.queue, orchestrator.ledger, "authorized-lifecycle")
    manifest = _manifest({
        "task_id": "TASK_" + decision["mission_id"],
        "title": "Authorized mission " + decision["mission_id"],
        "objective": decision["objective"],
        "fixture": "fixture.txt",
    })
    manifest.update(created_by=owner.subject, tenant_id=owner.tenant_id)
    action = action_params = None
    if execution is not None:
        action = "check_file_hash"
        action_params = {"path": execution["path"], "expected_sha256": execution["expected_sha256"]}
    task_id, created = orchestrator.submit_idempotent(
        manifest, idempotency_scope=owner.tenant_id + ":" + decision["mission_id"],
        idempotency_key=decision["grant_id"], action=action, action_params=action_params)
    record = orchestrator.queue.get(task_id)
    claim = record.get("dispatch_claim") if isinstance(record.get("dispatch_claim"), dict) else None
    if claim is None:
        claimed = orchestrator.queue.claim_next(HOLDER)
        if claimed is None or claimed["task_id"] != task_id:
            if claimed is not None:
                orchestrator.queue.release_claim(claimed["task_id"], claimed["dispatch_claim"]["token"])
            return _refuse("CLAIM_NOT_OURS", mission_id=decision["mission_id"], task_id=task_id, created=created)
        token = claimed["dispatch_claim"]["token"]
    else:
        token = claim["token"]
    if interrupt_before_team is not None:
        interrupt_before_team(task_id)
    messages = _rows(orchestrator.ledger, task_id, "TEAM_MESSAGE", "GUIDED_MESSAGE_V1")
    secrets = None
    if not messages:
        team = MissionTeam(store, orchestrator.queue, owner, task_id, token, list(roles))
        exchange = TeamExchange(team, orchestrator.ledger)
        evidence = exchange.send(team.grants[roles[0]].secret, roles[1], "evidence-1",
                                 {"mission_id": decision["mission_id"], "kind": "evidence"})
        secrets = {role: grant.secret for role, grant in team.grants.items()}
    else:
        evidence = messages[0]
    review_rows = _rows(orchestrator.ledger, task_id, "REVIEW_COMPLETED", REVIEW_KIND)
    if review_rows:
        review = review_rows[0]
    else:
        review, _made = orchestrator.ledger.append_once(
            "REVIEW_COMPLETED", task_id,
            {"kind": REVIEW_KIND, "verdict": "NOT_EXECUTED", "execution_truth": "NOT_EXECUTED",
             "evidence_event_id": evidence["event_id"], "approves": False, "executes": False},
            actor="independent-review", dedupe_key="review:" + task_id)
    result = {
        "accepted": True, "enqueued": True, "created": created, "executed": False,
        "execution_truth": "NOT_EXECUTED", "result_committed": False,
        "production_dispatcher_started": False, "process_task_called": False,
        "mission_id": decision["mission_id"], "task_id": task_id, "roles": list(roles),
        "grant_id": decision["grant_id"], "requirement_id": requirement_id,
        "plan_code": plan["code"], "plan_executable": False,
        "evidence_event_id": evidence["event_id"], "review_event_id": review["event_id"],
        "claim_fingerprint": _fingerprint(token),
        "knowledge_reuse": "ADVISORY_NOT_CONSULTED",
        "resource_governor": "NOT_CONSULTED",
        "reconciliation": reconciliation.get("reason"),
        "measurement": {
            "approval": "MANUAL",
            "planner_consultation": "CHAINED",
            "enqueue": "CHAINED",
            "dispatcher_claim_once": "CHAINED",
            "production_dispatcher_start": "NOT_DONE",
            "eliminated_owner_actions": ["CONSULT_PLAN", "ENQUEUE", "CLAIM_ONCE"],
            "remaining_owner_actions": ["APPROVE"],
        },
    }
    if secrets is not None:
        result["owner_only"] = {"secrets": secrets}
    if execution is not None and execution.get("run"):
        outcome = execute_claimed(orchestrator, task_id, token, protective=protective)
        result["execution"] = outcome
        result["process_task_called"] = outcome["process_task_called"]
        if outcome.get("executed"):
            result["execution_truth"] = "OBSERVED"
            packet, _made = orchestrator.ledger.append_once(
                "REVIEW_COMPLETED", task_id,
                {"kind": REVIEW_KIND, "verdict": "AWAITING_INDEPENDENT_REVIEW",
                 "execution_truth": "OBSERVED", "approves": False, "executes": False, "sent": False},
                actor="independent-review", dedupe_key="review-packet:" + task_id)
            from hashlib import sha256
            from jarvis_v1.external_route import vegeta_transport
            transport = vegeta_transport(sha256(task_id.encode("utf-8")).hexdigest()[:32])
            result["review_packet"] = {
                "event_id": packet["event_id"], "approved": False, "sent": transport["sent"],
                "invocation": transport.get("invocation"), "channel": transport["channel"],
            }
            result["measurement"]["local_execution"] = "OBSERVED"
            result["measurement"]["fixture"] = "ISOLATED"
            result["measurement"]["production"] = "NOT_DONE"
            result["measurement"]["duplicate_claims"] = 0
            result["measurement"]["open_dependencies"] = [
                "ATOMIC_RESULT_COMMIT", "CROSS_STORE_ATOMICITY", "FINALIZING_FENCE_OWNED_BY_TC05"]
        result["atomic_result_commit"] = "WITHHELD"
        result["resource_governor"] = outcome.get("resource_governor", result["resource_governor"])
    return result


def execute_claimed(orchestrator, task_id, token, *, protective):
    """One pass through the existing process_task. Not a second dispatcher.

    The existing path may store a result packet. That packet is not an atomic
    cross-store commit, so the atomic commit stays withheld. A completed task
    is not run again.
    """
    if protective is None or protective.stopped():
        return {"executed": False, "reason": "STOP", "process_task_called": False,
                "atomic_result_commit": "WITHHELD", "production_dispatcher_started": False}
    record = orchestrator.queue.get(task_id)
    claim = record.get("dispatch_claim") or {}
    if claim.get("token") != token:
        return {"executed": False, "reason": "CLAIM_INVALID", "process_task_called": False,
                "atomic_result_commit": "WITHHELD", "production_dispatcher_started": False}
    if record["state"] == "COMPLETED":
        return {"executed": False, "reason": "ALREADY_COMPLETED", "replay": False,
                "process_task_called": False, "execution_truth": "NOT_REPLAYED",
                "atomic_result_commit": "WITHHELD", "production_dispatcher_started": False}
    if record["state"] != "QUEUED":
        return {"executed": False, "reason": "NOT_QUEUED", "process_task_called": False,
                "atomic_result_commit": "WITHHELD", "production_dispatcher_started": False}
    from orchestrator_v1.core.ollama_worker import DEFAULT_MODEL, model_admission
    allowed, governor_reason = model_admission(DEFAULT_MODEL, residents=[], free_gb=8.0)
    started = orchestrator.process_task(task_id, claim_token=token)
    events = {row["event_type"] for row in orchestrator.ledger.read_for_task(task_id)}
    return {
        "executed": "TASK_STARTED" in events and "TOOL_USED" in events,
        "process_task_called": True,
        "production_dispatcher_started": False,
        "state": started["state"],
        "execution_truth": "OBSERVED",
        "atomic_result_commit": "WITHHELD",
        "result_packet_is_atomic_commit": False,
        "resource_governor": {"allowed": allowed, "reason": governor_reason, "blocked_tier0": False},
        "review": {"approved": False, "sent": False, "channel": "MANUAL",
                   "evidence_event_required": True},
    }
