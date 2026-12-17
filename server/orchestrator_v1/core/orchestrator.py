#!/usr/bin/env python3
"""NEXUS Orchestrator V1 Core - classe Orchestrator top-level.

Collega: TaskQueue, EventLedger, Router, deterministic_worker, ollama_worker,
retry_escalation, context_packet, result_packet.

Per i task TIER1/2 (locali via Ministral) il "come" concreto (prompt da
mandare, come verificare la risposta, come applicare l'output) e' delegato
a un LocalTaskHandler registrato per action - il Core resta generico, ogni
tipo concreto di task (fix di un test fragile, backfill di una metrica,
ecc.) porta la propria logica, cosi' come gia' fatto nei pilot delle fasi
precedenti (Claude orchestra, il worker locale fa il lavoro).

Approval boundary (Fase 14 del task): un handler che produce un cambiamento
a un file REALE del repository (non sandbox) deve dichiararlo
(`ApplyResult.touches_real_repo_files=True`) - se `approval_required` del
manifest non e' AUTO, l'Orchestrator si ferma a WAITING_APPROVAL SENZA
scrivere il file reale, anche se il worker locale ha gia' prodotto e
verificato (in sandbox) una patch corretta."""
import os
import sys
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

CORE_DIR = os.path.dirname(os.path.abspath(__file__))
ORCH_DIR = os.path.dirname(CORE_DIR)
sys.path.insert(0, ORCH_DIR)

from core.task_queue import TaskQueue  # noqa: E402
from core.ledger import EventLedger  # noqa: E402
from core.router import route  # noqa: E402
from core import deterministic_worker  # noqa: E402
from core import ollama_worker  # noqa: E402
from core import resource_lease  # noqa: E402
from core import retry_escalation  # noqa: E402
from core.context_packet import build_from_task_record  # noqa: E402
from core.result_packet import build_result_packet, compute_confidence, now_iso  # noqa: E402
from core import capability as capability_module  # noqa: E402

_PROPOSAL_BINDING_KEYS = ("baselines", "attempt", "newline_policy",
                          "proposal_sha256", "baseline_sha256")


def _stored_proposal(parsed, test_results):
    patch = {"changes": parsed.get("changes", []), "test_results": test_results}
    for key in _PROPOSAL_BINDING_KEYS:
        if key in parsed:
            patch[key] = parsed[key]
    return patch


@dataclass
class VerifyResult:
    passed: bool
    parsed_output: Any = None
    errors: list = field(default_factory=list)
    is_logic_error: bool = False  # True se il worker ha risposto ma con un output SBAGLIATO
                                  # (non un crash/timeout) - usato dalla classificazione fallimenti


@dataclass
class ApplyResult:
    files_changed: list = field(default_factory=list)
    artifacts_created: list = field(default_factory=list)
    touches_real_repo_files: bool = False
    proposal_only: bool = False  # True se il cambiamento e' solo PROPOSTO (verificato in
                                # sandbox) ma non applicato al file reale - stato tipico di
                                # WAITING_APPROVAL


class LocalTaskHandler:
    """Interfaccia che ogni tipo concreto di task locale deve implementare."""

    def build_prompt(self, task_record) -> str:
        raise NotImplementedError

    def verify(self, task_record, response_text) -> VerifyResult:
        raise NotImplementedError

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        raise NotImplementedError


class Orchestrator:
    def __init__(self, queue_path=None, ledger_path=None):
        self.queue = TaskQueue(path=queue_path)
        self.ledger = EventLedger(path=ledger_path)
        self.local_handlers = {}  # action -> LocalTaskHandler
        self.local_bridge = None
        # In-process only. Two OS processes do not share this lock.
        self._apply_guard = threading.Lock()
        self._apply_locks = {}

    def register_local_handler(self, action, handler: LocalTaskHandler):
        self.local_handlers[action] = handler

    def set_local_bridge(self, bridge):
        """Attach an outbound-only executor transport; routing stays in Core."""
        self.local_bridge = bridge

    def submit(self, manifest, dependencies=None, action=None, action_params=None):
        record = self.queue.submit(manifest, dependencies=dependencies, action=action,
                                  action_params=action_params)
        self.ledger.append("TASK_CREATED", record["task_id"],
                          {"title": manifest["title"], "task_type": manifest["task_type"]})
        deps_ok = all(self.queue.get(d)["state"] == "COMPLETED" for d in (dependencies or []))
        new_state = "QUEUED" if deps_ok else "WAITING_DEPENDENCY"
        self.queue.transition(record["task_id"], new_state)
        self.ledger.append("TASK_QUEUED" if new_state == "QUEUED" else "TASK_BLOCKED",
                          record["task_id"], {"reason": "dependencies pending" if not deps_ok else ""})
        return record["task_id"]

    def submit_idempotent(self, manifest, *, idempotency_scope, idempotency_key,
                          dependencies=None, action=None, action_params=None):
        record, created = self.queue.submit_idempotent(
            manifest, idempotency_scope=idempotency_scope,
            idempotency_key=idempotency_key, dependencies=dependencies,
            action=action, action_params=action_params)
        if created:
            self.ledger.append("TASK_CREATED", record["task_id"],
                               {"title": manifest["title"], "task_type": manifest["task_type"]})
            event_type = "TASK_QUEUED" if record["state"] == "QUEUED" else "TASK_BLOCKED"
            self.ledger.append(event_type, record["task_id"], {
                "reason": "" if record["state"] == "QUEUED" else "dependencies pending"})
        return record["task_id"], created

    def process_task(self, task_id, claim_token=None, effect_gate=None):
        """Esegue UN ciclo completo (route -> execute -> verify -> retry/
        escalation -> result packet) per un singolo task. Ritorna il record
        aggiornato."""
        record = self.queue.get(task_id)
        if record.get("approval_effect") == "ACCEPT_ONLY":
            raise AssertionError(f"ACCEPT_ONLY non e' eseguibile: {task_id}")
        record = self.queue.try_promote(task_id)  # WAITING_DEPENDENCY -> QUEUED se ora pronto
        self.queue.assert_claim(task_id, claim_token)
        if record["state"] not in ("QUEUED",):
            raise AssertionError(f"process_task richiede stato QUEUED, trovato {record['state']}")

        manifest = record["manifest"]
        decision = route(record)
        self.queue.transition(task_id, "RUNNING", executor=decision.executor)
        # All execution/escalation builders must receive the canonical RUNNING
        # projection, never the stale QUEUED snapshot read before transition.
        record = self.queue.get(task_id)
        self.ledger.append("TASK_STARTED", task_id, {"tier": decision.tier,
                          "executor": decision.executor, "reason": decision.reason})

        if decision.tier == "TIER0_DETERMINISTIC":
            return self._run_deterministic(task_id, record, decision, claim_token=claim_token, effect_gate=effect_gate)
        if decision.tier in ("TIER1_LOCAL_CHEAP", "TIER2_LOCAL_STRONG"):
            return self._run_local(task_id, record, decision, claim_token=claim_token, effect_gate=effect_gate)
        # ESCALATION_REQUIRED diretta dal router (nessun tentativo locale possibile)
        return self._escalate(task_id, record, decision.executor, "ROUTER_DIRECT_ESCALATION", [])

    # ---- TIER 0 ------------------------------------------------------
    def _claim_lost_after_effect(self, task_id, action):
        """The action already ran but the dispatch claim is gone (released, replaced or expired): the result must not be recorded as a completion by a
        non-owner. Fail closed like the dispatcher's own ambiguous-execution path; the effects that happened stay on the record."""
        self.queue.transition(task_id, "BLOCKED", dispatch_last_error="CLAIM_LOST_DURING_EXECUTION",
                              recovery={"classification": "CLAIM_LOST_AFTER_EFFECT", "action": "BLOCKED_FAIL_CLOSED", "tool": action})
        self.ledger.append("TASK_BLOCKED", task_id, {"reason": "dispatch claim lost during execution; completion not recorded; manual review required",
                                                     "classification": "CLAIM_LOST_AFTER_EFFECT"})
        return self.queue.get(task_id)

    def _run_deterministic(self, task_id, record, decision, claim_token=None, effect_gate=None):
        start = now_iso()
        action = record["action"]
        params = record["action_params"]
        # TOOL_USED is written BEFORE the call: it records the intent to use the tool, not its outcome (Convergence 02).
        tool_payload = {"tool": action, "params_keys": list(params), "phase": "INTENT_BEFORE_EXECUTION"}
        if action == "consult_mission_plan":
            tool_payload["provenance"] = "local_deterministic"
        self.ledger.append("TOOL_USED", task_id, tool_payload)
        result = deterministic_worker.execute(action, params)

        if action == "consult_mission_plan" and result.get("files_changed"):
            result["success"] = False
            result["errors"] = list(result["errors"]) + ["WRITE_FORBIDDEN"]

        if result["files_read"]:
            self.ledger.append("FILE_READ", task_id, {"files": result["files_read"]})
        if result["files_changed"]:
            self.ledger.append("FILE_CHANGED", task_id, {"files": result["files_changed"]})

        if result["success"]:
            try:                       # the claim was asserted once before the action; re-validate it where the RESULT is recorded
                self.queue.assert_claim(task_id, claim_token)
            except AssertionError:
                return self._claim_lost_after_effect(task_id, action)
            # Approval boundary (§14): un'azione deterministica che scrive un file REALE
            # del repository deve rispettare la stessa regola di un'azione locale - vale
            # per QUALUNQUE tier, non solo per Ministral. Gap trovato durante NEXUS TASK
            # #0003 (la prima azione TIER0 di questo Core a scrivere davvero un file reale)
            # e corretto qui, nel Core, non nel singolo task.
            # A successful worker action is not an independent verification.
            # The legacy worker envelope cannot attest the six confidence signals.
            confidence, _ = compute_confidence(
                verifier_ran=False, verifier_passed=False, tests_ran=False,
                tests_passed=0, tests_failed=0,
                expected_artifacts=record["manifest"]["expected_artifacts"],
                artifacts_created=[], schema_valid=False, provenance_ok=False,
                contradicts_canonical=False)
            evidence_limit = "Worker reported success; independent verification not established."
            touches_real_repo = bool(result["files_changed"])
            approval = record["manifest"]["approval_required"]
            if touches_real_repo and approval != "AUTO":
                self.ledger.append("APPROVAL_REQUIRED", task_id,
                                  {"reason": "azione deterministica ha modificato/proposto "
                                            f"modifiche a file reali - approval_required="
                                            f"{approval}, non AUTO", "files": result["files_changed"]})
                packet = build_result_packet(
                    task_id=task_id, executor="deterministic_worker", start_time=start,
                    end_time=now_iso(), files_read=result["files_read"], files_changed=[],
                    tools_or_commands=result["tools_or_commands"],
                    artifacts_created=result["files_changed"], tests_ran=False, tests_passed=0,
                    tests_failed=0, verifier_ran=False, verifier_passed=False, verifier_errors=[],
                    commit=None, push_status="NOT_APPLICABLE",
                    decision="PATCH_READY_AWAITING_APPROVAL", confidence=confidence,
                    limitations=[evidence_limit, "Worker reports file changes; approval remains required."], unresolved_issues=[],
                    suggested_next_tasks=["approvare la modifica proposta"],
                    escalation_needed=False)
                self.queue.transition(task_id, "WAITING_APPROVAL", result_packet=packet,
                                     approval_effect="REQUEUE")
                return self.queue.get(task_id)

            packet = build_result_packet(
                task_id=task_id, executor="deterministic_worker", start_time=start,
                end_time=now_iso(), files_read=result["files_read"],
                files_changed=result["files_changed"],
                tools_or_commands=result["tools_or_commands"], artifacts_created=[],
                tests_ran=False,
                tests_passed=0,
                tests_failed=0, verifier_ran=False, verifier_passed=False, verifier_errors=[],
                commit=None, push_status="NOT_APPLICABLE", decision="COMPLETED",
                confidence=confidence, limitations=[evidence_limit, "Test counts not attested by worker envelope."], unresolved_issues=[],
                suggested_next_tasks=[], escalation_needed=False)
            updates = {"result_packet": packet}
            if action == "consult_mission_plan":
                updates["plan_result"] = result.get("output")
            self.queue.transition(task_id, "COMPLETED", _claim_token=claim_token, **updates)
            # A completion event is a fact: it follows the durable state. If the process stops in between, the state is true and the event can be
            # rebuilt from it (task_lifecycle_reconciler); the reverse order announced a completion that might never have happened.
            self.ledger.append("TASK_COMPLETED", task_id, {"action": action})
            return self.queue.get(task_id)

        if action == "consult_mission_plan":
            return self._stop_plan_consult(task_id, start, result)

        # FAIL -> classificazione (TOOLING/ENVIRONMENT tipicamente, per un'azione
        # deterministica un "fallimento di logica del modello" non si applica)
        classification = retry_escalation.classify_failure(result["errors"])
        self.ledger.append("TASK_FAILED", task_id, {"action": action, "errors": result["errors"],
                          "classification": classification})
        target = retry_escalation.decide_escalation_target(classification, record["manifest"])
        # WF-05: an empty error list classifies as LOCAL_MODEL_CAPABILITY -> strong LOCAL retry, which re-enters _run_local: it must keep the claim and the gate
        return self._escalate(task_id, record, target, classification, result["errors"], claim_token=claim_token, effect_gate=effect_gate)

    def _stop_plan_consult(self, task_id, start, result):
        """A failed plan read stops. It does not escalate to a model."""
        errors = [str(item) for item in result.get("errors") or ["STOP"]]
        self.ledger.append("TASK_BLOCKED", task_id, {
            "action": "consult_mission_plan",
            "code": errors[0],
            "provenance": "local_deterministic",
            "premium_fallback": False,
        })
        packet = build_result_packet(
            task_id=task_id, executor="deterministic_worker", start_time=start,
            end_time=now_iso(), files_read=result.get("files_read") or [],
            files_changed=[], tools_or_commands=result.get("tools_or_commands") or [],
            artifacts_created=[], tests_ran=False, tests_passed=0, tests_failed=0,
            verifier_ran=True, verifier_passed=False, verifier_errors=errors,
            commit=None, push_status="NOT_APPLICABLE", decision="STOP",
            confidence="HIGH", limitations=["plan read stopped before completion"],
            unresolved_issues=errors, suggested_next_tasks=[], escalation_needed=False)
        self.queue.transition(task_id, "BLOCKED", result_packet=packet,
                              plan_result=result.get("output"))
        return self.queue.get(task_id)

    # ---- TIER 1/2 (locale via Ministral) ------------------------------
    def _assert_effect_allowed(self, task_id, claim_token, effect_gate):
        """COG-03 / C: the EFFECT (handler.apply / persisting a proposal) is published only if, at that very moment, the dispatch claim is still ours
        and the caller's admission (e.g. a service delegation that may have been revoked) still holds. Inference alone has no effect, so nothing is
        recorded here: the exception reaches the dispatcher's own fail-closed path. Distinct from the action and from the task completion."""
        try:
            self.queue.assert_claim(task_id, claim_token)
        except AssertionError:
            raise AssertionError("CLAIM_LOST_BEFORE_EFFECT")
        if effect_gate is not None:
            try:
                allowed = effect_gate() is True
            except Exception:
                allowed = False
            if not allowed:
                raise AssertionError("AUTHORIZATION_LOST_BEFORE_EFFECT")

    def _run_local(self, task_id, record, decision, _attempt=1, claim_token=None, effect_gate=None):
        handler = self.local_handlers.get(record["action"])
        if handler is None:
            self.ledger.append("TASK_FAILED", task_id,
                              {"reason": f"nessun LocalTaskHandler registrato per azione "
                                        f"'{record['action']}'"})
            return self._escalate(task_id, record, "MANUAL_REVIEW", "TOOLING",
                                 [f"handler mancante per {record['action']}"], claim_token=claim_token, effect_gate=effect_gate)

        # A granted coding proposal is applied from the stored patch. It must
        # not be bridged or sent to a model again.
        if (record.get("action") == "conversational_programming"
                and record.get("proposed_patch")
                and (record.get("approval_grant") or record.get("application_intent")
                     or record.get("application_recovery") == "BLOCKED")):
            return self.apply_approved_coding_proposal(task_id)

        # Floor and sector handlers stay on this process. The bridge stores
        # action_params and is only for the two mapped workstation actions.
        stays_here = bool(getattr(handler, "skip_model", False)
                          or getattr(handler, "require_inference_gateway", False))
        if self.local_bridge is not None and not stays_here:
            if self.local_bridge.dispatch(record, decision, handler):
                return self.queue.get(task_id)
            self.ledger.append("TASK_FAILED", task_id,
                              {"classification": "LOCAL_BRIDGE_OFFLINE",
                               "executor": decision.executor})
            target = retry_escalation.decide_escalation_target(
                "ENVIRONMENT", record["manifest"],
                already_tried_stronger_local=(decision.tier == "TIER2_LOCAL_STRONG"))
            return self._escalate(task_id, record, target, "LOCAL_BRIDGE_OFFLINE",
                                  ["authorized local bridge unavailable"], claim_token=claim_token, effect_gate=effect_gate)

        start = now_iso()
        # Opt-in for one offline executor. Handlers without this attribute
        # keep the Ollama call below. This is not a second router or queue.
        offline_executor = getattr(handler, "offline_executor", None)
        if getattr(handler, "skip_model", False):
            produced = handler.deterministic_response(record)
            call = {"success": isinstance(produced, str) and bool(produced),
                    "model": "deterministic",
                    "response_text": produced if isinstance(produced, str) else "",
                    "wall_seconds": 0.0,
                    "error": None if isinstance(produced, str) and produced else "deterministic output missing"}
            self.ledger.append("TOOL_USED", task_id, {"tool": "deterministic",
                              "model": call["model"], "wall_seconds": call.get("wall_seconds")})
        elif offline_executor is not None:
            if getattr(offline_executor, "wants_admission", False):
                # WF-05: an executor that opts in receives the admission DERIVED FROM THIS CLAIM and the effect gate (additive: legacy executors keep
                # the one-argument call). A denial blocks the task with a stable code; nothing is executed.
                from jarvis_v1.principal_admission import AdmissionDenied, admit_from_claim
                try:
                    call = offline_executor.execute(
                        record, admit=lambda kinds: admit_from_claim(self.queue, task_id, claim_token or "", kinds=kinds), effect_gate=effect_gate)
                except AdmissionDenied as exc:
                    self.ledger.append("TASK_BLOCKED", task_id, {"reason": "EXECUTOR_ADMISSION_DENIED", "code": exc.reason})
                    self.queue.transition(task_id, "BLOCKED", dispatch_last_error="EXECUTOR_ADMISSION_DENIED:" + exc.reason,
                                          _claim_token=claim_token)
                    return self.queue.get(task_id)
            else:
                call = offline_executor.execute(record)
            if not call.get("ledger_written"):
                self.ledger.append("TOOL_USED", task_id, {
                    "tool": call.get("tool_name") or "cursor_cli_offline", "task_id": task_id,
                    "outcome": call.get("outcome") or "unavailable",
                    "provenance": call.get("provenance") or "offline_fake"})
        else:
            retrieve = getattr(handler, "retrieve_with_admission", None)
            if retrieve is not None:
                # WF-04 / Mission 1: knowledge is read under an admission DERIVED FROM THIS CLAIM (principal_admission), never a declared
                # label. A denial blocks the task with a stable code; nothing is read.
                from jarvis_v1.principal_admission import AdmissionDenied, admit_from_claim
                from jarvis_v1.vault_context import SourceDenied
                try:
                    record = dict(record)
                    record["retrieved"] = retrieve(record, lambda kinds: admit_from_claim(self.queue, task_id, claim_token or "", kinds=kinds))
                except (AdmissionDenied, SourceDenied) as exc:
                    self.ledger.append("TASK_BLOCKED", task_id, {"reason": "KNOWLEDGE_ADMISSION_DENIED", "code": exc.reason})
                    self.queue.transition(task_id, "BLOCKED", dispatch_last_error="KNOWLEDGE_ADMISSION_DENIED:" + exc.reason,
                                          _claim_token=claim_token)
                    return self.queue.get(task_id)
            try:
                prompt = handler.build_prompt(record)
            except Exception as exc:
                if type(exc).__name__ != "SnapshotMismatch":
                    raise
                detail = str(exc)
                self.ledger.append("TASK_FAILED", task_id, {
                    "reason": "SNAPSHOT_MISMATCH", "detail": detail})
                self.queue.transition(task_id, "FAILED", dispatch_last_error=detail)
                return self.queue.get(task_id)
            configured_model = decision.agent["model_or_runtime"].split(" ")[0]
            model, model_error = ollama_worker.resolve_model(configured_model)
            if model_error:
                self.ledger.append("TASK_FAILED", task_id, {
                    "reason": "LOCAL_MODEL_OVERRIDE_REJECTED",
                    "configured_model": configured_model, "detail": model_error})
                self.queue.transition(task_id, "FAILED", dispatch_last_error=model_error)
                return self.queue.get(task_id)
            call_kwargs = {"model": model}
            # A named probe model must not unload the other residents of the daemon.
            if model != configured_model:
                call_kwargs["ensure_single_resident"] = False
            # Additive opt-in: legacy handlers and their test doubles retain the
            # exact two-argument call contract.
            wants_json = getattr(handler, "wants_json_mode", None)
            if callable(wants_json) and wants_json(record):
                call_kwargs["json_mode"] = True
            elif bool(getattr(handler, "json_mode", False)):
                call_kwargs["json_mode"] = True
            if getattr(handler, "model_timeout", None):
                call_kwargs["timeout"] = int(handler.model_timeout)
            use_gateway = (os.environ.get("NEXUS_ENV") == "LIVE"
                           and getattr(handler, "require_inference_gateway", False))
            if use_gateway:
                from jarvis_v1.inference_gateway_client import complete_json
                call = complete_json(prompt, timeout=call_kwargs.get("timeout", 20))
            else:
                call = ollama_worker.call_local_model(prompt, **call_kwargs)
            tool_name = "inference_gateway" if use_gateway else "ollama_local_model"
            self.ledger.append("TOOL_USED", task_id, {"tool": tool_name,
                              "model": call["model"], "wall_seconds": call.get("wall_seconds")})
        tool_label = call.get("tool_label") or ("ollama:" + str(call.get("model") or "local"))
        if not call["success"] and (resource_lease.is_denial(call.get("error")) or ollama_worker.is_admission_denial(call.get("error"))):
            return self._defer_for_resource(task_id, call["error"])

        if not call["success"]:
            errors = [call["error"]]
            classification = retry_escalation.classify_failure(errors)
        else:
            vr = handler.verify(record, call["response_text"])
            if vr.passed:
                self._assert_effect_allowed(task_id, claim_token, effect_gate)
                if record.get("action") == "research_extraction":
                    return self._finalize_research_extraction(record, vr, executor=decision.executor,
                                                               tool_label=tool_label)
                apply_result = handler.apply(record, vr)
                self.ledger.append("TEST_PASSED", task_id, {"handler": record["action"]})
                if apply_result.files_changed:
                    self.ledger.append("FILE_CHANGED", task_id,
                                      {"files": apply_result.files_changed})

                approval = record["manifest"]["approval_required"]
                accept_only = bool(apply_result.proposal_only) and not bool(apply_result.touches_real_repo_files)
                requeue_gate = bool(apply_result.touches_real_repo_files) and approval != "AUTO"
                if accept_only:
                    self.ledger.append("APPROVAL_REQUIRED", task_id,
                                      {"reason": "proposta interna senza modifica di file; "
                                                "approval_effect=ACCEPT_ONLY",
                                       "approval_effect": "ACCEPT_ONLY"})
                    packet = build_result_packet(
                        task_id=task_id, executor=decision.executor, start_time=start,
                        end_time=now_iso(), files_read=[], files_changed=[],
                        tools_or_commands=[tool_label],
                        artifacts_created=apply_result.artifacts_created,
                        tests_ran=True, tests_passed=1, tests_failed=0, verifier_ran=True,
                        verifier_passed=True, verifier_errors=[], commit=None,
                        push_status="NOT_APPLICABLE", decision="PROPOSAL_AWAITING_APPROVAL",
                        confidence="MEDIUM",
                        limitations=["proposta interna persistita; nessuna patch e nessuna "
                                     "azione esterna"],
                        unresolved_issues=[],
                        suggested_next_tasks=["approvare o rifiutare la proposta senza eseguirla"],
                        escalation_needed=False)
                    self.queue.transition(task_id, "WAITING_APPROVAL", result_packet=packet,
                                         approval_effect="ACCEPT_ONLY")
                    if hasattr(handler, "record_committed_steps"):
                        handler.record_committed_steps(task_id)
                    return self.queue.get(task_id)
                if requeue_gate:
                    self.ledger.append("APPROVAL_REQUIRED", task_id,
                                      {"reason": "il worker locale ha prodotto/verificato una "
                                                "patch per un file reale del repository - "
                                                f"approval_required={approval}, non AUTO",
                                       "approval_effect": "REQUEUE"})
                    packet = build_result_packet(
                        task_id=task_id, executor=decision.executor, start_time=start,
                        end_time=now_iso(), files_read=[], files_changed=[],
                        tools_or_commands=[tool_label],
                        artifacts_created=apply_result.artifacts_created,
                        tests_ran=True, tests_passed=1, tests_failed=0, verifier_ran=True,
                        verifier_passed=True, verifier_errors=[], commit=None,
                        push_status="NOT_APPLICABLE", decision="PATCH_READY_AWAITING_APPROVAL",
                        confidence="MEDIUM", limitations=["patch verificata solo in sandbox, "
                                                          "non applicata al file reale - "
                                                          "in attesa di approvazione"],
                        unresolved_issues=[], suggested_next_tasks=["approvare/applicare la "
                                                                   "patch proposta"],
                        escalation_needed=False)
                    # Kept on the record, not only referenced by path, so a
                    # later human REJECT can hand the real content to a
                    # specialist reviewer without re-deriving it (see
                    # core/context_packet.py:build_review_packet).
                    proposed_patch = _stored_proposal(
                        vr.parsed_output, vr.parsed_output.get("test_results", []))
                    self.queue.transition(task_id, "WAITING_APPROVAL", result_packet=packet,
                                         proposed_patch=proposed_patch,
                                         approval_effect="REQUEUE")
                    return self.queue.get(task_id)

                self.ledger.append("TASK_COMPLETED", task_id, {"handler": record["action"]})
                confidence, signals = compute_confidence(
                    verifier_ran=True, verifier_passed=True, tests_ran=False, tests_passed=0,
                    tests_failed=0, expected_artifacts=record["manifest"]["expected_artifacts"],
                    artifacts_created=apply_result.artifacts_created, schema_valid=True,
                    provenance_ok=True, contradicts_canonical=False)
                packet = build_result_packet(
                    task_id=task_id, executor=decision.executor, start_time=start,
                    end_time=now_iso(), files_read=[], files_changed=apply_result.files_changed,
                    tools_or_commands=[tool_label],
                    artifacts_created=apply_result.artifacts_created, tests_ran=False,
                    tests_passed=0, tests_failed=0, verifier_ran=True, verifier_passed=True,
                    verifier_errors=[], commit=None, push_status="NOT_APPLICABLE",
                    decision="COMPLETED", confidence=confidence, limitations=[],
                    unresolved_issues=[], suggested_next_tasks=[], escalation_needed=False)
                self.queue.transition(task_id, "COMPLETED", result_packet=packet, _claim_token=claim_token)
                return self.queue.get(task_id)

            errors = vr.errors
            self.ledger.append("TEST_FAILED", task_id, {"handler": record["action"],
                              "errors": errors})
            classification = retry_escalation.classify_failure(
                errors, is_logic_error_not_crash=vr.is_logic_error)

        if getattr(handler, "fail_closed_without_premium", False):
            self.ledger.append("TASK_FAILED", task_id, {
                "classification": classification,
                "errors": [str(item)[:300] for item in errors]})
            self.queue.transition(task_id, "BLOCKED",
                                 dispatch_last_error=str(errors[0])[:500] if errors else classification)
            return self.queue.get(task_id)

        if (getattr(handler, "retry_on_stronger_local", False) and
                decision.tier == "TIER1_LOCAL_CHEAP"):
            self.ledger.append("RETRY_STARTED", task_id,
                              {"attempt": _attempt + 1,
                               "classification": classification,
                               "escalation": "LOCAL_FAST->LOCAL_STRONG"})
            self.queue.transition(task_id, "RUNNING", retry_count=_attempt)
            target = retry_escalation.decide_escalation_target(
                "LOCAL_MODEL_CAPABILITY", record["manifest"],
                already_tried_stronger_local=False)
            return self._escalate(task_id, self.queue.get(task_id), target,
                                  classification, errors, claim_token=claim_token, effect_gate=effect_gate)

        if (not getattr(handler, "retry_on_stronger_local", False) and
                _attempt <= retry_escalation.RETRY_MAX_ATTEMPTS):
            self.ledger.append("RETRY_STARTED", task_id, {"attempt": _attempt + 1,
                              "classification": classification})
            self.queue.transition(task_id, "RUNNING", retry_count=_attempt)
            return self._run_local(task_id, self.queue.get(task_id), decision, _attempt=_attempt + 1,
                                   claim_token=claim_token, effect_gate=effect_gate)

        self.ledger.append("TASK_FAILED", task_id, {"classification": classification})
        target = retry_escalation.decide_escalation_target(
            classification, record["manifest"],
            already_tried_stronger_local=(decision.tier == "TIER2_LOCAL_STRONG"))
        return self._escalate(task_id, record, target, classification, errors, claim_token=claim_token, effect_gate=effect_gate)

    def _wait_deadline(self, task_id):
        """TC-08 M4: the absolute deadline that ALREADY exists for the mission this task belongs to (its own multi-stage plan, else its parent's), as the
        `until` of the wait. No deadline anywhere (or an unparsable one) -> None: the wait stays unbounded exactly as before; nothing is invented here."""
        from core.blocked_policy import NonBlockingPolicy
        try:
            record = self.queue.get(task_id)
            candidates = [record]
            parent_id = (record.get("action_params") or {}).get("parent_task_id")
            if parent_id:
                candidates.append(self.queue.get(parent_id))
        except KeyError:
            return None
        for candidate in candidates:
            at = ((candidate or {}).get("multi_stage_execution") or {}).get("task_absolute_deadline_at")
            if at:
                try:
                    return NonBlockingPolicy.until_from_iso(at)
                except (ValueError, TypeError):
                    return None
        return None

    def _defer_for_resource(self, task_id, error):
        """COG-03 / B: a resource-lease denial is a WAIT, not a model failure. No retry, no escalation (a premium call would not free the
        resource), no TASK_FAILED. The task is parked with the existing NonBlockingPolicy; its resume probe is the canonical lease, and
        the dispatcher's policy.evaluate() returns it to QUEUED only when the lease allows a model load again. Never raises."""
        from core.blocked_policy import NonBlockingPolicy, RESOURCE_MODEL_LOAD
        result = NonBlockingPolicy(self.queue, self.ledger).block(task_id, "RESOURCE", [RESOURCE_MODEL_LOAD], detail=error,
                                                                  until=self._wait_deadline(task_id))        # TC-08 M4: the EXISTING absolute deadline, if any
        if result.get("status") not in ("BLOCKED", "UNCHANGED"):
            self.queue.transition(task_id, "BLOCKED", dispatch_last_error=str(error)[:500])
        return self.queue.get(task_id)

    def _finalize_research_extraction(self, record, verified, *, executor, tool_label, receipt=None):
        """Shared local/bridge return gate for source-bound proposals only."""
        task_id = record["task_id"]
        packet = build_result_packet(
            task_id=task_id, executor=executor, start_time=record.get("started_at") or now_iso(),
            end_time=now_iso(), files_read=[], files_changed=[], tools_or_commands=[tool_label],
            artifacts_created=[], tests_ran=False, tests_passed=0, tests_failed=0,
            verifier_ran=True, verifier_passed=True, verifier_errors=[], commit=None,
            push_status="NOT_APPLICABLE", decision="PROPOSAL_AWAITING_APPROVAL",
            confidence="UNKNOWN", limitations=["Exact source quotes only; provenance and relevance not certified."],
            unresolved_issues=["Independent review required."], suggested_next_tasks=[],
            escalation_needed=False)
        saved = self.queue.finalize_research_extraction(task_id, expected_record=record,
                    packet=packet, extraction=verified.parsed_output, receipt=receipt)      # TC-07: the receipt is written by this very queue write
        # Finalization is durable above; append_once keeps a repeated or reconciled attempt to exactly one event.
        payload, kwargs = self._research_required_event(saved)
        self.ledger.append_once("APPROVAL_REQUIRED", task_id, payload, **kwargs)
        return saved

    def accept_local_bridge_result(self, task_id, *, executor, response_text,
                                   verification, bridge_id, receipt=None):
        """Validate a bounded client receipt and finalize it through the usual gate."""
        record = self.queue.get(task_id)
        if record["state"] != "WAITING_PROVIDER":
            raise AssertionError("local bridge result requires WAITING_PROVIDER")
        handler = self.local_handlers.get(record.get("action"))
        if handler is None:
            raise AssertionError("local bridge handler unavailable")
        if hasattr(handler, "verify_bridge_submission"):
            verified = handler.verify_bridge_submission(record, response_text, verification)
        else:
            if not isinstance(verification, dict) or verification.get("passed") is not True:
                raise AssertionError("local bridge verifier receipt rejected")
            verified = handler.verify(record, response_text)
        if not verified.passed:
            raise AssertionError("local bridge verifier receipt rejected: " +
                                 "; ".join(verified.errors))
        parsed = verified.parsed_output
        if record.get("action") == "research_extraction":
            return self._finalize_research_extraction(record, verified, executor=executor,
                                                       tool_label="local_agent_bridge_v1", receipt=receipt)
        if not hasattr(handler, "verify_bridge_submission"):
            apply_result = handler.apply(record, verified)
            if apply_result.touches_real_repo_files:
                raise AssertionError("generic bridge result cannot mutate repository files")
            packet = build_result_packet(
                task_id=task_id, executor=executor,
                start_time=record.get("started_at") or now_iso(), end_time=now_iso(),
                files_read=[], files_changed=[],
                tools_or_commands=["local_agent_bridge_v1", "ollama:" +
                                   str(verification.get("model") or "local")],
                artifacts_created=apply_result.artifacts_created, tests_ran=True,
                tests_passed=1, tests_failed=0, verifier_ran=True, verifier_passed=True,
                verifier_errors=[], commit=None, push_status="NOT_APPLICABLE",
                decision="COMPLETED", confidence="MEDIUM", limitations=[],
                unresolved_issues=[], suggested_next_tasks=[], escalation_needed=False)
            self.queue.transition(task_id, "COMPLETED", result_packet=packet,
                                  local_bridge={"status": "COMPLETED", "bridge_id": bridge_id,
                                                "verification": "PASSED"},
                                  **self._receipt_fields(receipt, "COMPLETED"))
            event_type, payload, key = self._bridge_result_event("COMPLETED", record, bridge_id, (receipt or {}).get("result_id"))
            self.ledger.append_once(event_type, task_id, payload, actor="local_agent_bridge_v1", dedupe_key=key)
            return self.queue.get(task_id)
        tests = parsed.get("test_results") or []
        artifacts = [f"local-bridge://{bridge_id}/{task_id}"] + [
            item["path"] for item in parsed["changes"]]
        packet = build_result_packet(
            task_id=task_id, executor=executor, start_time=record.get("started_at") or now_iso(),
            end_time=now_iso(), files_read=[], files_changed=[],
            tools_or_commands=["local_agent_bridge_v1", "ollama:" +
                               str(verification.get("model") or "local")],
            artifacts_created=artifacts, tests_ran=bool(tests),
            tests_passed=sum(1 for item in tests if item.get("returncode") == 0),
            tests_failed=sum(1 for item in tests if item.get("returncode") != 0),
            verifier_ran=True, verifier_passed=True, verifier_errors=[], commit=None,
            push_status="NOT_PUSHED", decision="PATCH_READY_AWAITING_APPROVAL",
            confidence="MEDIUM", limitations=["patch verified in isolated local bridge workspace; "
                                               "not applied to canonical repository"],
            unresolved_issues=[], suggested_next_tasks=["review and approve the proposed patch"],
            escalation_needed=False)
        # Kept on the record, not only referenced by the local-bridge:// path,
        # so a later human REJECT can hand the real content to a specialist
        # reviewer (see core/context_packet.py:build_review_packet).
        proposed_patch = _stored_proposal(parsed, tests)
        self.queue.transition(task_id, "WAITING_APPROVAL", result_packet=packet,
                              local_bridge={"status": "COMPLETED", "bridge_id": bridge_id,
                                            "verification": "PASSED"},
                              proposed_patch=proposed_patch,
                              approval_effect="REQUEUE",
                              **self._receipt_fields(receipt, "WAITING_APPROVAL"))
        event_type, payload, key = self._bridge_result_event("WAITING_APPROVAL", record, bridge_id, (receipt or {}).get("result_id"))
        self.ledger.append_once(event_type, task_id, payload, actor="local_agent_bridge_v1", dedupe_key=key)
        return self.queue.get(task_id)

    # ---- TC-06: the bridge result receipt lives in the SAME queue transition as the applied state ------------------------------------------------
    @staticmethod
    def _receipt_fields(receipt, applied_state):
        """The exact bridge receipt (task, claim, attempt, bridge, identity scheme, task digest, result id/digest; no secret) is written by the very
        transition that applies the result: one store, one write. No receipt (legacy caller) -> nothing is added and nothing can later be proven."""
        if not receipt:
            return {}
        return {"bridge_receipt": dict(receipt, applied_state=applied_state)}

    @staticmethod
    def _bridge_result_event(applied_state, record, bridge_id, result_id=None):
        """ONE definition of the task-level event for an applied bridge result, shared by the write and by its repair, so they cannot diverge.
        TC-07: the key carries the result id, so two LEGITIMATE results of the same task from the same bridge (a REQUEUE after a reject) never
        share a key and the second event is never swallowed. Without a receipt (legacy caller) the old key is kept."""
        task_id = record["task_id"]
        suffix = (":" + str(result_id)) if result_id else ""
        if applied_state == "COMPLETED":
            return ("TASK_COMPLETED", {"handler": record["action"], "bridge_id": bridge_id}, "TASK_COMPLETED:%s:%s%s" % (task_id, bridge_id, suffix))
        return ("APPROVAL_REQUIRED", {"reason": "local bridge produced a bounded verified repository patch", "bridge_id": bridge_id},
                "APPROVAL_REQUIRED:%s:%s%s" % (task_id, bridge_id, suffix))

    @staticmethod
    def _research_required_event(saved):
        """ONE definition of the research_extraction approval event (ACCEPT_ONLY, no execution authority), shared by the write and its repair."""
        from core.review_receipt import proposal_fingerprint, required_event_key, legacy_required_match
        task_id, source_sha = saved["task_id"], saved["action_params"]["source_sha256"]
        return ({"approval_effect": "ACCEPT_ONLY", "source_sha256": source_sha, "execution_authorized": False},
                {"dedupe_key": required_event_key(task_id, proposal_fingerprint(saved)), "legacy_match": legacy_required_match(task_id, source_sha)})

    def repair_local_bridge_events(self, task_id):
        """The queue transition and the ledger event are two stores. If a crash left the transition (with its receipt) without the event, write it
        once (same dedupe key as the original, so never twice). Uses the state the receipt recorded, not the task's current state. False when the
        record carries no receipt (nothing to prove, nothing written)."""
        record = self.queue.get(task_id)
        receipt = record.get("bridge_receipt")
        if not isinstance(receipt, dict) or receipt.get("applied_state") not in ("COMPLETED", "WAITING_APPROVAL") or not receipt.get("bridge_id"):
            return False
        if record.get("action") == "research_extraction":
            if receipt["applied_state"] != "WAITING_APPROVAL" or not (record.get("action_params") or {}).get("source_sha256"):
                return False
            payload, kwargs = self._research_required_event(record)
            self.ledger.append_once("APPROVAL_REQUIRED", task_id, payload, **kwargs)
            return True
        event_type, payload, key = self._bridge_result_event(receipt["applied_state"], record, receipt["bridge_id"], receipt.get("result_id"))
        self.ledger.append_once(event_type, task_id, payload, actor="local_agent_bridge_v1", dedupe_key=key)
        return True

    def _apply_lock(self, task_id):
        with self._apply_guard:
            lock = self._apply_locks.get(task_id)
            if lock is None:
                lock = threading.Lock()
                self._apply_locks[task_id] = lock
            return lock

    def apply_approved_coding_proposal(self, task_id):
        """Apply one stored coding proposal. The lock covers one process only."""
        with self._apply_lock(task_id):
            record = self.queue.get(task_id)
            if record.get("state") == "COMPLETED" and record.get("application_receipt"):
                return record
            if record.get("application_recovery") == "BLOCKED":
                return self._stop_blocked_application(task_id, record)
            if (record.get("application_intent") and record.get("state") in {"WAITING_APPROVAL", "RUNNING"}
                    and record.get("application_phase") in {"INTENT_PERSISTED", "WRITTEN_UNFINALIZED"}):
                return self._reconcile_application_locked(task_id, record)
            return self._apply_fresh_locked(task_id, record)

    def _stop_blocked_application(self, task_id, record):
        if record.get("state") == "RUNNING":
            self._fail_application(task_id, record, record.get("dispatch_last_error") or "application blocked",
                                   record.get("application_residuals") or [],
                                   "ambiguous application is not retried", verified_rollback=False)
        return self.queue.get(task_id)

    def _apply_fresh_locked(self, task_id, record):
        if record.get("action") != "conversational_programming":
            raise AssertionError("coding continuation is limited to conversational_programming")
        handler = self.local_handlers.get(record["action"])
        if record.get("state") not in {"WAITING_APPROVAL", "RUNNING"}:
            return record
        if handler is None or not hasattr(handler, "apply_verified_proposal"):
            self.queue.annotate(task_id, dispatch_last_error="coding continuation unavailable")
            return self.queue.get(task_id)

        def persist_intent(intent):
            self.queue.annotate(task_id, application_intent=intent, application_phase="INTENT_PERSISTED",
                                application_recovery=None)
            try:
                self.ledger.append("TOOL_USED", task_id, {
                    "tool": "approval_continuation_intent",
                    "binding_schema": intent.get("binding_schema"),
                    "binding_sha256": intent.get("binding_sha256"),
                    "paths": [item["path"] for item in intent.get("files", [])]})
            except OSError:
                pass

        record = self.queue.get(task_id)
        outcome = handler.apply_verified_proposal(record, before_write=persist_intent)
        return self._finish_application(task_id, outcome)

    def _reconcile_application_locked(self, task_id, record):
        handler = self.local_handlers.get(record["action"])
        if handler is None or not hasattr(handler, "observe_application"):
            self.queue.annotate(task_id, application_recovery="BLOCKED",
                                dispatch_last_error="coding continuation unavailable")
            return self.queue.get(task_id)
        observations = handler.observe_application(record)
        self.queue.annotate(task_id, application_observations=observations)
        residuals = {item["residual"] for item in observations}
        if residuals == {"PROPOSAL"}:
            verified = handler.verify_observed_proposal(record)
            if verified.get("ok"):
                return self._finish_application(task_id, verified)
            self._fail_application(task_id, record, verified.get("reason") or "verification failed",
                                   observations, "observed proposal failed verification",
                                   verified_rollback=False)
            return self.queue.get(task_id)
        if residuals == {"BASELINE"}:
            return self._apply_fresh_locked(task_id, self.queue.get(task_id))
        self._fail_application(task_id, record, "application residual is ambiguous",
                               observations, "no automatic retry", verified_rollback=False)
        return self.queue.get(task_id)

    def _finish_application(self, task_id, outcome):
        record = self.queue.get(task_id)
        if not outcome["ok"]:
            reason = outcome["reason"]
            verified_rollback = outcome.get("rollback_verified")
            residuals = outcome.get("files") or []
            try:
                self.ledger.append("APPROVAL_DENIED", task_id, {
                    "reason": reason, "reason_class": outcome["reason_class"],
                    "rollback_verified": verified_rollback})
            except OSError:
                pass
            if outcome["reason_class"] == "before_write" and record["state"] != "RUNNING":
                self.queue.annotate(task_id, approval_grant=None, dispatch_last_error=reason)
                return self.queue.get(task_id)
            limitation = ("application rolled back" if verified_rollback is True
                          else "rollback not verified")
            self._fail_application(task_id, record, reason, residuals, limitation,
                                   verified_rollback=verified_rollback)
            return self.queue.get(task_id)
        self.queue.annotate(task_id, application_phase="WRITTEN_UNFINALIZED")
        try:
            files = outcome["files"]
            tests = outcome["tests"]
            passed = sum(1 for item in tests if item.get("returncode") == 0)
            packet = build_result_packet(
                task_id=task_id, executor=record.get("executor") or "LOCAL_STRONG_MINISTRAL3B",
                start_time=record.get("started_at") or now_iso(), end_time=now_iso(),
                files_read=[], files_changed=files, tools_or_commands=["approval_continuation"],
                artifacts_created=files, tests_ran=bool(tests), tests_passed=passed, tests_failed=0,
                verifier_ran=True, verifier_passed=True, verifier_errors=[], commit=None,
                push_status="NOT_APPLICABLE", decision="COMPLETED", confidence="MEDIUM",
                limitations=[], unresolved_issues=[], suggested_next_tasks=[],
                escalation_needed=False)
            self.ledger.append("FILE_CHANGED", task_id, {"files": files})
            self.ledger.append("TEST_PASSED", task_id, {"handler": record["action"]})
            self.ledger.append("TASK_COMPLETED", task_id, {"handler": record["action"],
                              "continuation": "verified_proposal"})
            self.queue.transition(task_id, "COMPLETED", result_packet=packet,
                                  application_receipt=outcome["receipt"], approval_grant=None,
                                  application_phase="FINALIZED", application_recovery=None)
        except OSError as exc:
            self.queue.annotate(task_id, application_phase="WRITTEN_UNFINALIZED",
                                dispatch_last_error=str(exc))
        return self.queue.get(task_id)

    def _fail_application(self, task_id, record, reason, residuals, limitation, *, verified_rollback):
        issues = [reason]
        for item in residuals:
            issues.append(f"{item.get('path')} {item.get('residual')} {item.get('observed_sha256')}")
        packet = build_result_packet(
            task_id=task_id, executor=record.get("executor") or "LOCAL_STRONG_MINISTRAL3B",
            start_time=record.get("started_at") or now_iso(), end_time=now_iso(),
            files_read=[], files_changed=[], tools_or_commands=["approval_continuation"],
            artifacts_created=[], tests_ran=True, tests_passed=0, tests_failed=1,
            verifier_ran=True, verifier_passed=False, verifier_errors=[reason],
            commit=None, push_status="NOT_APPLICABLE", decision="FAILED",
            confidence="LOW", limitations=[limitation], unresolved_issues=issues,
            suggested_next_tasks=[], escalation_needed=False)
        recovery = "ROLLED_BACK" if verified_rollback is True else "BLOCKED"
        phase = "ROLLED_BACK" if verified_rollback is True else "ROLLBACK_UNVERIFIED"
        try:
            self.ledger.append("TASK_FAILED", task_id, {
                "reason": reason, "rollback_verified": verified_rollback is True})
        except OSError:
            pass
        if record.get("state") in {"WAITING_APPROVAL", "RUNNING"}:
            self.queue.transition(task_id, "FAILED", result_packet=packet, approval_grant=None,
                                  dispatch_last_error=reason, application_residuals=residuals,
                                  rollback_verified=verified_rollback is True,
                                  application_recovery=recovery, application_phase=phase)

    def fail_local_bridge_task(self, task_id, failure_class):
        record = self.queue.get(task_id)
        if record["state"] != "WAITING_PROVIDER":
            return record
        packet = build_result_packet(
            task_id=task_id, executor=record.get("executor") or "local_agent_bridge_v1",
            start_time=record.get("started_at") or now_iso(), end_time=now_iso(),
            files_read=[], files_changed=[], tools_or_commands=["local_agent_bridge_v1"],
            artifacts_created=[], tests_ran=False, tests_passed=0, tests_failed=0,
            verifier_ran=False, verifier_passed=False, verifier_errors=[failure_class],
            commit=None, push_status="NOT_APPLICABLE", decision="ESCALATION_REQUIRED",
            confidence="UNKNOWN", limitations=["local bridge exhausted its bounded retry"],
            unresolved_issues=[failure_class], suggested_next_tasks=["manual review"],
            escalation_needed=True, escalation_reason=failure_class,
            escalation_target_tier="MANUAL_REVIEW")
        self.queue.transition(task_id, "ESCALATION_REQUIRED", result_packet=packet,
                              escalation={"target": "MANUAL_REVIEW",
                                          "classification": failure_class},
                              dispatch_last_error=failure_class)
        self.ledger.append("ESCALATION_REQUIRED", task_id,
                           {"target": "MANUAL_REVIEW", "classification": failure_class})
        return self.queue.get(task_id)

    ORPHANED_RUNNING_AFTER_RESTART = "ORPHANED_RUNNING_AFTER_RESTART"

    def resume_orphaned_task(self, task_id, *, requested_by=None):
        """SAFE_ORPHANED_TASK_RESUME_V1: an explicit, auditable, human-
        triggered resume for a task recover_orphaned_running() fail-closed
        parked into BLOCKED after a process restart - never an automatic
        global resume at boot (that stays exactly as conservative as before),
        and never a free-form write into the queue store. Every precondition
        below must hold or this fails closed with no state change at all -
        same discipline as every other guard in this module (AssertionError,
        no silent partial effect)."""
        from .startup_reconcile import observe
        self.last_reconciliation = observe(self.queue, self.ledger, "resume")
        record = self.queue.get(task_id)
        if record["state"] != "BLOCKED":
            raise AssertionError(f"resume requires BLOCKED, got {record['state']}")
        recovery = record.get("recovery") or {}
        if recovery.get("classification") != self.ORPHANED_RUNNING_AFTER_RESTART:
            raise AssertionError("resume only applies to ORPHANED_RUNNING_AFTER_RESTART, "
                                 f"got {recovery.get('classification')!r}")
        if record.get("dispatch_claim"):
            raise AssertionError("resume refused: an active dispatch claim still exists")
        if self.local_bridge is not None:
            job_status = self.local_bridge.job_status(task_id)
            if job_status in self.local_bridge.ACTIVE_JOB_STATES:
                raise AssertionError(f"resume refused: bridge job is still {job_status}")
        if self._workflow_steps_without_packet(record):
            raise AssertionError(
                "resume refused: workflow steps are recorded without a durable approval packet")
        self.ledger.append("TASK_RECOVERY_REQUESTED", task_id,
            {"previous_cause": recovery.get("classification"),
             "previous_recovered_at": recovery.get("recovered_at"),
             "requested_by": requested_by or "unknown"}, actor="orphan_recovery_v1")
        # Only the operational fields that caused BLOCKED are cleared - retry
        # count, escalation, proposed_patch, action_params (rework
        # instructions included) and every other lineage field are untouched.
        # The Ledger already holds TASK_ORPHANED/TASK_BLOCKED forever
        # (append-only) - clearing `recovery` here loses nothing, it only
        # stops a resolved cause from looking like a live one.
        # A crash before approval_effect and the result packet are persisted
        # is not exactly-once. The record still looks like an ordinary RUNNING
        # task, so this explicit resume returns it to QUEUED. Once both fields
        # are stored, resume restores WAITING_APPROVAL and the dispatcher
        # cannot claim the task.
        if record.get("approval_effect") == "ACCEPT_ONLY" and record.get("result_packet"):
            self.queue.transition(task_id, "WAITING_APPROVAL", dispatch_last_error=None, recovery=None)
            self.ledger.append("TASK_RESUMED", task_id,
                {"previous_cause": self.ORPHANED_RUNNING_AFTER_RESTART,
                 "requested_by": requested_by or "unknown",
                 "restored_state": "WAITING_APPROVAL",
                 "approval_effect": "ACCEPT_ONLY"}, actor="orphan_recovery_v1")
            return self.queue.get(task_id)
        self.queue.transition(task_id, "QUEUED", dispatch_last_error=None, recovery=None)
        self.ledger.append("TASK_RESUMED", task_id,
            {"previous_cause": self.ORPHANED_RUNNING_AFTER_RESTART,
             "requested_by": requested_by or "unknown"}, actor="orphan_recovery_v1")
        # Deliberately NOT executing the handler/bridge directly here - the
        # task goes back through QUEUED exactly like any other task, so the
        # normal DurableQueueDispatcher claims and routes it (same Router,
        # same policy, same dispatch() idempotency guard already covered by
        # LOCAL_BRIDGE_REWORK_REDISPATCH_FIX_V1).
        return self.queue.get(task_id)

    def _workflow_steps_without_packet(self, record):
        """Steps written before the approval packet must not be run again."""
        if record.get("approval_effect") == "ACCEPT_ONLY" and record.get("result_packet"):
            return False
        task_id = record["task_id"]
        for event in self.ledger.read_for_task(task_id):
            payload = event.get("payload") or {}
            if (event.get("event_type") in {"STEP_COMPLETED", "TASK_WAITING_APPROVAL"}
                    and str(payload.get("workflow_id") or "").startswith("jarvis.")):
                return True
        return False

    # ---- Escalation ----------------------------------------------------
    def _escalate(self, task_id, record, target, classification, errors, claim_token=None, effect_gate=None):
        current = self.queue.get(task_id)
        if current["state"] == "ESCALATION_REQUIRED":
            return current
        record = current
        if target == "TIER2_LOCAL_STRONG_RETRY":
            strong_agent = next(a for a in capability_module.load_registry()["agents"]
                               if a["agent_id"] == "LOCAL_STRONG_MINISTRAL3B")
            from core.router import RouteDecision
            decision = RouteDecision("TIER2_LOCAL_STRONG", executor=strong_agent["agent_id"],
                                    agent=strong_agent, reason="escalation locale FAST->STRONG")
            self.queue.transition(task_id, "RUNNING", executor=strong_agent["agent_id"], _claim_token=claim_token)
            self.ledger.append("RETRY_STARTED", task_id, {"escalation": "LOCAL_FAST->LOCAL_STRONG"})
            # WF-04: the escalated attempt keeps the claim and the effect gate of the run that escalated (it used to drop both)
            return self._run_local(task_id, self.queue.get(task_id), decision, _attempt=1, claim_token=claim_token, effect_gate=effect_gate)

        if target == "APPROVAL_REQUIRED":
            self.ledger.append("APPROVAL_REQUIRED", task_id, {"classification": classification})
            self.queue.transition(task_id, "WAITING_APPROVAL")
            return self.queue.get(task_id)

        self.ledger.append("ESCALATION_REQUIRED", task_id, {"target": target,
                          "classification": classification, "errors": [str(e) for e in errors]})
        context_packet = build_from_task_record(record, [{"executor": record.get("executor"),
                                                          "errors": errors,
                                                          "summary": classification}],
                                                classification, target)
        packet = build_result_packet(
            task_id=task_id, executor=record.get("executor") or "unknown", start_time=now_iso(),
            end_time=now_iso(), files_read=[], files_changed=[], tools_or_commands=[],
            artifacts_created=[], tests_ran=False, tests_passed=0, tests_failed=0,
            verifier_ran=False, verifier_passed=False, verifier_errors=[str(e) for e in errors],
            commit=None, push_status="NOT_APPLICABLE", decision="ESCALATION_REQUIRED",
            confidence="UNKNOWN", limitations=[], unresolved_issues=[str(e) for e in errors],
            suggested_next_tasks=[f"assegnare a {target}"], escalation_needed=True,
            escalation_reason=classification, escalation_target_tier=target)
        self.queue.transition(task_id, "ESCALATION_REQUIRED", result_packet=packet,
                             escalation={"target": target, "classification": classification,
                                       "context_packet": context_packet})
        return self.queue.get(task_id)
