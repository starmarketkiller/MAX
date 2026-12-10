"""Bounded local cases for the conversational path already owned by JarvisService.

The handler builds a prompt and checks an independent oracle. Orchestrator._run_local
owns the Ollama call. A deterministic classifier result never reaches this handler.
"""
from __future__ import annotations

from datetime import datetime, timezone

from orchestrator_v1.core.ollama_worker import try_parse_json
from orchestrator_v1.core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

from jarvis_v1.cognitive_window import FLOOR_AFTER_LOAD_GB, NEED_GB
from jarvis_v1.ministral_task_compiler import encode_bounded_output

ACTION = "local_cognitive"

CASES = {
    "product_17_19": {
        "category": "regression",
        "phrase": "calcola il prodotto di 17 e 19",
        "prompt": 'Compute the product of 17 and 19. Reply with JSON {"answer": <integer>} and no other text.',
        "expect": {"answer": 323},
    },
    "bottles": {
        "category": "calculation",
        "phrase": "quante bottiglie servono per 6 casse da 8",
        "prompt": (
            "6 crates contain 8 bottles each. How many bottles are there in total? "
            'Reply with JSON {"answer": <integer>} and no other text.'
        ),
        "expect": {"answer": 48},
    },
    "destination": {
        "category": "extraction",
        "phrase": "estrai la citta dall'ordine 42 che parte per torino",
        "prompt": (
            'Text: "Order 42 leaves for Turin on 3 March." Extract the order number. '
            'Reply with JSON {"order_id": <integer>} and no other text.'
        ),
        "expect": {"order_id": 42},
    },
}

CLASSIFICATION = {
    "category": "classification",
    "phrase": "a che punto e lo stato",
    "expected_class": "FOLLOW_UP",
    "model": False,
}


def is_conversation_result_question(text: str) -> bool:
    folded = " ".join((text or "").casefold().replace("?", "").split())
    folded = folded.replace("è", "e").replace("é", "e").replace("'", "")
    return folded in {"hai finito", "qual e il risultato", "quale e il risultato"}


def recognize_local_case(text: str) -> str | None:
    folded = " ".join((text or "").casefold().split())
    for case_id, case in CASES.items():
        if folded == case["phrase"]:
            return case_id
    return None


def local_manifest(task_id: str, case_id: str) -> dict:
    case = CASES[case_id]
    return {
        "task_id": task_id, "title": case["phrase"], "objective": case["phrase"],
        "task_type": "MAINTENANCE", "priority": "NORMAL", "risk_level": "A0",
        "scientific_risk": "NONE", "code_risk": "NONE", "financial_risk": "NONE",
        "required_capabilities": ["json_structured_output"], "deterministic_tools_available": False,
        "repo_scope": "read-only", "files_allowed": [], "files_forbidden": [".env", "holdout", "vault/"],
        "dependencies": [], "blockers": [], "expected_artifacts": [case_id],
        "success_criteria": ["verified structured answer"], "verifier": "local-cognitive-handler",
        "estimated_complexity": "TRIVIAL", "estimated_runtime": "3m",
        "premium_allowed": False, "preferred_executor": "TIER1_LOCAL_CHEAP",
        "fallback_executors": [], "approval_required": "AUTO", "created_by": "jarvis:local-cognitive",
        "created_at": datetime.now(timezone.utc).isoformat(), "tenant_id": "tenant-1",
        "account_scope_id": None,
    }


class LocalCognitiveHandler(LocalTaskHandler):
    json_mode = True

    def build_prompt(self, task_record) -> str:
        case_id = (task_record.get("action_params") or {})["case_id"]
        return CASES[case_id]["prompt"]

    def verify(self, task_record, response_text) -> VerifyResult:
        case_id = (task_record.get("action_params") or {})["case_id"]
        expect = CASES[case_id]["expect"]
        parsed = try_parse_json(response_text) or {}
        if not isinstance(parsed, dict):
            parsed = {}
        passed = all(parsed.get(key) == value for key, value in expect.items())
        visible = {key: parsed.get(key) for key in expect}
        visible["summary"] = "Risposta verificata: " + ", ".join(
            f"{key}={parsed.get(key)}" for key in expect)
        return VerifyResult(
            passed=passed, parsed_output=visible,
            errors=[] if passed else [f"{case_id} {visible!r}"], is_logic_error=not passed)

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        encoded = encode_bounded_output(
            ACTION, task_record["task_id"], verify_result.parsed_output or {})
        return ApplyResult(artifacts_created=[encoded])


def resource_behavior() -> dict:
    """Existing resource behavior. Thresholds are reported, not changed."""
    return {
        "admission_initial": {
            "heavy_run": "commit charge below 92 percent and available RAM at least 1500 MiB",
            "cognitive_gate_gb": NEED_GB,
            "ollama_worker": "lease only; call_local_model does not read the 4 GiB floor",
        },
        "monitoring_during_execution": (
            "call_local_model does not sample RAM and does not abort the request"),
        "suspension_of_new_loads": (
            "DurableQueueDispatcher.yield_predicate skips the next claim; "
            "the cognitive window refuses another case after a sample below the floor"),
        "controlled_stop": (
            "dispatcher.stop writes DISPATCHER_STOPPED; an in-flight Ollama request has no abort"),
        "release": "release_model sends keep_alive 0; the heavy-run lock is removed when the pid matches",
        "violation_recording": (
            f"a sample below {FLOOR_AFTER_LOAD_GB} GiB is recorded; "
            f"the {NEED_GB} GiB admission and the {FLOOR_AFTER_LOAD_GB} GiB floor stay in place"),
        "floor_after_load_gb": FLOOR_AFTER_LOAD_GB,
        "admission_gb": NEED_GB,
    }
