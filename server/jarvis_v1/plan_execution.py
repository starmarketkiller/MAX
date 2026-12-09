"""One allowlisted execution of the existing mission-plan reader.

The command is separate from capability consultation. It submits one task
to the existing queue and, when that task is the only queued work, calls
DurableQueueDispatcher.run_once. It does not start the dispatcher thread,
does not call a model, and does not accept a path from the operator.
"""
from __future__ import annotations

import contextvars
import re
from datetime import datetime, timezone
from pathlib import Path

from core.task_queue import new_task_id
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher

from jarvis_v1.capability_graph import (
    PLAN_CAPABILITY_ID, PLAN_PROVIDER_ID, build_capability_graph)
from jarvis_v1.capability_match import match_request
from jarvis_v1.mission_planner import production_plan_sources

ACTION = "consult_mission_plan"
CANONICAL_PLAN_ROOT = Path(
    r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2"
    r"\JV_ORCH_05A_RUN\engineering_mission_plan")
_REQUIREMENT = re.compile(r"NEW-\d{2}")
_BINDING = contextvars.ContextVar("nexus_plan_execution_binding", default=None)


def resolve_plan_binding():
    """Server-selected documents. A missing bind uses the canonical pair."""
    bound = _BINDING.get()
    if bound is None:
        return production_plan_sources(), CANONICAL_PLAN_ROOT
    return bound


def bind_plan_execution(sources, root: Path):
    return _BINDING.set((sources, Path(root)))


def reset_plan_execution(token) -> None:
    _BINDING.reset(token)


class PlanExecution:
    def __init__(self, service):
        self.service = service

    def command(self, message, scope, parts):
        from jarvis_v1.service import engineering_operator_trusted

        if not engineering_operator_trusted(scope.user_id):
            return self._reject(message, "UNAUTHORIZED", "Operatore non autorizzato.")
        if len(parts) < 3 or parts[1].lower() != "run":
            return self._reject(message, "MISSION_REJECTED", "Comando non accettato.")
        action = parts[2].lower()
        if action == "status" and len(parts) == 3:
            return self._status(message, scope)
        if action != "plan":
            return self._reject(
                message, "INCOMPATIBLE_CAPABILITY",
                "Il comando esegue solo la consultazione del piano.")
        requirement_id = None
        if len(parts) == 4:
            requirement_id = parts[3].upper()
            if not _REQUIREMENT.fullmatch(requirement_id):
                return self._reject(message, "INPUT_REJECTED", "Input non accettato.")
        elif len(parts) != 3:
            return self._reject(message, "INPUT_REJECTED", "Input non accettato.")
        return self._execute(message, scope, requirement_id)

    def _execute(self, message, scope, requirement_id):
        match = match_request(build_capability_graph(self._project_root()), "consult_plan")
        stages = self._stages(match, scope.user_id)
        selected = match.get("selected") or {}
        if stages["selectable_for_execution"] != [PLAN_PROVIDER_ID]:
            return self._reject(
                message, "BLOCKED_CAPABILITY_UNAVAILABLE",
                "Nessuna capacità compatibile è selezionabile.")
        if selected.get("provider_id") != PLAN_PROVIDER_ID:
            return self._reject(
                message, "INCOMPATIBLE_CAPABILITY",
                "La capacità selezionata non è il lettore del piano.")
        budget = getattr(self.service, "_plan_execution_budget", None)
        if budget is not None and self._claims(scope.user_id) >= budget:
            return self._reject(message, "BUDGET_EXHAUSTED", "Budget di esecuzione esaurito.")
        task_id, created = self._submit(scope.user_id, requirement_id)
        record = self.service.queue.get(task_id)
        if record["state"] == "RUNNING":
            self._recover()
            record = self.service.queue.get(record["task_id"])
        executed = False
        if record["state"] == "QUEUED" and self._only_queued(record["task_id"]):
            if budget is not None and self._claims(scope.user_id) >= budget:
                return self._reject(message, "BUDGET_EXHAUSTED", "Budget di esecuzione esaurito.")
            executed = self._run_once(record["task_id"])
            record = self.service.queue.get(record["task_id"])
        return self._present(
            message, scope, record, match, stages, executed_this_request=executed,
            created=created)

    def _status(self, message, scope):
        record = self._latest(scope.user_id)
        if record is None:
            return self._reject(message, "RESULT_MISSING", "Nessuna esecuzione del piano è registrata.")
        match = match_request(build_capability_graph(self._project_root()), "consult_plan")
        return self._present(
            message, scope, record, match, self._stages(match, scope.user_id),
            executed_this_request=False, created=False)

    def _submit(self, user_id: str, requirement_id: str | None):
        key = requirement_id or "ALL"
        params = {} if requirement_id is None else {"requirement_id": requirement_id}
        objective = f"Consultazione deterministica del piano missioni ({key})."
        manifest = {
            "task_id": new_task_id(),
            "title": "Consultazione del piano missioni",
            "objective": objective,
            "task_type": "DOCUMENTATION",
            "work_type": "routine_summary",
            "priority": "NORMAL",
            "risk_level": "A1",
            "scientific_risk": "LOW",
            "code_risk": "NONE",
            "financial_risk": "NONE",
            "required_capabilities": ["summaries"],
            "deterministic_tools_available": True,
            "repo_scope": "none",
            "files_allowed": [],
            "files_forbidden": ["MQL5/**", ".env", "**/.env", "**/*secret*"],
            "dependencies": [],
            "blockers": [],
            "expected_artifacts": ["RESULT_PACKET_V1"],
            "success_criteria": ["digest verified", "plan not rewritten"],
            "verifier": "mission_plan_digest",
            "estimated_complexity": "SMALL",
            "estimated_runtime": "durable",
            "premium_allowed": False,
            "preferred_executor": "TIER1_LOCAL_CHEAP",
            "fallback_executors": ["TIER2_LOCAL_STRONG"],
            "approval_required": "REVIEW_REQUIRED",
            "created_by": f"jarvis:{user_id}",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "tenant_id": "tenant-1",
            "account_scope_id": None,
        }
        return self.service.orchestrator.submit_idempotent(
            manifest, idempotency_scope=f"plan-consult:{user_id}",
            idempotency_key=key, dependencies=[], action=ACTION, action_params=params)

    def _run_once(self, task_id: str) -> bool:
        sources = self.service._plan_sources()
        root = getattr(self.service, "_mission_plan_root", None) or CANONICAL_PLAN_ROOT
        token = bind_plan_execution(sources, root)
        dispatcher = DurableQueueDispatcher(self.service.orchestrator, poll_seconds=0.05)
        try:
            current = self.service.queue.get(task_id)
            if current["state"] != "QUEUED":
                return False
            before = int(current.get("dispatch_attempts") or 0)
            dispatcher.run_once()
            after = int(self.service.queue.get(task_id).get("dispatch_attempts") or 0)
        finally:
            reset_plan_execution(token)
        return after > before and dispatcher.running is False and dispatcher._thread is None

    def _recover(self) -> None:
        dispatcher = DurableQueueDispatcher(self.service.orchestrator, poll_seconds=0.05)
        orphaned = self.service.queue.recover_orphaned_running(dispatcher.owner_id)
        for task_id in orphaned:
            self.service.ledger.append("TASK_ORPHANED", task_id, {
                "classification": "ORPHANED_RUNNING_AFTER_RESTART",
                "action": "BLOCKED_FAIL_CLOSED",
            }, actor="plan_execution")
            self.service.ledger.append("TASK_BLOCKED", task_id, {
                "reason": "orphaned RUNNING task after process restart; manual review required",
                "provenance": "local_deterministic",
            }, actor="plan_execution")

    def _present(self, message, scope, record, match, stages, *, executed_this_request, created):
        task_id = record["task_id"]
        if record["state"] == "COMPLETED" and not self._ledger_ok(task_id):
            return self._reject(message, "LEDGER_INCONSISTENT", "Il ledger non conferma l'esecuzione.")
        packet = record.get("result_packet")
        plan_result = record.get("plan_result")
        if record["state"] == "COMPLETED" and (not packet or not plan_result):
            return self._reject(message, "RESULT_MISSING", "Il risultato dell'esecuzione è assente.")
        errors = []
        if record["state"] != "COMPLETED":
            errors = list((packet or {}).get("verifier", {}).get("errors") or [])
            if not errors and plan_result:
                errors = [plan_result.get("code") or record["state"]]
        if executed_this_request and record["state"] == "COMPLETED":
            self.service.ledger.append("RESULT_DELIVERED", task_id, {
                "message_id": message["message_id"],
                "capability_id": PLAN_CAPABILITY_ID,
                "provider_id": PLAN_PROVIDER_ID,
                "operator": scope.user_id,
                "provenance": "local_deterministic",
                "manifest_sha256": (plan_result or {}).get("manifest_sha256"),
            }, actor="plan_execution")
        else:
            self.service.ledger.append("TASK_STATUS_REQUESTED", task_id, {
                "message_id": message["message_id"],
                "view": "PLAN_EXECUTION",
                "executed": False,
            }, actor="plan_execution")
        events = [row for row in self.service.ledger.read_all() if row.get("task_id") == task_id]
        ledger_ref = events[-1]["event_id"] if events else None
        details = {
            "view": "PLAN_EXECUTION",
            "request_id": message["message_id"],
            "task_id": task_id,
            "capability_id": PLAN_CAPABILITY_ID,
            "provider_id": (plan_result or {}).get("provider_id") or PLAN_PROVIDER_ID,
            "provider": "deterministic_worker",
            "operator": scope.user_id,
            "source": {
                "master_sha256": (plan_result or {}).get("master_sha256"),
                "report_sha256": (plan_result or {}).get("report_sha256"),
                "manifest_sha256": (plan_result or {}).get("manifest_sha256"),
                "files_read": (packet or {}).get("files_read") or [],
            },
            "execution_state": record["state"],
            "duration_seconds": _duration(packet),
            "budget": {
                "premium": 0,
                "claims_this_request": 1 if executed_this_request else 0,
                "numeric_cost": "UNKNOWN",
            },
            "provenance": "local_deterministic",
            "tests_executed_by_this_command": [],
            "master_test_executed": False,
            "errors": errors,
            "ledger_ref": ledger_ref,
            "plan_state": (plan_result or {}).get("plan_state"),
            "proposal_count": (plan_result or {}).get("proposal_count"),
            "proposal": (plan_result or {}).get("proposal"),
            "plan_rewritten": (plan_result or {}).get("plan_rewritten"),
            "created_this_request": created,
            "executed_this_request": executed_this_request,
            "activity_executed": executed_this_request,
            "match": match,
            "stages": stages,
            "executable": False,
            "telemetry": _telemetry(record, packet, errors, executed_this_request),
        }
        status = "COMPLETED" if record["state"] == "COMPLETED" else record["state"]
        return self.service._response(
            message, "TASK_RESULT", "Consultazione del piano eseguita." if executed_this_request
            else "Stato della consultazione del piano.",
            task_id=task_id, status=status, details=details)

    def _stages(self, match, user_id: str) -> dict:
        from jarvis_v1.service import engineering_operator_trusted

        stages = dict(match.get("stages") or {})
        selected = match.get("selected") or {}
        authorized = []
        selectable = []
        if (engineering_operator_trusted(user_id)
                and selected.get("provider_id") == PLAN_PROVIDER_ID
                and selected.get("tested") and selected.get("available")):
            authorized = [PLAN_PROVIDER_ID]
            selectable = [PLAN_PROVIDER_ID]
        stages["authorized"] = authorized
        stages["selectable_for_execution"] = selectable
        return stages

    def _claims(self, user_id: str) -> int:
        created_by = f"jarvis:{user_id}"
        count = 0
        for record in self.service.queue.list_all():
            if record.get("action") != ACTION:
                continue
            if (record.get("manifest") or {}).get("created_by") != created_by:
                continue
            if int(record.get("dispatch_attempts") or 0) > 0:
                count += 1
        return count

    def _latest(self, user_id: str):
        created_by = f"jarvis:{user_id}"
        rows = [
            record for record in self.service.queue.list_all()
            if record.get("action") == ACTION
            and (record.get("manifest") or {}).get("created_by") == created_by
        ]
        if not rows:
            return None
        rows.sort(key=lambda record: record.get("created_at") or "")
        return rows[-1]

    def _only_queued(self, task_id: str) -> bool:
        queued = [record["task_id"] for record in self.service.queue.list_all()
                  if record["state"] == "QUEUED"]
        return queued == [task_id]

    def _ledger_ok(self, task_id: str) -> bool:
        kinds = {
            row["event_type"] for row in self.service.ledger.read_all()
            if row.get("task_id") == task_id
        }
        required = {"TASK_STARTED", "TOOL_USED", "FILE_READ", "TASK_COMPLETED"}
        if not required <= kinds:
            return False
        tools = [
            row for row in self.service.ledger.read_all()
            if row.get("task_id") == task_id and row["event_type"] == "TOOL_USED"
        ]
        return any(row["payload"].get("provenance") == "local_deterministic" for row in tools)

    def _project_root(self) -> Path:
        return Path(__file__).resolve().parents[2]

    def _reject(self, message, code: str, summary: str):
        self.service.ledger.append("TASK_BLOCKED", None, {
            "code": code, "view": "PLAN_EXECUTION", "executable_job": False,
            "provenance": "local_deterministic",
        }, actor="plan_execution")
        return self.service._response(
            message, "ERROR", summary, status="REJECTED", details={
                "view": "PLAN_EXECUTION", "code": code,
                "provenance": "local_deterministic",
                "executed_this_request": False, "activity_executed": False,
                "executable": False,
            })


def _telemetry(record, packet, errors, executed_this_request) -> dict:
    from jarvis_v1.mission_planner import PLAN_MISSION_ID
    from jarvis_v1.mission_telemetry import observe_mission

    error = errors[0] if errors else None
    if not isinstance(error, str):
        failure = (record.get("recovery") or {}).get("failure_class")
        error = failure if isinstance(failure, str) else None
    return observe_mission({
        "mission_id": PLAN_MISSION_ID,
        "task_id": record.get("task_id"),
        "capability_id": PLAN_CAPABILITY_ID,
        "executor": "deterministic_worker",
        "state": record.get("state"),
        "duration_seconds": _duration(packet),
        "attempts": int(record.get("dispatch_attempts") or 0),
        "check_result": "PASS" if record.get("state") == "COMPLETED" and not errors else "STOP",
        "error_class": error if isinstance(error, str) else None,
        "numeric_cost": "UNKNOWN",
        "application_executed": executed_this_request,
    })


def _duration(packet) -> float | None:
    if not packet or not packet.get("start_time") or not packet.get("end_time"):
        return None
    start = datetime.fromisoformat(packet["start_time"])
    end = datetime.fromisoformat(packet["end_time"])
    return (end - start).total_seconds()
