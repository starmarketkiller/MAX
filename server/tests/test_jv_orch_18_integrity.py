"""JV-ORCH-18 — the three evidence-integrity repairs stay closed.

Rollback: revert engineering_specialist.py, engineering_router.py,
engineering_department.py, and test_jv_orch_16_routing.py to the JV-ORCH-17
behavior, then delete this file. Do not delete earlier reports.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.engineering_department import EngineeringDepartmentManager
from jarvis_v1.engineering_router import remember_decision, read_reusable, select_capability
from jarvis_v1.engineering_specialist import (
    FIXTURE_SHA256, FIXTURE_SOURCE, RESULT_CONTRACT_SCHEMA, RESULT_SCHEMA,
    deliver_result, payload_sha256, persist_json, reconcile_result, verify_review,
    static_review)
from jarvis_v1.service import bind_server_operator, reset_server_operator

OPERATOR = "jv-orch-18"
REPORTS = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2")
CONTRACT = REPORTS / "JV_ORCH_15_RESULT_CONTRACT.json"
ROUTER = Path(__file__).resolve().parents[1] / "jarvis_v1" / "engineering_router.py"
SERVER = Path(__file__).resolve().parents[1]
HISTORICAL = (
    CONTRACT,
    REPORTS / "JV_ORCH_17_FINDINGS.json",
    REPORTS / "JV_ORCH_16_ROUTING_TRACE.json",
)


@pytest.fixture(autouse=True)
def _operator(monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)

    def _boom(*_args, **_kwargs):
        raise AssertionError("a new model call is not authorized")

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", _boom)
    monkeypatch.setattr("jarvis_v1.engineering_specialist.run_specialist_mission", _boom)


def test_f01_a_different_source_does_not_pass(tmp_path):
    before = _historical()
    root = tmp_path / "f01"
    _write_contract(root, input_sha256=_sha(ROUTER), state="VERIFICATION_PENDING")
    recovered = reconcile_result(root)
    delivered = deliver_result(root)
    stored = json.loads((root / "specialist_result.json").read_text(encoding="utf-8"))
    assert recovered["code"] == "INPUT_MISMATCH"
    assert recovered["promoted"] is False
    assert recovered["model_called"] is False
    assert recovered["result"]["verifier_state"] == "VERIFIED_FAIL"
    assert recovered["result"]["verification"]["errors"] == ["INPUT_MISMATCH"]
    assert recovered["result"]["evidence"] is None
    assert stored["input_sha256"] == _sha(ROUTER)
    assert stored["input_sha256"] != FIXTURE_SHA256
    assert delivered["promoted"] is False
    assert delivered["code"] == "INPUT_MISMATCH"
    again = reconcile_result(root)
    assert again["result"]["verifier_state"] == "VERIFIED_FAIL"
    assert again["promoted"] is False
    assert _historical() == before


def test_f02_fail_remains_fail_across_router_store_ledger(tmp_path):
    root = tmp_path / "f02"
    path = _write_contract(root, input_sha256=FIXTURE_SHA256, state="VERIFIED_FAIL")
    before = path.read_bytes()
    reusable = read_reusable(path)
    chosen = select_capability(
        "module_review", free_ram_gb=8, provider_available=True,
        reuse=reusable, text_grants_permission=True)
    assert reusable["code"] == "VERIFIED_FAIL"
    assert reusable["verifier_state"] == "VERIFIED_FAIL"
    assert chosen["action"] == "stop"
    assert chosen["code"] == "VERIFIED_FAIL"
    assert chosen["verifier_state"] == "VERIFIED_FAIL"
    token = bind_server_operator(OPERATOR)
    try:
        manager = _manager(tmp_path / "route")
        first = manager.route(
            operator=OPERATOR, request_id="module_review", reuse_path=path,
            free_ram_gb=8, provider_available=True, allow_generation=True)
        second = manager.route(
            operator=OPERATOR, request_id="module_review", reuse_path=path,
            free_ram_gb=8, provider_available=True, allow_generation=True)
    finally:
        reset_server_operator(token)
    assert first["result_status"] == "VERIFIED_FAIL"
    assert first["result_status"] != "COMPLETED"
    assert first["executed"] is False
    assert first["model_calls"] == 0
    assert second["model_calls"] == 0
    events = [event for event in manager.orchestrator.ledger.read_all()
              if (event.get("payload") or {}).get("tool") == "engineering_route"]
    assert len(events) == 1
    assert events[0]["payload"]["code"] == "VERIFIED_FAIL"
    assert events[0]["payload"]["verifier_state"] == "VERIFIED_FAIL"
    assert path.read_bytes() == before
    recovered = reconcile_result(root)
    assert recovered["result"]["verifier_state"] == "VERIFIED_FAIL"
    assert recovered["promoted"] is False


def test_f03_incompatible_artifact_keeps_its_bytes(tmp_path):
    root = tmp_path / "f03"
    root.mkdir()
    target = root / "routing_decisions.json"
    raw = '{"schema":"not-the-routing-schema","marker":"KEEP"}\n'
    target.write_text(raw, encoding="utf-8")
    before = target.read_bytes()
    token = bind_server_operator(OPERATOR)
    try:
        view = _manager(root).route(
            operator=OPERATOR, request_id="repository_assessment", objective="Inventario.")
    finally:
        reset_server_operator(token)
    assert view["code"] == "SCHEMA_INCOMPATIBLE"
    assert view["executed"] is False
    assert view["model_calls"] == 0
    assert target.read_bytes() == before
    assert hashlib.sha256(before).hexdigest() == hashlib.sha256(target.read_bytes()).hexdigest()


def test_supported_schema_interrupted_write_and_two_writers(tmp_path, monkeypatch):
    root = tmp_path / "supported"
    root.mkdir()
    remember_decision(root, None, _decision("one"))
    original = (root / "routing_decisions.json").read_bytes()
    monkeypatch.setattr(
        "jarvis_v1.engineering_router.persist_json",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("interrupted replace")))
    with pytest.raises(OSError, match="interrupted replace"):
        remember_decision(root, None, _decision("two"))
    assert (root / "routing_decisions.json").read_bytes() == original
    monkeypatch.undo()
    left = tmp_path / "race"
    left.mkdir()
    errors = []

    def _write(name: str) -> None:
        try:
            remember_decision(left, None, _decision(name))
        except Exception as exc:  # pragma: no cover - the assertion reports it
            errors.append(exc)

    threads = [threading.Thread(target=_write, args=(name,)) for name in ("alpha", "beta")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    stored = json.loads((left / "routing_decisions.json").read_text(encoding="utf-8"))
    assert {item["decision_id"] for item in stored["decisions"]} == {"alpha", "beta"}
    assert persist_json(tmp_path / "legacy.json", {"note": "result-1"}, schema=RESULT_SCHEMA)["schema"] == RESULT_SCHEMA


def test_chain_keeps_pass_fail_unknown_and_rejects_bad_citations(tmp_path):
    passed = tmp_path / "pass"
    _write_contract(passed, input_sha256=FIXTURE_SHA256, state="VERIFICATION_PENDING")
    ok = reconcile_result(passed)
    assert ok["result"]["verifier_state"] == "VERIFIED_PASS"
    assert ok["model_called"] is False
    kept = tmp_path / "kept"
    _write_contract(kept, input_sha256=FIXTURE_SHA256, state="VERIFIED_PASS",
                    result_state="RESULT_DELIVERED")
    again = reconcile_result(kept)
    assert again["result"]["verifier_state"] == "VERIFIED_PASS"
    unknown = tmp_path / "unknown"
    _write_contract(unknown, input_sha256=FIXTURE_SHA256, state="VERIFICATION_UNKNOWN")
    unclear = reconcile_result(unknown)
    assert unclear["result"]["verifier_state"] == "VERIFICATION_UNKNOWN"
    assert unclear["promoted"] is False
    assert deliver_result(unknown)["promoted"] is False
    absent = tmp_path / "absent"
    document = _document(input_sha256=FIXTURE_SHA256, state="VERIFICATION_PENDING")
    document["input_sha256"] = ""
    _store(absent, document)
    assert reconcile_result(absent)["code"] == "SOURCE_ABSENT"
    altered = hashlib.sha256((FIXTURE_SOURCE + "\n").encode("utf-8")).hexdigest()
    shifted = tmp_path / "altered"
    _write_contract(shifted, input_sha256=altered, state="VERIFICATION_PENDING")
    assert reconcile_result(shifted)["code"] == "INPUT_MISMATCH"
    assert reconcile_result(shifted)["result"]["verifier_state"] == "VERIFIED_FAIL"
    payload = _document(input_sha256=FIXTURE_SHA256, state="VERIFICATION_PENDING")["model_payload"]
    payload = dict(payload)
    payload["citations"] = [{"line": 999, "text": "not a source line"}]
    cited = tmp_path / "citation"
    body = _document(input_sha256=FIXTURE_SHA256, state="VERIFICATION_PENDING")
    body["model_payload"] = payload
    body["output_sha256"] = payload_sha256(payload)
    _store(cited, body)
    judged = reconcile_result(cited)
    assert judged["result"]["verifier_state"] == "VERIFIED_FAIL"
    direct = verify_review(FIXTURE_SOURCE, payload, static_review(FIXTURE_SOURCE))
    assert direct["passed"] is False
    assert 999 in direct["bad_citations"]
    other = tmp_path / "capability"
    foreign = _document(input_sha256=FIXTURE_SHA256, state="VERIFICATION_PENDING")
    foreign["capability_id"] = "other_capability"
    _store(other, foreign)
    assert reconcile_result(other)["code"] == "CAPABILITY_MISMATCH"
    assert select_capability(
        "module_review", free_ram_gb=8, provider_available=True,
        reuse={"code": "VERIFIED_FAIL", "verifier_state": "VERIFIED_FAIL"})["action"] == "stop"
    assert select_capability(
        "protected_change", objective="Applica la correzione.",
        text_grants_permission=True)["executed"] is False


def test_failed_result_is_reread_by_a_new_process(tmp_path):
    root = tmp_path / "child"
    path = _write_contract(root, input_sha256=FIXTURE_SHA256, state="VERIFIED_FAIL")
    completed = subprocess.run(
        [sys.executable, "-c",
         "import json,sys; from pathlib import Path;"
         "from orchestrator_v1.core.orchestrator import Orchestrator;"
         "from jarvis_v1.engineering_router import read_reusable;"
         "print(json.dumps(read_reusable(Path(sys.argv[1]))))",
         str(path)],
        cwd=str(SERVER), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(SERVER)})
    assert completed.returncode == 0, completed.stderr
    reread = json.loads(completed.stdout)
    assert reread["code"] == "VERIFIED_FAIL"
    assert reread["verifier_state"] == "VERIFIED_FAIL"


def _manager(root: Path) -> EngineeringDepartmentManager:
    root.mkdir(parents=True, exist_ok=True)
    return EngineeringDepartmentManager(
        Orchestrator(str(root / "queue.json"), str(root / "ledger.jsonl")), root)


def _document(*, input_sha256: str, state: str, result_state: str | None = None) -> dict:
    document = json.loads(CONTRACT.read_text(encoding="utf-8"))
    document["input_sha256"] = input_sha256
    document["verifier_state"] = state
    document["result_state"] = result_state or state
    if isinstance(document.get("observation"), dict):
        document["observation"]["verified_outcome"] = state
    return document


def _store(root: Path, document: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "specialist_result.json"
    persist_json(path, document, schema=RESULT_CONTRACT_SCHEMA)
    return path


def _write_contract(root: Path, *, input_sha256: str, state: str, result_state: str | None = None) -> Path:
    return _store(root, _document(input_sha256=input_sha256, state=state, result_state=result_state))


def _decision(name: str) -> dict:
    return {
        "request_id": name,
        "decision_id": name,
        "category": "DETERMINISTIC",
        "action": "stop",
        "code": "SELECTED",
        "excluded": [],
        "reused": False,
        "invocation_id": None,
        "verifier_state": None,
        "model_calls": 0,
        "premium": 0,
        "text_authorized": False,
        "executed": False,
    }


def _historical() -> dict:
    return {path.name: _sha(path) for path in HISTORICAL}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
