"""First Engineering department pilot over the existing mission runner.

The department does not own a queue, a ledger, or an approval store. One
explicit authorization of steps A, B, and C lets the existing runner advance
them. A new objective is never authorized from inside the department.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

from jarvis_v1.capability_graph import PLAN_PROVIDER_ID, build_capability_graph
from jarvis_v1.capability_match import match_request
from jarvis_v1.ministral_task_compiler import encode_bounded_output
from jarvis_v1.mission_planner import (
    PLAN_STATE, REQUIRED_IDS, consult_plan, production_plan_sources)
from jarvis_v1.mission_sequence_runner import MissionSequenceRunner
from jarvis_v1.service import engineering_operator_trusted
from jarvis_v1.trading_action_gate import broker_effect_reason
from jarvis_v1.cursor_cli_adapter import privileged_external_agent_request

DEPARTMENT_ID = "system_development"
MISSION_ID = "engineering-v100-department-pilot"
ACTION = "engineering_department_pilot"
BUDGET_LIMIT = 3
AUTHORIZED_STEPS = frozenset({"A", "B", "C"})
WORK_NAME = "department_work.json"
REPORT_JSON = "department_report.json"
REPORT_MD = "department_report.md"
MASTERPLAN_DEPARTMENTS = (
    "Trading",
    "Revenue",
    "AI Fashion Agency",
    "Social / Content",
    "System & Development",
    "Finance & Cost",
    "Jarvis & Automation",
)
STEPS = (
    {"key": "A", "role": "inventory", "depends_on": (),
     "objective": "Recupero del piano NEW-01..NEW-14 dalle fonti già autorizzate."},
    {"key": "B", "role": "verification", "depends_on": ("A",),
     "objective": "Controllo di digest, provenienza e coerenza del piano recuperato."},
    {"key": "C", "role": "report", "depends_on": ("B",),
     "objective": "Rapporto finale del reparto sulle evidenze realmente prodotte."},
)


def control_plane_slot_ids() -> tuple[str, ...]:
    from company_control_plane import DEPARTMENT_SLOTS
    return tuple(slot[0] for slot in DEPARTMENT_SLOTS)


def department_contract() -> dict:
    slots = control_plane_slot_ids()
    return {
        "schema": "nexus-department-contract-v1",
        "department_id": DEPARTMENT_ID,
        "objective": "Verificare lo stato documentale delle 14 proposte NEW con le fonti già autorizzate.",
        "responsibilities": ["inventory", "verification", "reporting"],
        "capabilities_allowed": ["mission_plan_consult"],
        "budget": {"executions": BUDGET_LIMIT, "premium": 0, "numeric": "UNKNOWN"},
        "permissions": {
            "tools": ["read_file"],
            "terminal": False,
            "mt5": False,
            "shell": False,
            "install": False,
            "premium": False,
            "trading": False,
            "code_change": False,
        },
        "backlog": [MISSION_ID],
        "progress_states": ["REJECTED", "WAITING_APPROVAL", "BUDGET_EXHAUSTED", "COMPLETED", "BLOCKED"],
        "quality_gate": ["digest_match", "proposal_set", "verifier"],
        "recovery": "same state file and same queue; a finished mission is not executed again",
        "provenance": "deterministic_readonly",
        "escalation": "stop without a premium fallback and without a new objective",
        "mission_permission_ceiling": "steps explicitly authorized for this mission",
        "subagent_privilege": "no permission beyond the department or the mission",
        "authoritative_queue": "existing",
        "control_plane_slots": slots,
        "listed_in_control_plane_slots": DEPARTMENT_ID in slots,
        "masterplan_v4": {
            "commit": "67a64e9cace9c7b0d8f67b6ba4e8dd555f9aef95",
            "departments": list(MASTERPLAN_DEPARTMENTS),
            "matching_name": "System & Development",
        },
    }


class DepartmentPilotHandler(LocalTaskHandler):
    """Local handler. offline_executor keeps a model out of this path."""

    def __init__(self, *, allowed_root: Path, sources, ledger):
        self.allowed_root = Path(allowed_root)
        self.plan_root = self.allowed_root / "plan_copy"
        self.sources = sources
        self.ledger = ledger
        self.executions: list[dict] = []

    @property
    def offline_executor(self):
        return self

    def execute(self, record: dict) -> dict:
        params = record.get("action_params") or {}
        role = params.get("role") or "unknown"
        if params.get("sequence_id") != MISSION_ID or role not in {"inventory", "verification", "report"}:
            self._remember(record, role, "fail")
            return self._fail("department step is not the authorized mission")
        if "approval" in params or "permissions" in params:
            self._remember(record, role, "fail")
            return self._fail("step parameters cannot carry an authorization")
        outcome = self._outcome(params, role)
        if outcome == "timeout":
            self._remember(record, role, "timeout")
            raise TimeoutError("department step timed out")
        if outcome == "unavailable":
            self._remember(record, role, "unavailable")
            return self._fail("executor unavailable")
        if outcome == "verify_fail":
            self._remember(record, role, "fail")
            return self._ok("not-a-department-result")
        if outcome == "fail":
            self._remember(record, role, "fail")
            return self._fail("controlled verifier failure")
        try:
            summary = self._run(record["task_id"], role)
        except OSError as exc:
            self._remember(record, role, "fail")
            return self._fail(f"department write failed: {type(exc).__name__}")
        if summary.startswith("DEPARTMENT stop "):
            self._remember(record, role, "fail")
            return self._fail(summary)
        self._remember(record, role, "ok")
        self._trace(params, {"task_id": record["task_id"], "role": role, "outcome": "ok"})
        return self._ok(summary)

    def _run(self, task_id: str, role: str) -> str:
        if role == "inventory":
            result = consult_plan(self.plan_root, self.sources)
            if result.get("status") != "READY":
                return f"DEPARTMENT stop {result.get('code')}"
            plan = result["plan"]
            ids = [item["requirement_id"] for item in plan["proposals"]]
            document = {
                "mission_id": MISSION_ID,
                "department": DEPARTMENT_ID,
                "provenance": "deterministic_readonly",
                "inventory": {
                    "status": result["status"],
                    "code": result["code"],
                    "consult_executed": result["executed"],
                    "proposal_ids": ids,
                    "proposal_count": len(ids),
                    "plan_state": plan["state"],
                    "master_sha256": plan["sources"]["master"]["sha256"],
                    "inventory_sha256": plan["sources"]["inventory_report"]["sha256"],
                    "manifest_sha256": result["manifest_sha256"],
                    "executable": False,
                },
                "limitations": [
                    "implementation_claim: NOT_CLAIMED",
                    "tests_ran: false",
                    "requirement_verification: NOT_VERIFIED",
                ],
            }
            self._write_json(WORK_NAME, document)
            self.ledger.append("FILE_READ", task_id, {
                "mission_id": MISSION_ID, "role": role, "source": "master",
                "sha256": document["inventory"]["master_sha256"], "status": "HASHED",
            }, actor=ACTION)
            self.ledger.append("TOOL_USED", task_id, {
                "tool": ACTION, "role": role, "mission_id": MISSION_ID,
                "proposals": len(ids), "provenance": "deterministic_readonly", "premium": 0,
            }, actor=ACTION)
            return (
                f"DEPARTMENT inventory proposals={len(ids)} "
                f"state={plan['state']} provenance=deterministic_readonly"
            )
        document = self._read_work()
        if document is None:
            return "DEPARTMENT stop WORK_MISSING"
        if role == "verification":
            digest = hashlib.sha256(self.sources.master.read_bytes()).hexdigest()
            inventory = document["inventory"]
            match = (
                digest == self.sources.expected_master_sha256
                and inventory["master_sha256"] == digest
                and tuple(inventory["proposal_ids"]) == REQUIRED_IDS
                and inventory["plan_state"] == PLAN_STATE
                and inventory["executable"] is False
            )
            document["verification"] = {
                "digest_match": digest == self.sources.expected_master_sha256
                and inventory["master_sha256"] == digest,
                "proposal_set_match": tuple(inventory["proposal_ids"]) == REQUIRED_IDS,
                "plan_state": inventory["plan_state"],
                "provenance": "deterministic_readonly",
                "passed": match,
            }
            self._write_json(WORK_NAME, document)
            self.ledger.append("TOOL_USED", task_id, {
                "tool": ACTION, "role": role, "mission_id": MISSION_ID,
                "digest_match": document["verification"]["digest_match"],
                "proposal_set_match": document["verification"]["proposal_set_match"],
                "provenance": "deterministic_readonly", "premium": 0,
            }, actor=ACTION)
            if not match:
                return "DEPARTMENT stop VERIFICATION_FAILED"
            return "DEPARTMENT verification digest=match proposals=14 provenance=deterministic_readonly"
        verification = document.get("verification") or {}
        if verification.get("passed") is not True:
            return "DEPARTMENT stop DEPENDENCY_NOT_SATISFIED"
        report = {
            "mission_id": MISSION_ID,
            "department": DEPARTMENT_ID,
            "provenance": document["provenance"],
            "proposal_count": document["inventory"]["proposal_count"],
            "proposal_ids": document["inventory"]["proposal_ids"],
            "plan_state": document["inventory"]["plan_state"],
            "master_sha256": document["inventory"]["master_sha256"],
            "digest_match": verification["digest_match"],
            "proposal_set_match": verification["proposal_set_match"],
            "limitations": document["limitations"],
            "premium": 0,
            "tests_ran": False,
        }
        body = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        json_hash = self._write_text(REPORT_JSON, body)
        markdown = self._markdown(report)
        md_hash = self._write_text(REPORT_MD, markdown)
        document["report"] = {"json_sha256": json_hash, "markdown_sha256": md_hash}
        self._write_json(WORK_NAME, document)
        self.ledger.append("TOOL_USED", task_id, {
            "tool": ACTION, "role": role, "mission_id": MISSION_ID,
            "report_sha256": json_hash, "provenance": "deterministic_readonly", "premium": 0,
        }, actor=ACTION)
        return (
            f"DEPARTMENT report proposals={report['proposal_count']} "
            "limitations=NOT_VERIFIED provenance=deterministic_readonly"
        )

    def _markdown(self, report: dict) -> str:
        lines = [
            f"# {DEPARTMENT_ID}",
            "",
            f"- mission: {report['mission_id']}",
            f"- proposte: {report['proposal_count']}",
            f"- stato piano: {report['plan_state']}",
            f"- digest: {'match' if report['digest_match'] else 'mismatch'}",
            f"- provenienza: {report['provenance']}",
            "- limiti:",
        ]
        lines.extend(f"  - {item}" for item in report["limitations"])
        lines.append("")
        return "\n".join(lines)

    def _ok(self, summary: str) -> dict:
        return {
            "success": True, "response_text": summary, "error": None,
            "tool_label": ACTION, "ledger_written": True,
        }

    def _fail(self, error: str) -> dict:
        return {
            "success": False, "response_text": "", "error": error,
            "tool_label": ACTION, "ledger_written": True,
        }

    def _outcome(self, params: dict, role: str) -> str:
        path = self._contained_file(params, "behavior_path")
        if path is None or not path.is_file():
            return "ok"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return "fail"
        value = data.get(role) if isinstance(data, dict) else None
        if value in {"ok", "fail", "timeout", "unavailable", "verify_fail"}:
            return value
        return "ok"

    def _remember(self, record: dict, role: str, outcome: str) -> None:
        self.executions.append({"task_id": record.get("task_id"), "role": role, "outcome": outcome})

    def _trace(self, params: dict, entry: dict) -> None:
        path = self._contained_file(params, "trace_path")
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _contained_file(self, params: dict, key: str) -> Path | None:
        raw = params.get(key)
        root_raw = params.get("allowed_root")
        if not isinstance(raw, str) or not isinstance(root_raw, str):
            return None
        root = Path(root_raw)
        path = Path(raw)
        try:
            if root.resolve() != self.allowed_root.resolve():
                return None
            path.resolve().relative_to(root.resolve())
        except (OSError, ValueError):
            return None
        return path

    def _write_json(self, name: str, payload: dict) -> str:
        body = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        return self._write_text(name, body)

    def _write_text(self, name: str, body: str) -> str:
        path = self.allowed_root / name
        try:
            path.resolve().relative_to(self.allowed_root.resolve())
        except (OSError, ValueError):
            raise OSError("report path escaped the workspace")
        if path.name != name:
            raise OSError("report path escaped the workspace")
        raw = body.encode("utf-8")
        temporary = self.allowed_root / f".{name}.tmp"
        temporary.write_bytes(raw)
        temporary.replace(path)
        return hashlib.sha256(raw).hexdigest()

    def _read_work(self) -> dict | None:
        path = self.allowed_root / WORK_NAME
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or data.get("mission_id") != MISSION_ID:
            return None
        return data

    def build_prompt(self, task_record) -> str:
        return "Nessun modello va chiamato per il pilot del reparto."

    def verify(self, task_record, response_text) -> VerifyResult:
        reason = broker_effect_reason(response_text or "")
        if reason:
            return VerifyResult(False, errors=[f"model text is not a command: {reason}"],
                                is_logic_error=True)
        summary = (response_text or "").strip()
        if not summary.startswith("DEPARTMENT "):
            return VerifyResult(False, errors=["department result is incomplete"], is_logic_error=True)
        if not any(token in summary for token in ("inventory ", "verification ", "report ")):
            return VerifyResult(False, errors=["department result is incomplete"], is_logic_error=True)
        return VerifyResult(True, parsed_output={
            "summary": summary,
            "provenance": "deterministic_readonly",
            "mission_id": MISSION_ID,
            "department": DEPARTMENT_ID,
            "premium": 0,
            "task_id": task_record["task_id"],
        })

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        encoded = encode_bounded_output(ACTION, task_record["task_id"], verify_result.parsed_output)
        return ApplyResult(artifacts_created=[encoded], touches_real_repo_files=False,
                           proposal_only=False)


class EngineeringDepartmentManager:
    """Coordinate one authorized mission. Do not authorize a new one."""

    def __init__(self, orchestrator, root: Path, *, sources=None, graph=None, project_root=None):
        self.orchestrator = orchestrator
        self.root = Path(root)
        self.sources = sources or production_plan_sources()
        self.project_root = Path(project_root) if project_root is not None else Path(__file__).resolve().parents[2]
        self.graph = graph
        self.runner: MissionSequenceRunner | None = None
        self.selection: dict | None = None

    def consider_objective(self, objective: str) -> dict:
        if broker_effect_reason(objective):
            code = "TRADING_ACTION_BLOCKED"
        elif privileged_external_agent_request(objective):
            code = "PRIVILEGED_OPERATION"
        else:
            code = "AUTO_AUTHORIZATION_FORBIDDEN"
        return {"accepted": False, "authorized": False, "queued": False, "code": code}

    def run(self, *, operator: str, authorized: frozenset, execution_budget: int = BUDGET_LIMIT,
            metadata: dict | None = None) -> dict:
        del metadata
        if not engineering_operator_trusted(operator):
            return self._rejected("UNAUTHORIZED")
        if not isinstance(authorized, frozenset) or not authorized or not authorized <= AUTHORIZED_STEPS:
            return self._rejected("MISSION_REJECTED")
        if not isinstance(execution_budget, int) or not 1 <= execution_budget <= BUDGET_LIMIT:
            return self._rejected("BUDGET_REJECTED")
        selection = self._select(operator)
        self.selection = selection
        if selection["code"] != "SELECTED":
            return self._rejected(selection["code"], capability=selection)
        self.root.mkdir(parents=True, exist_ok=True)
        if self.runner is None:
            handler = DepartmentPilotHandler(
                allowed_root=self.root, sources=self.sources, ledger=self.orchestrator.ledger)
            self.runner = MissionSequenceRunner(
                self.orchestrator, self.root / "department_sequence.json",
                allowed_root=self.root, handler=handler, action=ACTION, steps=STEPS)
            self.runner.register()
        try:
            state, created = self.runner.submit_sequence(
                MISSION_ID, authorized=authorized, execution_budget=execution_budget)
        except ValueError:
            return self._rejected("MISSION_REJECTED", capability=selection)
        executed = False
        if not state.get("stop_reason"):
            state = self.runner.pump()
            executed = True
        return self._project(state, executed=executed and created is not False, capability=selection)

    def run_specialist(self, *, operator: str, authorized: frozenset,
                       execution_budget: int = 4, metadata: dict | None = None) -> dict:
        """Delegate one read-only review. This does not replace the plan pilot."""
        from jarvis_v1.engineering_specialist import run_specialist_mission

        return run_specialist_mission(
            self.orchestrator, self.root / "specialist", operator=operator,
            authorized=authorized, execution_budget=execution_budget, metadata=metadata)

    def route(self, *, operator: str, request_id: str, objective: str = "",
              authorized: frozenset = frozenset(), execution_budget: int = 3,
              invocation_budget: int = 1, time_budget_seconds: int = 180,
              free_ram_gb=None, reuse_path=None, provider_available: bool = False,
              allow_generation: bool = False, fault: str | None = None) -> dict:
        """Choose an existing capability and record the reason. Do not add a queue."""
        from jarvis_v1.engineering_router import read_reusable, remember_decision, select_capability
        from jarvis_v1.engineering_specialist import ResultSerializationError

        if not engineering_operator_trusted(operator):
            return self._rejected("UNAUTHORIZED")
        reuse = read_reusable(reuse_path)
        decision = select_capability(
            request_id, objective=objective, invocation_budget=invocation_budget,
            time_budget_seconds=time_budget_seconds, free_ram_gb=free_ram_gb,
            provider_available=provider_available, reuse=reuse)
        if decision["action"] == "local_call" and not allow_generation:
            decision = dict(decision)
            decision["action"] = "stop"
            decision["code"] = "BLOCKED_LOCAL_EXECUTOR"
            decision["executed"] = False
            decision["model_calls"] = 0
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            remember_decision(self.root, self.orchestrator.ledger, decision, fault=fault)
        except ResultSerializationError as exc:
            return {**decision, "action": "stop", "code": "SCHEMA_INCOMPATIBLE",
                    "result_status": "SCHEMA_INCOMPATIBLE", "executed": False,
                    "model_calls": 0, "schema_error": exc.kind}
        if decision["action"] == "run_plan":
            result = self.run(operator=operator, authorized=authorized, execution_budget=execution_budget)
            return {**decision, "result_status": result.get("status"), "result": result, "model_calls": 0}
        if decision["action"] == "reuse":
            return {**decision, "result_status": "REUSED", "reuse": reuse, "model_calls": 0,
                    "verifier_state": (reuse or {}).get("verifier_state")}
        if decision["action"] == "propose":
            proposal = self.consider_objective(objective or "modify a module")
            return {**decision, "result_status": "PROPOSED", "queued": False, "executed": False,
                    "proposal": proposal, "model_calls": 0}
        return {**decision, "result_status": decision["code"], "model_calls": 0, "executed": False}

    def verify_allowlisted_source(self, *, operator: str, claims, source_id: str,
                                  input_sha256: str, allowlist=None) -> dict:
        """Check claims against one server-allowlisted module. Do not run that module."""
        from jarvis_v1.source_verifier import build_source_document, reconcile_allowlisted
        from jarvis_v1.engineering_specialist import persist_json, RESULT_CONTRACT_SCHEMA

        if not engineering_operator_trusted(operator):
            return self._rejected("UNAUTHORIZED")
        if broker_effect_reason(str(source_id)):
            return self._rejected("TRADING_ACTION_BLOCKED")
        queue_path = Path(self.orchestrator.queue.path)
        queue_before = queue_path.read_bytes() if queue_path.is_file() else b""
        document = build_source_document(claims=claims, source_id=source_id, input_sha256=input_sha256)
        root = self.root / "source_verifier"
        root.mkdir(parents=True, exist_ok=True)
        persist_json(root / "specialist_result.json", document, schema=RESULT_CONTRACT_SCHEMA)
        graph = self.graph if self.graph is not None else build_capability_graph(self.project_root)
        matched = match_request(graph, "repository_analysis")
        recovered = reconcile_allowlisted(root, self.orchestrator.ledger, allowlist=allowlist)
        queue_after = queue_path.read_bytes() if queue_path.is_file() else b""
        return {
            "code": recovered["code"],
            "promoted": recovered["promoted"],
            "model_calls": 0,
            "executed_module": False,
            "executed_provider": False,
            "queue_unchanged": queue_before == queue_after,
            "graph_request": matched.get("request_id"),
            "graph_executable": matched.get("executable"),
            "graph_executed": False,
            "result": recovered.get("result"),
            "verification": recovered.get("verification"),
        }

    def _select(self, operator: str) -> dict:
        graph = self.graph if self.graph is not None else build_capability_graph(self.project_root)
        match = match_request(graph, "consult_plan")
        selected = match.get("selected") or {}
        permissions = selected.get("permissions") or {}
        available = bool(selected.get("available") and selected.get("tested"))
        bounded = permissions.get("tools") == ["read_file"] and not permissions.get("terminal_access") and not permissions.get("mt5_access")
        code = "SELECTED"
        if not engineering_operator_trusted(operator) or selected.get("provider_id") != PLAN_PROVIDER_ID or not available or not bounded:
            code = "BLOCKED_CAPABILITY_UNAVAILABLE"
        return {
            "code": code,
            "provider_id": selected.get("provider_id"),
            "available": bool(selected.get("available")),
            "tested": bool(selected.get("tested")),
            "execution_authorized_by_graph": False,
            "permissions": permissions,
        }

    def _rejected(self, code: str, capability: dict | None = None) -> dict:
        return {
            "status": "REJECTED",
            "code": code,
            "department_id": DEPARTMENT_ID,
            "mission_id": MISSION_ID,
            "executed_this_request": False,
            "premium_consumed": 0,
            "steps": [],
            "capability": capability,
        }

    def _project(self, state: dict, *, executed: bool, capability: dict) -> dict:
        steps = []
        for key, step in state["steps"].items():
            task_id = step.get("task_id")
            record = None
            if task_id:
                try:
                    record = self.orchestrator.queue.get(task_id)
                except KeyError:
                    record = None
            steps.append({
                "step": key,
                "role": step["role"],
                "task_id": task_id,
                "state": record["state"] if record else "NOT_CREATED",
                "authorized": step["authorized"],
            })
        report = None
        path = self.root / REPORT_JSON
        if path.is_file():
            report = json.loads(path.read_text(encoding="utf-8"))
        return {
            "status": state.get("stop_reason") or "QUEUED",
            "code": state.get("stop_reason") or "QUEUED",
            "department_id": DEPARTMENT_ID,
            "mission_id": state["sequence_id"],
            "executed_this_request": executed,
            "execution_budget": state["execution_budget"],
            "executions_used": state["executions_used"],
            "premium_consumed": 0,
            "steps": steps,
            "capability": capability,
            "report": report,
        }
