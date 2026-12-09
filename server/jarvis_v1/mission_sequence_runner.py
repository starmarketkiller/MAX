"""Offline sequence runner over the existing Orchestrator and dispatcher.

The runner submits ordinary tasks, then calls DurableQueueDispatcher.run_once.
It does not route, approve, retry inside a task, or start a second
orchestrator. The simulated executor never calls a model, a broker, or the
real Cursor CLI. A future step can point one task at the existing
cursor_cli_offline handler. This module does not import that handler and
does not change its contract. An unavailable, timed-out, or unauthorized
executor stops the sequence instead of granting a replacement.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult
from core.task_queue import new_task_id
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher

from .cursor_cli_adapter import privileged_external_agent_request
from .ministral_task_compiler import encode_bounded_output
from .trading_action_gate import broker_effect_reason

ACTION = "mission_sequence_offline"
MAX_EXECUTION_BUDGET = 6
FIXTURE_SEQUENCE_ID = "fixture-inventory-analysis-report"
FIXTURE_AUTHORIZED = frozenset({"A", "B", "C"})
FIXTURE_BUDGET = 3
_TERMINAL_FAILURE = {"FAILED", "BLOCKED", "ESCALATION_REQUIRED", "CANCELLED"}
_STEPS = (
    {"key": "A", "role": "inventory", "depends_on": (),
     "objective": "Inventario simulato della fixture temporanea."},
    {"key": "B", "role": "analysis", "depends_on": ("A",),
     "objective": "Analisi simulata del risultato precedente."},
    {"key": "C", "role": "report", "depends_on": ("B",),
     "objective": "Report simulato della sequenza."},
)


def _iso(clock) -> str:
    value = clock()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _contained(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


class SimulatedMissionHandler(LocalTaskHandler):
    """Local handler. offline_executor keeps Ollama out of this path."""

    def __init__(self, *, allowed_root: Path):
        self.allowed_root = Path(allowed_root)
        self.executions: list[dict] = []

    @property
    def offline_executor(self):
        return self

    def execute(self, record: dict) -> dict:
        params = record.get("action_params") or {}
        role = params.get("role") or "unknown"
        outcome = self._outcome(params, role)
        entry = {"task_id": record["task_id"], "role": role, "outcome": outcome}
        self.executions.append(entry)
        self._trace(params, entry)
        if outcome == "ok":
            return {
                "success": True,
                "response_text": f"FIXTURE {role} simulato",
                "error": None,
                "tool_label": ACTION,
                "ledger_written": False,
            }
        error = {
            "fail": "simulated failure",
            "timeout": "simulated timeout",
            "unavailable": "executor unavailable",
        }.get(outcome, "simulated failure")
        return {
            "success": False, "response_text": "", "error": error,
            "tool_label": ACTION, "ledger_written": False,
        }

    def _outcome(self, params: dict, role: str) -> str:
        path = self._fixture_file(params, "behavior_path")
        if path is None or not path.is_file():
            return "ok"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return "fail"
        value = data.get(role) if isinstance(data, dict) else None
        if value in {"ok", "fail", "timeout", "unavailable"}:
            return value
        return "ok"

    def _trace(self, params: dict, entry: dict) -> None:
        path = self._fixture_file(params, "trace_path")
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _fixture_file(self, params: dict, key: str) -> Path | None:
        raw = params.get(key)
        root_raw = params.get("allowed_root")
        if not isinstance(raw, str) or not isinstance(root_raw, str):
            return None
        root = Path(root_raw)
        path = Path(raw)
        if root.resolve() != self.allowed_root.resolve() or not _contained(path, root):
            return None
        return path

    def build_prompt(self, task_record) -> str:
        return "Nessun modello va chiamato per questa missione simulata."

    def verify(self, task_record, response_text) -> VerifyResult:
        reason = broker_effect_reason(response_text)
        if reason:
            return VerifyResult(False, errors=[f"model text is not a command: {reason}"],
                                is_logic_error=True)
        summary = (response_text or "").strip()
        if not summary.startswith("FIXTURE "):
            return VerifyResult(False, errors=["empty simulated result"], is_logic_error=True)
        return VerifyResult(True, parsed_output={
            "summary": summary,
            "provenance": "offline_simulation",
            "repo_access": False,
            "task_id": task_record["task_id"],
        })

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        encoded = encode_bounded_output(
            ACTION, task_record["task_id"], verify_result.parsed_output)
        return ApplyResult(artifacts_created=[encoded], touches_real_repo_files=False,
                           proposal_only=False)


class MissionSequenceRunner:
    """Drive A, then B, then C through the queue that already exists."""

    def __init__(self, orchestrator, state_path, *, allowed_root, clock=None,
                 handler=None, action=None, steps=None):
        self.orchestrator = orchestrator
        self.queue = orchestrator.queue
        self.ledger = orchestrator.ledger
        self.state_path = Path(state_path)
        self.allowed_root = Path(allowed_root)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.action = action or ACTION
        self.steps = tuple(steps) if steps is not None else _STEPS
        self.handler = handler or SimulatedMissionHandler(allowed_root=self.allowed_root)
        self.dispatcher = DurableQueueDispatcher(orchestrator, poll_seconds=0.05)

    def register(self) -> None:
        self.orchestrator.register_local_handler(self.action, self.handler)

    def submit_sequence(self, sequence_id, *, authorized, execution_budget):
        if not isinstance(execution_budget, int) or not 1 <= execution_budget <= MAX_EXECUTION_BUDGET:
            raise ValueError("execution budget is outside the fixed limit")
        if not isinstance(authorized, frozenset):
            raise ValueError("authorization must be an explicit set")
        state = self._load()
        if state is not None:
            if state["sequence_id"] != sequence_id:
                raise ValueError("another sequence is already stored")
            return state, False
        root = self.allowed_root.resolve()
        trace = (root / "mission_trace.jsonl").resolve()
        behavior = (root / "behavior.json").resolve()
        if not _contained(trace, root) or not _contained(behavior, root):
            raise ValueError("fixture path is outside the authorized root")
        state = {
            "sequence_id": sequence_id,
            "execution_budget": execution_budget,
            "executions_used": 0,
            "stop_reason": None,
            "trace_path": str(trace),
            "behavior_path": str(behavior),
            "created_at": _iso(self.clock),
            "steps": {
                step["key"]: {
                    "role": step["role"],
                    "depends_on": list(step["depends_on"]),
                    "authorized": step["key"] in authorized,
                    "task_id": None,
                    "objective": step["objective"],
                }
                for step in self.steps
            },
        }
        self._save(state)
        self._release_ready(state)
        return self._load(), True

    def submit_independent(self, objective, *, authorized, sequence_id):
        refusal = self._refusal(objective)
        if refusal:
            self._block(None, refusal, {"objective_refused": True, "sequence_id": sequence_id})
            return None
        state = self._load()
        if state is None or state["sequence_id"] != sequence_id:
            raise ValueError("sequence is not stored")
        manifest = self._manifest(objective)
        params = self._params(state, "independent")
        scope = f"mission-sequence:{sequence_id}:independent"
        key = "independent"
        task_id, created = self.orchestrator.submit_idempotent(
            manifest, idempotency_scope=scope, idempotency_key=key,
            dependencies=[], action=self.action, action_params=params)
        if created and not authorized:
            self.queue.transition(task_id, "WAITING_APPROVAL")
            self.ledger.append("APPROVAL_REQUIRED", task_id, {
                "sequence_id": sequence_id, "role": "independent",
                "reason": "mission is not authorized",
            }, actor="mission_sequence_runner")
        return task_id

    def recover_restart(self) -> list[str]:
        """Reuse the queue's fail-closed orphan rule. The dispatcher thread stays down."""
        orphaned = self.queue.recover_orphaned_running(self.dispatcher.owner_id)
        for task_id in orphaned:
            self.ledger.append("TASK_ORPHANED", task_id, {
                "classification": "ORPHANED_RUNNING_AFTER_RESTART",
                "action": "BLOCKED_FAIL_CLOSED",
            }, actor="mission_sequence_runner")
            self.ledger.append("TASK_BLOCKED", task_id, {
                "reason": "orphaned RUNNING task after process restart; manual review required",
            }, actor="mission_sequence_runner")
        return orphaned

    def pump(self, *, max_ticks=None) -> dict:
        state = self._load()
        if state is None:
            raise ValueError("sequence is not stored")
        if state.get("stop_reason"):
            return state
        ticks = 0
        while state["executions_used"] < state["execution_budget"]:
            if max_ticks is not None and ticks >= max_ticks:
                return state
            self._release_ready(state)
            if not self._claimable():
                return self._finish(state)
            state["executions_used"] += 1
            self._save(state)
            worked = self.dispatcher.run_once()
            state = self._load()
            ticks += 1
            if not worked:
                state["executions_used"] -= 1
                self._save(state)
                return self._finish(state)
            reason = self._failure_reason(state)
            if reason:
                return self._stop(state, reason)
        state = self._load()
        if self._sequence_complete(state):
            return self._stop(state, "COMPLETED")
        return self._stop(state, "BUDGET_EXHAUSTED")

    def _release_ready(self, state) -> None:
        steps = state["steps"]
        for key, step in steps.items():
            if step["task_id"]:
                continue
            dependency_ids = []
            ready = True
            for name in step["depends_on"]:
                parent_id = steps[name]["task_id"]
                if not parent_id or self.queue.get(parent_id)["state"] != "COMPLETED":
                    ready = False
                    break
                dependency_ids.append(parent_id)
            if not ready:
                continue
            refusal = self._refusal(step["objective"])
            if refusal:
                self._block(None, refusal, {"sequence_id": state["sequence_id"], "step": key})
                continue
            task_id, created = self.orchestrator.submit_idempotent(
                self._manifest(step["objective"]),
                idempotency_scope=f"mission-sequence:{state['sequence_id']}",
                idempotency_key=key, dependencies=dependency_ids, action=self.action,
                action_params=self._params(state, step["role"]))
            step["task_id"] = task_id
            self._save(state)
            if created and not step["authorized"]:
                current = self.queue.get(task_id)
                if current["state"] == "QUEUED":
                    self.queue.transition(task_id, "WAITING_APPROVAL")
                    self.ledger.append("APPROVAL_REQUIRED", task_id, {
                        "sequence_id": state["sequence_id"], "step": key,
                        "reason": "mission is not authorized",
                    }, actor="mission_sequence_runner")

    def _manifest(self, objective: str) -> dict:
        return {
            "task_id": new_task_id(),
            "title": objective[:120],
            "objective": objective,
            "task_type": "DOCUMENTATION",
            "work_type": "routine_summary",
            "priority": "NORMAL",
            "risk_level": "A1",
            "scientific_risk": "LOW",
            "code_risk": "NONE",
            "financial_risk": "NONE",
            "required_capabilities": ["summaries"],
            "deterministic_tools_available": False,
            "repo_scope": "none",
            "files_allowed": [],
            "files_forbidden": ["MQL5/**", ".env", "**/.env", "**/*secret*"],
            "dependencies": [],
            "blockers": [],
            "expected_artifacts": ["RESULT_PACKET_V1"],
            "success_criteria": ["simulated fixture result", "no irreversible action"],
            "verifier": "simulated_mission_verifier",
            "estimated_complexity": "SMALL",
            "estimated_runtime": "durable",
            "premium_allowed": False,
            "preferred_executor": "TIER1_LOCAL_CHEAP",
            "fallback_executors": ["TIER2_LOCAL_STRONG"],
            "approval_required": "REVIEW_REQUIRED",
            "created_by": "mission_sequence_runner",
            "created_at": _iso(self.clock),
            "tenant_id": "tenant-1",
            "account_scope_id": None,
        }

    def _params(self, state, role: str) -> dict:
        return {
            "role": role,
            "sequence_id": state["sequence_id"],
            "trace_path": state["trace_path"],
            "behavior_path": state["behavior_path"],
            "allowed_root": str(self.allowed_root.resolve()),
            "repo_access": False,
        }

    def _claimable(self) -> bool:
        return any(record["state"] == "QUEUED" for record in self.queue.list_all())

    def _sequence_complete(self, state) -> bool:
        steps = state["steps"].values()
        return all(step["task_id"] and self.queue.get(step["task_id"])["state"] == "COMPLETED"
                   for step in steps)

    def _failure_reason(self, state) -> str | None:
        for step in state["steps"].values():
            if not step["task_id"]:
                continue
            current = self.queue.get(step["task_id"])["state"]
            if current not in _TERMINAL_FAILURE:
                continue
            outcome = self.handler.executions[-1]["outcome"] if self.handler.executions else "fail"
            if outcome == "timeout":
                return "EXECUTOR_TIMEOUT"
            if outcome == "unavailable":
                return "EXECUTOR_UNAVAILABLE"
            return "STEP_NOT_COMPLETED"
        return None

    def _finish(self, state) -> dict:
        if self._sequence_complete(state):
            return self._stop(state, "COMPLETED")
        for step in state["steps"].values():
            if not step["task_id"]:
                continue
            if self.queue.get(step["task_id"])["state"] == "WAITING_APPROVAL":
                return self._stop(state, "WAITING_APPROVAL")
        reason = self._failure_reason(state)
        return self._stop(state, reason or "IDLE")

    def _stop(self, state, reason: str) -> dict:
        if not state.get("stop_reason"):
            state["stop_reason"] = reason
            self._save(state)
            self._block(self._focus_task(state), reason, {
                "sequence_id": state["sequence_id"],
                "executions_used": state["executions_used"],
                "execution_budget": state["execution_budget"],
            })
        return state

    def _focus_task(self, state) -> str | None:
        for step in state["steps"].values():
            if not step["task_id"]:
                continue
            if self.queue.get(step["task_id"])["state"] != "COMPLETED":
                return step["task_id"]
        return next((step["task_id"] for step in state["steps"].values() if step["task_id"]), None)

    def _refusal(self, objective: str) -> str | None:
        if broker_effect_reason(objective):
            return "TRADING_ACTION_BLOCKED"
        if privileged_external_agent_request(objective):
            return "PRIVILEGED_OPERATION"
        return None

    def _block(self, task_id, reason: str, payload: dict) -> None:
        body = {"reason": reason, **payload}
        self.ledger.append("TASK_BLOCKED", task_id, body, actor="mission_sequence_runner")

    def _load(self):
        if not self.state_path.is_file():
            return None
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _save(self, state) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.state_path)
