"""Durable sequential executor over the existing Orchestrator and Queue.

The coordinator creates ordinary child TASK_MANIFEST_V1 records.  It never
calls a model/tool directly and never selects a provider: each child is routed
and verified by the canonical Orchestrator.  Parent progress is persisted in
TaskQueue annotations, so a process restart can resume by polling child state.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timedelta, timezone

from core.result_packet import build_result_packet
from core.task_queue import new_task_id
from . import ministral_task_compiler
from .local_operations import build_execution_plan
from .trading_action_gate import broker_capability_reason, broker_effect_reason
from .task_result_view import build_task_result


def _now():
    return datetime.now(timezone.utc).isoformat()


class MultiStageExecutor:
    ACTION = "multi_stage_operations_v1"
    ACTIVE_PARENT_STATES = {"WAITING_PROVIDER", "RUNNING"}

    def __init__(self, orchestrator, *, capability_resolver=None, notification_sink=None,
                 interval_seconds=2):
        self.orchestrator = orchestrator
        self.queue = orchestrator.queue
        self.ledger = orchestrator.ledger
        self.capability_resolver = capability_resolver
        self.notification_sink = notification_sink or (lambda event: None)
        self.interval_seconds = max(.2, float(interval_seconds))
        self._stop = threading.Event()
        self._thread = None
        self.last_error_class = None
        self.last_tick_at = None

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        if self.running:
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="nexus-multi-stage", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout_seconds=10):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout_seconds)
        return not self.running

    def status(self):
        return {"running": self.running, "last_tick_at": self.last_tick_at,
                "last_error_class": self.last_error_class,
                "interval_seconds": self.interval_seconds}

    def submit(self, *, objective, created_by, conversation_id, relevant_paths=None,
               priority_class="P1_USER_TASK", premium_allowed=False):
        priority_map = {"P0_JARVIS_INTERACTIVE": "URGENT", "P1_USER_TASK": "HIGH",
                        "P2_TRADING_REVENUE_BACKGROUND": "NORMAL", "P3_RESEARCH": "LOW",
                        "P4_MAINTENANCE": "LOW"}
        reason = broker_effect_reason(objective, relevant_paths) or broker_capability_reason(
            ["summaries", "artifact_field_extraction"])
        if reason:
            self.ledger.append("TASK_BLOCKED", None, {
                "code": "TRADING_ACTION_BLOCKED", "reason": reason,
                "source": "multi_stage_executor", "executable_job": False,
            }, actor="jarvis_trading_action_gate")
            return None
        task_id = new_task_id()
        manifest = {
            "task_id": task_id, "title": objective[:120], "objective": objective,
            "task_type": "MAINTENANCE", "work_type": "routine_summary",
            "priority": priority_map.get(priority_class, "NORMAL"), "risk_level": "A1",
            "scientific_risk": "NONE", "code_risk": "NONE", "financial_risk": "NONE",
            "required_capabilities": ["summaries", "artifact_field_extraction"],
            "deterministic_tools_available": False, "repo_scope": "read-only operations",
            "files_allowed": list(relevant_paths or []),
            "files_forbidden": [".env", "**/.env", "**/*secret*", "MQL5/**"],
            "dependencies": [], "blockers": [], "expected_artifacts": ["RESULT_PACKET_V1"],
            "success_criteria": ["every required step is independently verified"],
            "verifier": "multi_stage_final_verifier_v1", "estimated_complexity": "MEDIUM",
            "estimated_runtime": "durable", "premium_allowed": bool(premium_allowed),
            "preferred_executor": "TIER1_LOCAL_CHEAP",
            "fallback_executors": (["TIER2_LOCAL_STRONG", "TIER3_CLAUDE"]
                                   if premium_allowed else ["TIER2_LOCAL_STRONG"]),
            "approval_required": "REVIEW_REQUIRED", "created_by": created_by,
            "created_at": _now(), "tenant_id": "tenant-1", "account_scope_id": None,
        }
        plan = build_execution_plan(
            objective, authorized_capabilities=manifest["required_capabilities"],
            resolver=self.capability_resolver)
        self.orchestrator.submit(
            manifest, action=self.ACTION,
            action_params={"conversation_id": conversation_id, "priority_class": priority_class,
                           "relevant_paths": list(relevant_paths or [])})
        # Remove the parent from the normal Dispatcher before its next poll;
        # only children are executable work items.
        self.queue.transition(task_id, "RUNNING", executor="MULTI_STAGE_COORDINATOR")
        self.queue.transition(task_id, "WAITING_PROVIDER", multi_stage_execution=plan)
        self.ledger.append("TASK_STARTED", task_id,
                           {"mode": "MULTI_STAGE", "priority_class": priority_class},
                           actor="multi_stage_executor_v1")
        self.notification_sink({"event_type": "TASK_STARTED", "task_id": task_id,
                                "status": "RUNNING", "summary": f"{task_id} avviata."})
        return task_id

    def run_once(self):
        processed = []
        for parent in self.queue.list_all():
            if parent.get("action") != self.ACTION or parent.get("state") not in self.ACTIVE_PARENT_STATES:
                continue
            self._advance(parent["task_id"])
            processed.append(parent["task_id"])
        self.last_tick_at = _now()
        self.last_error_class = None
        return processed

    def _advance(self, task_id):
        parent = self.queue.get(task_id)
        plan = parent.get("multi_stage_execution") or {}
        budget_failure = self._budget_failure(parent, plan)
        if budget_failure:
            return self._block_parent(parent, plan, budget_failure)
        steps = plan.get("steps") or []
        current = next((s for s in steps if s["state"] not in {"VERIFIED", "COMPLETED"}), None)
        if current is None:
            return self._complete_parent(parent, plan)
        if current.get("authorization_result") != "AUTHORIZED":
            current["state"] = "BLOCKED"
            return self._block_parent(parent, plan, "CAPABILITY_NOT_AUTHORIZED")

        child_id = current.get("child_task_id")
        if not child_id:
            return self._submit_step(parent, plan, current)
        child = self.queue.get(child_id)
        state = child["state"]
        if state == "COMPLETED":
            self._pause_active_budget(plan)
            packet = child.get("result_packet") or {}
            if not (packet.get("verifier") or {}).get("passed"):
                current["state"] = "FAILED"
                return self._block_parent(parent, plan, "CHILD_COMPLETED_WITHOUT_VERIFIER")
            current["state"] = "VERIFIED"
            current["result_packet"] = packet
            current["completed_at"] = _now()
            self.queue.annotate(parent["task_id"], multi_stage_execution=plan)
            self.ledger.append("STEP_COMPLETED", parent["task_id"],
                               {"step_id": current["step_id"], "child_task_id": child_id,
                                "verifier": current.get("verifier")},
                               actor="multi_stage_executor_v1")
            return self._advance(parent["task_id"])
        if state == "WAITING_APPROVAL":
            self._pause_active_budget(plan)
            current["state"] = "WAITING_APPROVAL"
            self.queue.annotate(parent["task_id"], multi_stage_execution=plan)
            return self._wait_parent(parent, plan, current, "WAITING_APPROVAL",
                                     "TASK_WAITING_APPROVAL",
                                     reason={"classification": "APPROVAL_REQUIRED",
                                             "required_intervention": "USER_APPROVAL"})
        if state == "WAITING_PROVIDER" and not child.get("escalation"):
            # Normal Local Agent Bridge lease/execution, not a premium wait.
            return None
        if state in {"ESCALATION_REQUIRED", "WAITING_PROVIDER", "WAITING_REVIEW_PROVIDER"}:
            escalation = dict(child.get("escalation") or {})
            classification = escalation.get("classification") or "PROVIDER_ESCALATION_REQUIRED"
            bridge = getattr(self.orchestrator, "local_bridge", None)
            if (current.get("state") == "WAITING_CONTEXT" and
                    classification == "LOCAL_BRIDGE_OFFLINE" and bridge is not None and
                    bridge.can_execute(child)):
                current["state"] = "RUNNING"
                current["resumed_at"] = _now()
                current.pop("wait_reason", None)
                self._start_active_budget(plan)
                self.queue.annotate(parent["task_id"], multi_stage_execution=plan)
                self.queue.transition(child_id, "QUEUED", escalation=None,
                                      dispatch_last_error=None)
                self.ledger.append("TASK_RESUMED", parent["task_id"],
                                   {"step_id": current["step_id"],
                                    "child_task_id": child_id,
                                    "reason": "LOCAL_BRIDGE_ONLINE"},
                                   actor="multi_stage_executor_v1")
                return None
            target = escalation.get("target")
            premium_allowed = bool(parent.get("manifest", {}).get("premium_allowed"))
            premium_targets = {"CLAUDE", "CODEX", "OPENAI", "TIER3_CLAUDE", "TIER4_CODEX"}
            is_premium_wait = premium_allowed and target in premium_targets
            step_state = "WAITING_FOR_PREMIUM" if is_premium_wait else "WAITING_CONTEXT"
            intervention = ("AUTHORIZE_PREMIUM" if is_premium_wait
                            else "RESTORE_OR_PROVIDE_AUTHORIZED_LOCAL_CAPABILITY")
            reason = {
                "classification": classification,
                "target": target,
                "premium_allowed": premium_allowed,
                "required_intervention": intervention,
                "child_state": state,
            }
            current["state"] = step_state
            current["wait_reason"] = reason
            self._pause_active_budget(plan)
            self.queue.annotate(parent["task_id"], multi_stage_execution=plan)
            return self._wait_parent(parent, plan, current, step_state, "TASK_ESCALATED",
                                     reason=reason)
        if state in {"FAILED", "BLOCKED", "CANCELLED"}:
            self._pause_active_budget(plan)
            current["state"] = "FAILED" if state == "FAILED" else "BLOCKED"
            return self._block_parent(parent, plan, f"CHILD_{state}")

    def _submit_step(self, parent, plan, step):
        prior = [s.get("result_packet") for s in plan["steps"] if s.get("result_packet")]
        context_note = (" Prior verified steps: " + str(len(prior))) if prior else ""
        goal = (f"{parent['manifest']['objective']}\nCurrent required capability: "
                f"{step['required_capability']}.{context_note}")
        reason = broker_effect_reason(goal)
        if reason:
            self.ledger.append("TASK_BLOCKED", parent["task_id"], {
                "code": "TRADING_ACTION_BLOCKED", "reason": reason,
                "source": "multi_stage_step", "executable_job": False,
            }, actor="jarvis_trading_action_gate")
            return self._block_parent(parent, plan, reason)
        manifest, action, params = ministral_task_compiler.compile_task(
            "repo_inspection_v1",
            goal=goal,
            relevant_paths=(parent.get("action_params") or {}).get("relevant_paths", []),
            created_by=f"multi_stage:{parent['task_id']}",
            conversation_id=(parent.get("action_params") or {}).get("conversation_id"))
        manifest["priority"] = parent["manifest"]["priority"]
        manifest["required_capabilities"] = sorted(set(
            manifest["required_capabilities"] + [step["required_capability"]]))
        manifest["premium_allowed"] = parent["manifest"]["premium_allowed"]
        manifest["fallback_executors"] = parent["manifest"]["fallback_executors"]
        params.update({"parent_task_id": parent["task_id"], "step_id": step["step_id"]})
        reason = broker_effect_reason(goal) or broker_capability_reason(
            manifest["required_capabilities"])
        if reason:
            self.ledger.append("TASK_BLOCKED", parent["task_id"], {
                "code": "TRADING_ACTION_BLOCKED", "reason": reason,
                "source": "multi_stage_step", "executable_job": False,
            }, actor="jarvis_trading_action_gate")
            return self._block_parent(parent, plan, reason)
        self.orchestrator.submit(manifest, action=action, action_params=params)
        step.update({"state": "RUNNING", "child_task_id": manifest["task_id"],
                     "started_at": _now()})
        self._start_active_budget(plan)
        plan["current_step"] = step["step_id"]
        self.queue.annotate(parent["task_id"], multi_stage_execution=plan)
        self.ledger.append("TASK_CREATED", manifest["task_id"],
                           {"parent_task_id": parent["task_id"], "step_id": step["step_id"]},
                           actor="multi_stage_executor_v1")

    def _complete_parent(self, parent, plan):
        if not plan.get("steps") or any(s.get("state") != "VERIFIED" for s in plan["steps"]):
            return self._block_parent(parent, plan, "FINAL_VERIFIER_INCOMPLETE_STEPS")
        artifacts = [f"task://{s['child_task_id']}" for s in plan["steps"]]
        packet = build_result_packet(
            task_id=parent["task_id"], executor="MULTI_STAGE_COORDINATOR",
            start_time=parent.get("started_at") or parent["created_at"], end_time=_now(),
            files_read=[], files_changed=[], tools_or_commands=["orchestrator_child_tasks"],
            artifacts_created=artifacts, tests_ran=True, tests_passed=len(plan["steps"]),
            tests_failed=0, verifier_ran=True, verifier_passed=True, verifier_errors=[],
            commit=None, push_status="NOT_APPLICABLE", decision="COMPLETED",
            confidence="MEDIUM", limitations=["read-only bounded multi-stage execution"],
            unresolved_issues=[], suggested_next_tasks=[], escalation_needed=False)
        plan["current_step"] = None
        self.queue.transition(parent["task_id"], "COMPLETED", result_packet=packet,
                              multi_stage_execution=plan)
        completed_record = self.queue.get(parent["task_id"])
        result_view = build_task_result(self.queue, completed_record)
        self.ledger.append("TASK_COMPLETED", parent["task_id"],
                           {"verified_steps": len(plan["steps"])}, actor="multi_stage_executor_v1")
        concise = result_view.get("summary") or "Risultato non disponibile."
        if len(concise) > 600:
            concise = concise[:597].rstrip() + "..."
        self.notification_sink({"event_type": "TASK_COMPLETED", "task_id": parent["task_id"],
                                "status": "COMPLETED",
                                "summary": (f"{parent['task_id']} completata: {len(plan['steps'])} "
                                            f"step verificati. {concise}"),
                                "details": result_view})

    def _wait_parent(self, parent, plan, step, step_state, event_type, *, reason):
        transition = {
            "event_type": event_type,
            "step_id": step.get("step_id"),
            "step_state": step_state,
            "child_task_id": step.get("child_task_id"),
            "reason": reason,
        }
        canonical = json.dumps(transition, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True)
        delivery_key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if not self.queue.record_delivery_once(parent["task_id"], delivery_key,
                                               metadata=transition):
            return None
        self.ledger.append(event_type, parent["task_id"], transition,
                           actor="multi_stage_executor_v1")
        classification = reason.get("classification") or "UNKNOWN"
        intervention = reason.get("required_intervention") or "REVIEW_TASK"
        if step_state == "WAITING_CONTEXT":
            summary = (f"{parent['task_id']} in attesa di una risorsa locale autorizzata. "
                       f"Motivo: {classification}. Intervento: {intervention}. "
                       "Nessuna chiamata premium eseguita.")
        elif step_state == "WAITING_FOR_PREMIUM":
            summary = (f"{parent['task_id']} richiede autorizzazione premium. "
                       f"Motivo: {classification}. Target: {reason.get('target') or 'UNKNOWN'}.")
        else:
            summary = f"{parent['task_id']}: {step_state}. Motivo: {classification}."
        self.notification_sink({"event_type": event_type, "task_id": parent["task_id"],
                                "status": step_state, "summary": summary,
                                "details": transition})

    def _block_parent(self, parent, plan, reason):
        self._pause_active_budget(plan)
        self.queue.transition(parent["task_id"], "BLOCKED", multi_stage_execution=plan,
                              dispatch_last_error=reason,
                              recovery={"classification": reason, "recovered_at": None})
        self.ledger.append("TASK_FAILED", parent["task_id"], {"classification": reason},
                           actor="multi_stage_executor_v1")
        self.notification_sink({"event_type": "TASK_FAILED", "task_id": parent["task_id"],
                                "status": "BLOCKED", "summary": f"{parent['task_id']} bloccata: {reason}."})

    @staticmethod
    def _accounting(plan):
        """Return durable accounting, upgrading pre-fix plans without changing their state."""
        created = plan.get("created_at") or _now()
        return plan.setdefault("budget_accounting", {
            "active_seconds_used": 0.0, "active_started_at": None,
            "updated_at": created,
        })

    def _start_active_budget(self, plan):
        accounting = self._accounting(plan)
        if not accounting.get("active_started_at"):
            accounting["active_started_at"] = _now()
            accounting["updated_at"] = accounting["active_started_at"]

    def _pause_active_budget(self, plan):
        accounting = self._accounting(plan)
        started_at = accounting.get("active_started_at")
        if started_at:
            now = datetime.now(timezone.utc)
            started = datetime.fromisoformat(started_at)
            accounting["active_seconds_used"] = round(
                float(accounting.get("active_seconds_used", 0.0)) +
                max(0.0, (now - started).total_seconds()), 6)
            accounting["active_started_at"] = None
            accounting["updated_at"] = now.isoformat()

    def _budget_failure(self, parent, plan):
        now = datetime.now(timezone.utc)
        created = datetime.fromisoformat(plan.get("created_at") or parent["created_at"])
        absolute_deadline = plan.get("task_absolute_deadline_at")
        if absolute_deadline:
            deadline = datetime.fromisoformat(absolute_deadline)
        else:
            deadline_seconds = int(plan.get("task_absolute_deadline_seconds", 86400))
            deadline = created + timedelta(seconds=deadline_seconds)
        if now > deadline:
            return "TASK_ABSOLUTE_DEADLINE_EXCEEDED"

        accounting = self._accounting(plan)
        active_used = float(accounting.get("active_seconds_used", 0.0))
        if accounting.get("active_started_at"):
            active_used += max(0.0, (now - datetime.fromisoformat(
                accounting["active_started_at"])).total_seconds())
        active_limit = int(plan.get("task_active_budget_seconds",
                                    plan.get("task_total_budget_seconds", 900)))
        if active_used > active_limit:
            return "TASK_ACTIVE_EXECUTION_BUDGET_EXCEEDED"
        return None

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as exc:
                self.last_error_class = type(exc).__name__
            self._stop.wait(self.interval_seconds)
