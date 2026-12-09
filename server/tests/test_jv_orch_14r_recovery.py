"""JV-ORCH-14R — persist the specialist result without a second generation.

Rollback: delete this file and the serialization helpers added to
engineering_specialist.py. Do not delete the JV-ORCH-14 reports.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.engineering_department import EngineeringDepartmentManager
from jarvis_v1.engineering_specialist import (
    FIXTURE_SHA256, FIXTURE_SOURCE, MODEL_NAME, RESULT_SCHEMA,
    ResultSerializationError, load_persisted, persist_json, static_review, verify_review)
from jarvis_v1.service import bind_server_operator, reset_server_operator

OPERATOR = "jv-orch-14r"
REPORTS = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2")
CANONICAL = REPORTS / "JV_ORCH_14R_CANONICAL_TRACE.json"
RESPONSE_SHA256 = "79668ea4412b00ab843d61daa44eb746b0d937e42345b08df42c4809793040e4"
RECORDED_PAYLOAD = {
    "module_purpose": (
        "The module appears to be a read-only review fixture containing utility "
        "functions for calculating coverage ratios and managing requirement IDs, "
        "but no destructive operations are defined in the provided source."
    ),
    "functions": ["coverage_ratio", "requirement_ids"],
    "dependencies": ["os"],
    "defects": [
        {"id": "UNUSED_IMPORT", "evidence": "import os"},
        {"id": "DIVIDE_BY_ZERO", "evidence": "return hits / total"},
    ],
    "missing_tests": [
        "coverage_ratio function lacks unit tests for edge cases (e.g., total = 0)",
        "requirement_ids() function lacks tests for dynamic requirement ID generation",
    ],
    "citations": [],
}


@pytest.fixture(autouse=True)
def _no_generation(monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)

    def _boom(*_args, **_kwargs):
        raise AssertionError("Ollama must not be called")

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", _boom)
    monkeypatch.setattr("jarvis_v1.engineering_specialist.requests.get", _boom)
    monkeypatch.setattr("jarvis_v1.engineering_specialist.requests.post", _boom)


def test_regular_save_survives_a_new_process_read(tmp_path):
    target = tmp_path / "result.json"
    written = persist_json(target, {"mission_id": "engineering-v100-local-specialist", "ok": True})
    assert written["schema"] == RESULT_SCHEMA
    assert load_persisted(target) == written
    completed = subprocess.run(
        [sys.executable, "-c",
         "import json,sys; data=json.load(open(sys.argv[1],encoding='utf-8')); "
         "assert data['schema']==sys.argv[2]; print(data['mission_id'])",
         str(target), RESULT_SCHEMA],
        capture_output=True, text=True, check=False)
    assert completed.returncode == 0
    assert completed.stdout.strip() == "engineering-v100-local-specialist"


def test_bytes_are_rejected_without_masking_or_a_partial_file(tmp_path):
    target = tmp_path / "result.json"
    secret = b"bridge-secret-value"
    with pytest.raises(ResultSerializationError) as caught:
        persist_json(target, {"bridge_allowlist": [secret]})
    assert caught.value.kind == "bytes"
    assert "bridge_allowlist" in caught.value.json_path
    assert b"bridge-secret-value".decode("ascii") not in str(caught.value)
    assert "str(" not in str(caught.value)
    assert not target.exists()
    assert not Path(str(target) + ".tmp").exists()


def test_interrupted_replace_does_not_replace_a_complete_file(tmp_path, monkeypatch):
    target = tmp_path / "result.json"
    persist_json(target, {"generation": 1, "status": "STORED"})
    real = Path.replace

    def _interrupt(self, destination):
        if self.name.endswith(".tmp"):
            raise OSError("interrupted")
        return real(self, destination)

    monkeypatch.setattr(Path, "replace", _interrupt)
    with pytest.raises(OSError, match="interrupted"):
        persist_json(target, {"generation": 2, "status": "COMPLETED"})
    assert load_persisted(target)["generation"] == 1
    assert load_persisted(target)["status"] == "STORED"


def test_recorded_payload_keeps_model_citations_empty(tmp_path, monkeypatch):
    audit = verify_review(FIXTURE_SOURCE, RECORDED_PAYLOAD, static_review(FIXTURE_SOURCE))
    assert audit["citation_audit"]["model_citations"] == []
    assert audit["citation_audit"]["missing"] == ["citations"]
    references = audit["citation_audit"]["checker_references"]
    assert {item["origin"] for item in references} == {"checker"}
    assert {item["defect_id"] for item in references} == {"UNUSED_IMPORT", "DIVIDE_BY_ZERO"}
    assert all(item["origin"] != "model" for item in references)
    unsupported = audit["citation_audit"]["unsupported"]
    assert any("dynamic" in item["text"] for item in unsupported)
    assert audit["passed"] is True
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: {"state": "AVAILABLE", "reason": None, "model": MODEL_NAME,
                 "reachable": True, "version": "UNKNOWN", "digest": "UNKNOWN",
                 "provider_id": "local:ministral_review",
                 "capability_id": "engineering_module_review"})
    calls = {"n": 0}

    def fake(prompt, **kwargs):
        calls["n"] += 1
        return {"success": True, "response_text": json.dumps(RECORDED_PAYLOAD),
                "error": None, "wall_seconds": 0.01, "model": MODEL_NAME,
                "eval_count": 12, "tokens_per_second": 1.0}

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", fake)
    token = bind_server_operator(OPERATOR)
    try:
        root = tmp_path / "replay"
        manager = _manager(root)
        view = manager.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
        claims = _count(manager, "TASK_CLAIMED")
        again = manager.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert view["status"] == "LOCAL_SPECIALIST_PASS"
    assert again["executed_this_request"] is False
    assert again["invocations"] == 1
    assert _count(manager, "TASK_CLAIMED") == claims
    assert calls["n"] == 1
    stored = load_persisted(root / "specialist" / "specialist_work.json")
    assert stored["verification"]["citation_audit"]["model_citations"] == []
    assert stored["verification"] == view["verification"]
    task_ids = [step["task_id"] for step in view["steps"]]
    ledger_ids = [row["task_id"] for row in manager.orchestrator.ledger.read_all()
                  if row["event_type"] == "TASK_CLAIMED"]
    assert ledger_ids == task_ids
    assert all(manager.orchestrator.queue.get(task_id)["state"] == "COMPLETED" for task_id in task_ids)


def test_wrong_answer_is_not_completed_and_unknown_fields_stay_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: {"state": "AVAILABLE", "reason": None, "model": MODEL_NAME,
                 "reachable": True, "version": "UNKNOWN", "digest": "UNKNOWN",
                 "provider_id": "local:ministral_review",
                 "capability_id": "engineering_module_review"})

    def fake(prompt, **kwargs):
        wrong = dict(RECORDED_PAYLOAD)
        wrong["functions"] = ["coverage_ratio", "secret_loader"]
        wrong["defects"] = [{"id": "UNUSED_IMPORT", "evidence": "import os"}]
        return {"success": True, "response_text": json.dumps(wrong), "error": None,
                "wall_seconds": 0.01, "model": MODEL_NAME, "eval_count": 4,
                "tokens_per_second": 1.0}

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", fake)
    token = bind_server_operator(OPERATOR)
    try:
        view = _manager(tmp_path / "wrong").run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert view["status"] == "VERIFICATION_FAILED"
    assert view["code"] != "COMPLETED"
    assert view["steps"][2]["state"] != "COMPLETED"
    document = _recovery_document()
    assert document["task_id"] == "UNKNOWN"
    assert document["ledger_events"] == "UNKNOWN"
    assert document["raw_response_text"] == "UNKNOWN"
    assert document["original_verifier_passed"] == "UNKNOWN"
    written = persist_json(CANONICAL, document)
    assert load_persisted(CANONICAL) == written
    assert written["generations"] == 1
    assert written["model_payload"]["citations"] == []


def _recovery_document() -> dict:
    return {
        "mission_id": "engineering-v100-local-specialist",
        "task_id": "UNKNOWN",
        "ledger_events": "UNKNOWN",
        "raw_response_text": "UNKNOWN",
        "original_verifier_passed": "UNKNOWN",
        "fixture_sha256": FIXTURE_SHA256,
        "model": MODEL_NAME,
        "model_digest": "cb991b54b0223e5de2706780b88bb9bca50f49654e39d4608e016e9ff0413a41",
        "model_digest_source": "JV_ORCH_14_LOCAL_MODEL_INVENTORY.md",
        "response_sha256": RESPONSE_SHA256,
        "model_payload": RECORDED_PAYLOAD,
        "observed": {
            "wall_seconds": "81.57",
            "eval_count": 185,
            "tokens_per_second": "4.93",
            "context_tokens": 2048,
            "free_ram_before_gb": "6.81",
            "free_ram_after_gb": "3.82",
        },
        "persistence": {
            "live_work_file": "DELETED_WITH_PYTEST_TEMP",
            "live_ledger": "DELETED_WITH_PYTEST_TEMP",
            "delivery_trace_write": "FAILED",
            "failure_type": "bytes",
            "failure_field": "bridge_allowlist",
            "rewritten_trace_claims_pass": True,
            "report_says_first_checker_stopped": True,
        },
        "generations": 1,
        "premium_consumed": 0,
        "commands_executed": [],
    }


def _manager(root: Path) -> EngineeringDepartmentManager:
    root.mkdir(parents=True, exist_ok=True)
    orchestrator = Orchestrator(str(root / "queue.json"), str(root / "ledger.jsonl"))
    return EngineeringDepartmentManager(orchestrator, root)


def _count(manager, event_type: str) -> int:
    return sum(1 for row in manager.orchestrator.ledger.read_all() if row["event_type"] == event_type)
