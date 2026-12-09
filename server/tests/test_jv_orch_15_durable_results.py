"""JV-ORCH-15 — durable specialist results without a new generation.

Rollback: delete this file and the result-contract helpers in
engineering_specialist.py. Do not delete JV-ORCH-14 or JV-ORCH-14R reports.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from orchestrator_v1.core.ledger import EventLedger
from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.desktop_capability import PLAN_BODY, exposed_bodies
from jarvis_v1.engineering_department import EngineeringDepartmentManager
from jarvis_v1.engineering_specialist import (
    FIXTURE_SHA256, MODEL_NAME, RESULT_CONTRACT_SCHEMA, RESULT_FILE,
    ResultSerializationError, build_result_contract, deliver_result,
    historical_jv_orch_14, load_persisted, payload_sha256, persist_json,
    persist_received, reconcile_result)
from jarvis_v1.service import bind_server_operator, reset_server_operator

OPERATOR = "jv-orch-15"
REPORTS = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2")
SERVER = Path(__file__).resolve().parents[1]
HISTORICAL = (
    REPORTS / "JV_ORCH_14_DELEGATION_TRACE.json",
    REPORTS / "JV_ORCH_14R_CANONICAL_TRACE.json",
    REPORTS / "JV_ORCH_14_ENGINEERING_SPECIALIST_REPORT.md",
    REPORTS / "JV_ORCH_14R_RECOVERY_REPORT.md",
)
RECORDED = {
    "module_purpose": "Read-only fixture.",
    "functions": ["coverage_ratio", "requirement_ids"],
    "dependencies": ["os"],
    "defects": [
        {"id": "UNUSED_IMPORT", "evidence": "import os"},
        {"id": "DIVIDE_BY_ZERO", "evidence": "return hits / total"},
    ],
    "missing_tests": ["total uguale a zero"],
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


def test_valid_document_roundtrips_and_bytes_are_rejected(tmp_path):
    contract = build_result_contract(
        task_id="TASK_FIXTURE", payload=RECORDED, output_sha=payload_sha256(RECORDED))
    assert contract["result_state"] == "RESULT_RECEIVED"
    written = persist_received(tmp_path, contract)
    assert written["schema"] == RESULT_CONTRACT_SCHEMA
    assert written["result_state"] == "RESULT_PERSISTED"
    assert load_persisted(tmp_path / RESULT_FILE, schema=RESULT_CONTRACT_SCHEMA) == written
    with pytest.raises(ResultSerializationError) as caught:
        persist_json(tmp_path / "bad.json", {"bridge_allowlist": [b"secret-value"]})
    assert caught.value.kind == "bytes"
    assert "secret-value" not in str(caught.value)
    assert not (tmp_path / "bad.json").exists()


def test_interruption_before_write_leaves_no_file_and_after_write_keeps_it(tmp_path):
    contract = _contract("TASK_GAP")
    with pytest.raises(OSError, match="before write"):
        persist_received(tmp_path / "before", contract, fault="before_write")
    assert not (tmp_path / "before" / RESULT_FILE).exists()
    with pytest.raises(OSError, match="after write"):
        persist_received(tmp_path / "after", contract, fault="after_write")
    kept = load_persisted(tmp_path / "after" / RESULT_FILE, schema=RESULT_CONTRACT_SCHEMA)
    assert kept["result_state"] == "RESULT_PERSISTED"
    assert kept["verifier_state"] == "VERIFICATION_PENDING"


def test_ledger_gaps_reconcile_once_and_replay_does_not_duplicate(tmp_path):
    root = tmp_path / "ledger"
    root.mkdir()
    ledger = EventLedger(str(root / "ledger.jsonl"))
    contract = _contract("TASK_LEDGER")
    persist_received(root, contract)
    assert _invocation_count(ledger, contract["invocation_id"]) == 0
    first = reconcile_result(root, ledger, task_id="TASK_LEDGER")
    assert first["code"] == "RECOVERED"
    assert first["ledger_appended"] is True
    assert first["model_called"] is False
    assert first["promoted"] is False
    second = reconcile_result(root, ledger, task_id="TASK_LEDGER")
    assert second["ledger_appended"] is False
    assert _invocation_count(ledger, contract["invocation_id"]) == 1
    delivered = deliver_result(root, ledger, task_id="TASK_LEDGER")
    again = deliver_result(root, ledger, task_id="TASK_LEDGER")
    assert delivered["promoted"] is True
    assert again["promoted"] is True
    assert _event_count(ledger, "RESULT_DELIVERED", contract["invocation_id"]) == 1


def test_bad_hash_and_foreign_schema_are_not_promoted(tmp_path):
    root = tmp_path / "hash"
    root.mkdir()
    contract = _contract("TASK_HASH")
    persist_received(root, contract)
    document = load_persisted(root / RESULT_FILE, schema=RESULT_CONTRACT_SCHEMA)
    document["output_sha256"] = "0" * 64
    persist_json(root / RESULT_FILE, document, schema=RESULT_CONTRACT_SCHEMA)
    mismatch = reconcile_result(root, None)
    assert mismatch["code"] == "HASH_MISMATCH"
    assert mismatch["promoted"] is False
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    persist_json(foreign / RESULT_FILE, {"mission_id": "other"}, schema="specialist-result-1")
    rejected = reconcile_result(foreign, None)
    assert rejected["code"] == "SCHEMA_INCOMPATIBLE"
    assert rejected["promoted"] is False
    missing = reconcile_result(tmp_path / "absent", None)
    assert missing["code"] == "ARTIFACT_MISSING"
    assert missing["promoted"] is False


def test_unknown_verifier_keeps_the_output_and_does_not_pass(tmp_path):
    root = tmp_path / "unknown"
    root.mkdir()
    contract = build_result_contract(
        task_id="TASK_UNKNOWN", payload=None, output_sha="UNKNOWN")
    persist_received(root, contract)
    recovered = reconcile_result(root, None)
    assert recovered["result"]["verifier_state"] == "VERIFICATION_UNKNOWN"
    assert recovered["promoted"] is False
    assert recovered["result"]["model_payload"] is None
    blocked = deliver_result(root, None)
    assert blocked["promoted"] is False
    assert blocked["code"] == "NOT_VERIFIED"


def test_recorded_result_is_recovered_by_a_new_process(tmp_path):
    before = {path.name: _sha(path) for path in HISTORICAL}
    root = tmp_path / "live"
    root.mkdir()
    ledger = EventLedger(str(root / "ledger.jsonl"))
    contract = _contract("TASK_RECORDED")
    persist_received(root, contract)
    completed = subprocess.run(
        [sys.executable, "-c",
         "import json,sys; from pathlib import Path;"
         "from orchestrator_v1.core.ledger import EventLedger;"
         "from jarvis_v1.engineering_specialist import reconcile_result;"
         "root=Path(sys.argv[1]);"
         "out=reconcile_result(root, EventLedger(str(root/'ledger.jsonl')));"
         "result=out['result'] or {};"
         "audit=result.get('evidence') or {};"
         "print(json.dumps({'code':out['code'],'promoted':out['promoted'],"
         "'model_called':out['model_called'],'verifier_state':result.get('verifier_state'),"
         "'model_citations':audit.get('model_citations'),"
         "'checker':[item.get('origin') for item in audit.get('checker_references') or []]}))",
         str(root)],
        cwd=str(SERVER), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(SERVER)})
    assert completed.returncode == 0, completed.stderr
    recovered = json.loads(completed.stdout)
    assert recovered["code"] == "RECOVERED"
    assert recovered["model_called"] is False
    assert recovered["promoted"] is False
    assert recovered["verifier_state"] == "VERIFIED_PASS"
    assert recovered["model_citations"] == []
    assert recovered["checker"] == ["checker", "checker"]
    delivered = deliver_result(root, ledger, task_id="TASK_RECORDED")
    assert delivered["promoted"] is True
    assert delivered["model_called"] is False
    trace = {
        "recovery": recovered,
        "delivery": delivered["code"],
        "generations_added": 0,
        "model": MODEL_NAME,
        "input_sha256": FIXTURE_SHA256,
        "historical": historical_jv_orch_14(),
    }
    persist_json(REPORTS / "JV_ORCH_15_RECOVERY_TRACE.json", trace, schema=RESULT_CONTRACT_SCHEMA)
    example = load_persisted(root / RESULT_FILE, schema=RESULT_CONTRACT_SCHEMA)
    example["preserved_observation"] = historical_jv_orch_14()
    persist_json(REPORTS / "JV_ORCH_15_RESULT_CONTRACT.json", example, schema=RESULT_CONTRACT_SCHEMA)
    reread = load_persisted(REPORTS / "JV_ORCH_15_RECOVERY_TRACE.json", schema=RESULT_CONTRACT_SCHEMA)
    assert reread["generations_added"] == 0
    assert reread["historical"]["verifier_state"] == "UNKNOWN"
    assert reread["historical"]["ledger_written"] is False
    assert {path.name: _sha(path) for path in HISTORICAL} == before
    assert exposed_bodies() == {PLAN_BODY}


def test_failed_verification_keeps_payload_and_mission_does_not_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: {"state": "AVAILABLE", "reason": None, "model": MODEL_NAME,
                 "reachable": True, "version": "UNKNOWN", "digest": "UNKNOWN",
                 "provider_id": "local:ministral_review",
                 "capability_id": "engineering_module_review"})
    wrong = dict(RECORDED)
    wrong["functions"] = ["coverage_ratio", "secret_loader"]
    wrong["defects"] = [{"id": "UNUSED_IMPORT", "evidence": "import os"}]

    def fake(prompt, **kwargs):
        return {"success": True, "response_text": json.dumps(wrong), "error": None,
                "wall_seconds": 0.01, "model": MODEL_NAME, "eval_count": 4,
                "tokens_per_second": 1.0}

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", fake)
    token = bind_server_operator(OPERATOR)
    try:
        view = _manager(tmp_path / "fail").run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert view["status"] == "VERIFICATION_FAILED"
    assert view["code"] != "COMPLETED"
    stored = load_persisted(tmp_path / "fail" / "specialist" / RESULT_FILE, schema=RESULT_CONTRACT_SCHEMA)
    assert stored["verifier_state"] == "VERIFIED_FAIL"
    assert stored["model_payload"]["functions"] == ["coverage_ratio", "secret_loader"]
    assert stored["result_state"] != "RESULT_DELIVERED"
    bridge = (SERVER / "jarvis_v1" / "desktop_bridge.py").read_text(encoding="utf-8")
    assert "engineering_specialist" not in bridge


def test_historical_helper_does_not_append_and_mission_interrupt_is_not_completed(tmp_path, monkeypatch):
    root = tmp_path / "history"
    root.mkdir()
    ledger = EventLedger(str(root / "ledger.jsonl"))
    assert historical_jv_orch_14()["ledger_written"] is False
    assert ledger.read_all() == []
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: {"state": "AVAILABLE", "reason": None, "model": MODEL_NAME,
                 "reachable": True, "version": "UNKNOWN", "digest": "UNKNOWN",
                 "provider_id": "local:ministral_review",
                 "capability_id": "engineering_module_review"})

    def fake(prompt, **kwargs):
        return {"success": True, "response_text": json.dumps(RECORDED), "error": None,
                "wall_seconds": 0.01, "model": MODEL_NAME, "eval_count": 4,
                "tokens_per_second": 1.0}

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", fake)
    mission = tmp_path / "cut"
    (mission / "specialist").mkdir(parents=True)
    (mission / "specialist" / "behavior.json").write_text(
        '{"result_fault": "before_write"}', encoding="utf-8")
    token = bind_server_operator(OPERATOR)
    try:
        view = _manager(mission).run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert view["status"] != "COMPLETED"
    assert view["status"] != "LOCAL_SPECIALIST_PASS"
    assert not (mission / "specialist" / RESULT_FILE).exists()


def _contract(task_id: str) -> dict:
    return build_result_contract(
        task_id=task_id, payload=RECORDED, output_sha=payload_sha256(RECORDED),
        model_digest="UNKNOWN", reused=True)


def _manager(root: Path) -> EngineeringDepartmentManager:
    root.mkdir(parents=True, exist_ok=True)
    orchestrator = Orchestrator(str(root / "queue.json"), str(root / "ledger.jsonl"))
    return EngineeringDepartmentManager(orchestrator, root)


def _invocation_count(ledger, invocation_id: str) -> int:
    return sum(1 for event in ledger.read_all()
               if (event.get("payload") or {}).get("invocation_id") == invocation_id)


def _event_count(ledger, event_type: str, invocation_id: str) -> int:
    return sum(1 for event in ledger.read_all()
               if event.get("event_type") == event_type
               and (event.get("payload") or {}).get("invocation_id") == invocation_id)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
