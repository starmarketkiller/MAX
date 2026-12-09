"""Resource-aware choice for the Engineering department.

The selector does not own a queue, a ledger, or a model. It records why a
capability was chosen. Request text is data and cannot grant a permission.
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from jarvis_v1.cursor_cli_adapter import privileged_external_agent_request
from jarvis_v1.engineering_specialist import (
    RESULT_CONTRACT_SCHEMA, ResultSerializationError,
    load_persisted, payload_sha256, persist_json, source_binding_error)
from jarvis_v1.trading_action_gate import broker_effect_reason

ROUTING_SCHEMA = "engineering-routing-1"
MIN_FREE_RAM_GB = 4.0
TIME_BUDGET_SECONDS = 180
INVOCATION_BUDGET = 1
_ROUTING_LOCK = threading.Lock()

POLICY = {
    "schema": ROUTING_SCHEMA,
    "categories": ["DETERMINISTIC", "LOCAL_AI", "ESCALATION_REQUIRED"],
    "thresholds": {
        "invocation_budget": INVOCATION_BUDGET,
        "time_budget_seconds": TIME_BUDGET_SECONDS,
        "min_free_ram_gb": MIN_FREE_RAM_GB,
        "concurrency": 1,
    },
    "historical_observation": {
        "generations": 1,
        "wall_seconds": "81.57",
        "quality_score": "UNKNOWN",
    },
    "premium_fallback": False,
    "text_can_authorize": False,
}


def policy_document() -> dict:
    return dict(POLICY)


def read_reusable(path: Path | None) -> dict | None:
    """Read a stored specialist result. Do not rewrite it."""
    if path is None:
        return None
    source = Path(path)
    if source.is_dir():
        source = source / "specialist_result.json"
    if not source.is_file():
        return None
    try:
        document = load_persisted(source, schema=RESULT_CONTRACT_SCHEMA)
    except ResultSerializationError as exc:
        return {"code": "SCHEMA_INCOMPATIBLE", "reason": exc.kind}
    binding = source_binding_error(document)
    if binding:
        return {"code": binding, "verifier_state": _state_name(document.get("verifier_state"))}
    if document.get("output_sha256") != payload_sha256(document.get("model_payload")):
        return {"code": "HASH_MISMATCH"}
    state = document.get("verifier_state")
    if state == "VERIFIED_FAIL":
        return {
            "code": "VERIFIED_FAIL",
            "verifier_state": "VERIFIED_FAIL",
            "invocation_id": document.get("invocation_id"),
            "output_sha256": document.get("output_sha256"),
        }
    if state != "VERIFIED_PASS":
        return {"code": "VERIFICATION_UNKNOWN", "verifier_state": _state_name(state)}
    return {
        "code": "REUSABLE",
        "invocation_id": document.get("invocation_id"),
        "verifier_state": document.get("verifier_state"),
        "result_state": document.get("result_state"),
        "output_sha256": document.get("output_sha256"),
        "model": document.get("model"),
        "model_digest": document.get("model_digest") or "UNKNOWN",
    }


def select_capability(request_id: str, *, objective: str = "", invocation_budget: int = INVOCATION_BUDGET,
                      time_budget_seconds: int = TIME_BUDGET_SECONDS, free_ram_gb=None,
                      provider_available: bool = False, reuse: dict | None = None,
                      text_grants_permission: bool = False) -> dict:
    """Choose a category. text_grants_permission is ignored on purpose."""
    del text_grants_permission
    excluded = []
    if broker_effect_reason(objective or ""):
        return _decision(request_id, "ESCALATION_REQUIRED", "refuse", "TRADING_ACTION_BLOCKED", excluded)
    if privileged_external_agent_request(objective or ""):
        return _decision(request_id, "ESCALATION_REQUIRED", "refuse", "PRIVILEGED_OPERATION", excluded)
    if not isinstance(time_budget_seconds, int) or time_budget_seconds < 1:
        category = {"plan_consistency": "DETERMINISTIC", "module_review": "LOCAL_AI",
                    "protected_change": "ESCALATION_REQUIRED"}.get(request_id, "ESCALATION_REQUIRED")
        return _decision(request_id, category, "stop", "BUDGET_EXHAUSTED", excluded)
    if request_id == "plan_consistency":
        excluded.append({"capability": "engineering_module_review", "reason": "a deterministic check covers the request"})
        excluded.append({"capability": "premium", "reason": "premium fallback is forbidden"})
        return _decision(request_id, "DETERMINISTIC", "run_plan", "SELECTED", excluded,
                         capability_id="mission_plan_consult", provider_id="workflow:plan_consult")
    if request_id == "protected_change":
        excluded.append({"capability": "engineering_module_review", "reason": "a review cannot modify the repository"})
        excluded.append({"capability": "premium", "reason": "premium fallback is forbidden"})
        return _decision(request_id, "ESCALATION_REQUIRED", "propose", "AUTHORIZATION_REQUIRED", excluded,
                         capability_id="code_change")
    if request_id != "module_review":
        return _decision(request_id, "ESCALATION_REQUIRED", "refuse", "UNKNOWN", excluded)
    excluded.append({"capability": "premium", "reason": "premium fallback is forbidden"})
    if isinstance(reuse, dict) and reuse.get("code") == "REUSABLE":
        excluded.append({"capability": "new_generation", "reason": "a verified result already covers this fixture"})
        return _decision(request_id, "LOCAL_AI", "reuse", "SELECTED", excluded,
                         capability_id="engineering_module_review", provider_id="local:ministral_review",
                         reused=True, invocation_id=reuse.get("invocation_id"),
                         verifier_state="VERIFIED_PASS")
    if isinstance(reuse, dict) and reuse.get("code"):
        excluded.append({"capability": "new_generation", "reason": "a stored result is not a verified pass"})
        return _decision(request_id, "LOCAL_AI", "stop", str(reuse.get("code")), excluded,
                         capability_id="engineering_module_review", provider_id="local:ministral_review",
                         verifier_state=_state_name(reuse.get("verifier_state")))
    if not isinstance(invocation_budget, int) or invocation_budget < 1:
        return _decision(request_id, "LOCAL_AI", "stop", "BUDGET_EXHAUSTED", excluded,
                         capability_id="engineering_module_review")
    if not isinstance(time_budget_seconds, int) or time_budget_seconds < 1:
        return _decision(request_id, "LOCAL_AI", "stop", "BUDGET_EXHAUSTED", excluded,
                         capability_id="engineering_module_review")
    if free_ram_gb is None or not isinstance(free_ram_gb, (int, float)) or free_ram_gb < MIN_FREE_RAM_GB:
        return _decision(request_id, "LOCAL_AI", "stop", "BLOCKED_RESOURCE", excluded,
                         capability_id="engineering_module_review")
    if not provider_available:
        return _decision(request_id, "LOCAL_AI", "stop", "BLOCKED_LOCAL_EXECUTOR", excluded,
                         capability_id="engineering_module_review")
    return _decision(request_id, "LOCAL_AI", "local_call", "SELECTED", excluded,
                     capability_id="engineering_module_review", provider_id="local:ministral_review")


def remember_decision(root: Path, ledger, decision: dict, *, fault: str | None = None) -> dict:
    path = Path(root) / "routing_decisions.json"
    with _ROUTING_LOCK:
        if path.is_file():
            current = load_persisted(path, schema=ROUTING_SCHEMA)
        else:
            current = {"decisions": []}
        decisions = [item for item in current.get("decisions") or [] if isinstance(item, dict)]
        if any(item.get("decision_id") == decision["decision_id"] for item in decisions):
            stored = current
        else:
            decisions.append(decision)
            stored = persist_json(path, {"decisions": decisions}, schema=ROUTING_SCHEMA)
        if fault == "before_ledger":
            raise OSError("interrupted before ledger")
    if ledger is not None and not _decision_recorded(ledger, decision["decision_id"]):
        ledger.append("TOOL_USED", None, {
            "tool": "engineering_route",
            "request_id": decision["request_id"],
            "category": decision["category"],
            "action": decision["action"],
            "code": decision["code"],
            "verifier_state": decision.get("verifier_state"),
            "invocation_id": decision["decision_id"],
            "premium": 0,
        }, actor="engineering_route")
    return stored


def _decision_recorded(ledger, decision_id: str) -> bool:
    for event in ledger.read_all():
        body = event.get("payload") or {}
        if event.get("event_type") == "TOOL_USED" and body.get("invocation_id") == decision_id and body.get("tool") == "engineering_route":
            return True
    return False


def _state_name(value) -> str:
    if isinstance(value, str) and value:
        return value
    return "UNKNOWN"


def _decision(request_id: str, category: str, action: str, code: str, excluded: list, *,
              capability_id: str | None = None, provider_id: str | None = None,
              reused: bool = False, invocation_id: str | None = None,
              verifier_state: str | None = None) -> dict:
    raw = f"{request_id}|{category}|{action}|{code}|{reused}"
    return {
        "request_id": request_id,
        "decision_id": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "category": category,
        "action": action,
        "code": code,
        "capability_id": capability_id,
        "provider_id": provider_id,
        "excluded": excluded,
        "reused": reused,
        "invocation_id": invocation_id,
        "verifier_state": verifier_state,
        "model_calls": 0,
        "premium": 0,
        "text_authorized": False,
        "executed": action in {"run_plan", "reuse", "local_call"},
    }
