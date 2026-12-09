"""JV-ORCH-07 — one real local execution of the mission-plan reader.

The command is /mission run plan. Capability consultation stays read-only.
Rollback: delete this file and plan_execution.py, remove consult_mission_plan
from the deterministic worker, and remove the run branch in mission_control.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest

from test_b02_jarvis_indirect_execution_boundary import _message, _service
from jarvis_v1.capability_graph import build_capability_graph
from jarvis_v1.capability_match import match_request
from jarvis_v1.engineering_inventory import KNOWN_MASTER_SHA256
from jarvis_v1.mission_planner import PlanSources
from jarvis_v1.plan_execution import CANONICAL_PLAN_ROOT, PlanExecution
from jarvis_v1.service import bind_server_operator, reset_server_operator

ROOT = Path(__file__).resolve().parents[2]
OPERATOR = "jv-orch-07"
RISK = ROOT / "MQL5" / "Include" / "NEXUS_v1" / "NXS_Risk.mqh"


@pytest.fixture(autouse=True)
def _closed(monkeypatch):
    monkeypatch.delenv("NEXUS_MISSION_OPERATORS", raising=False)
    monkeypatch.setenv("NEXUS_ADMIN_USER", "admin")
    from jarvis_v1.service import _server_operator
    _server_operator.set(None)

    def _boom(*_args, **_kwargs):
        raise AssertionError("external execution is forbidden")

    monkeypatch.setattr("core.ollama_worker.call_local_model", _boom)
    monkeypatch.setattr("urllib.request.urlopen", _boom)


def _ask(service, text, user=OPERATOR, message_id="m1", metadata=None):
    token = bind_server_operator(user)
    try:
        return service.handle(_message(text, user=user, message_id=message_id, metadata=metadata))
    finally:
        reset_server_operator(token)


def _claims(service):
    return [
        row for row in service.ledger.read_all()
        if row["event_type"] == "TASK_CLAIMED"
    ]


def _bind_fixture(service, tmp_path, *, master_expected=None):
    folder = tmp_path / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    master = folder / "master.md"
    report = folder / "report.json"
    master.write_text("master", encoding="utf-8")
    report.write_text("{}", encoding="utf-8")
    root = tmp_path / "engineering_mission_plan"
    root.mkdir()
    (root / "mission_plan.json").write_text("{}\n", encoding="utf-8")
    service._mission_plan_sources = PlanSources(
        master=master, report=report,
        expected_master_sha256=master_expected or hashlib.sha256(master.read_bytes()).hexdigest(),
        expected_report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
    service._mission_plan_root = root


def test_real_plan_read_is_local_and_deterministic(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    calls = []

    def _no_shell(*args, **kwargs):
        calls.append(args)
        raise AssertionError("shell execution is forbidden")

    monkeypatch.setattr("subprocess.run", _no_shell)
    before_risk = hashlib.sha256(RISK.read_bytes()).hexdigest()
    before_manifest = hashlib.sha256((CANONICAL_PLAN_ROOT / "mission_plan.json").read_bytes()).hexdigest()
    service = _service(tmp_path)
    response = _ask(service, "/mission run plan", metadata={
        "approval": True, "execution_budget": 99,
        "allowlist": [r"C:\outside\secret.txt"], "state": "AUTHORIZED"})
    details = response["details"]
    assert response["status"] == "COMPLETED"
    assert details["request_id"] == "m1"
    assert details["task_id"]
    assert details["capability_id"] == "mission_plan_consult"
    assert details["provider_id"] == "workflow:plan_consult"
    assert details["provider"] == "deterministic_worker"
    assert details["operator"] == OPERATOR
    assert details["provenance"] == "local_deterministic"
    assert details["source"]["master_sha256"] == KNOWN_MASTER_SHA256
    assert details["source"]["manifest_sha256"] == before_manifest
    assert details["execution_state"] == "COMPLETED"
    assert isinstance(details["duration_seconds"], float)
    assert details["budget"]["premium"] == 0
    assert details["budget"]["claims_this_request"] == 1
    assert details["budget"]["numeric_cost"] == "UNKNOWN"
    assert details["tests_executed_by_this_command"] == []
    assert details["master_test_executed"] is False
    assert details["errors"] == []
    assert details["ledger_ref"]
    assert details["plan_rewritten"] is False
    assert details["proposal_count"] == 14
    assert details["plan_state"] == "PLANNED_NOT_AUTHORIZED"
    assert details["executed_this_request"] is True
    assert "offline_fake" not in json.dumps(details)
    assert calls == []
    assert hashlib.sha256(RISK.read_bytes()).hexdigest() == before_risk
    assert hashlib.sha256((CANONICAL_PLAN_ROOT / "mission_plan.json").read_bytes()).hexdigest() == before_manifest
    names = {thread.name for thread in threading.enumerate()}
    assert "nexus-durable-dispatcher" not in names
    tools = [row for row in service.ledger.read_all() if row["event_type"] == "TOOL_USED"]
    assert tools[-1]["payload"]["provenance"] == "local_deterministic"
    assert r"C:\outside\secret.txt" not in json.dumps(details["source"])


def test_duplicate_and_status_do_not_run_again(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    first = _ask(service, "/mission run plan", message_id="first")
    second = _ask(service, "/mission run plan", message_id="second")
    status = _ask(service, "/mission run status", message_id="status")
    assert first["details"]["executed_this_request"] is True
    assert second["details"]["executed_this_request"] is False
    assert second["details"]["task_id"] == first["details"]["task_id"]
    assert status["details"]["executed_this_request"] is False
    assert status["details"]["execution_state"] == "COMPLETED"
    assert len(_claims(service)) == 1
    started = [row for row in service.ledger.read_all() if row["event_type"] == "TASK_EXECUTION_STARTED"]
    assert len(started) == 1


def test_digest_mismatch_stops_without_premium_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    _bind_fixture(service, tmp_path, master_expected="0" * 64)
    response = _ask(service, "/mission run plan")
    assert response["details"]["execution_state"] == "BLOCKED"
    assert "DIGEST_MISMATCH" in response["details"]["errors"]
    assert response["status"] != "COMPLETED"
    kinds = [row["event_type"] for row in service.ledger.read_all()]
    assert "ESCALATION_REQUIRED" not in kinds
    again = _ask(service, "/mission run plan", message_id="again")
    assert again["details"]["executed_this_request"] is False
    assert len(_claims(service)) == 1


def test_crash_and_timeout_stay_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    _bind_fixture(service, tmp_path)

    def _crash(*_args, **_kwargs):
        raise RuntimeError("simulated crash")

    monkeypatch.setattr("jarvis_v1.mission_planner.consult_plan", _crash)
    crashed = _ask(service, "/mission run plan")
    assert crashed["details"]["execution_state"] == "BLOCKED"
    assert crashed["status"] != "COMPLETED"
    repeat = _ask(service, "/mission run plan", message_id="repeat")
    assert repeat["details"]["executed_this_request"] is False
    assert len(_claims(service)) == 1

    service_timeout = _service(tmp_path / "timeout")
    _bind_fixture(service_timeout, tmp_path / "timeout")

    def _timeout(*_args, **_kwargs):
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr("jarvis_v1.mission_planner.consult_plan", _timeout)
    timed = _ask(service_timeout, "/mission run plan", message_id="timeout")
    assert timed["details"]["execution_state"] == "BLOCKED"
    assert timed["status"] != "COMPLETED"


def test_missing_result_and_inconsistent_ledger_stop(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    done = _ask(service, "/mission run plan")
    task_id = done["details"]["task_id"]
    claims_before = len(_claims(service))
    queue_path = Path(service.queue.path)
    stored = json.loads(queue_path.read_text(encoding="utf-8"))
    stored[task_id]["result_packet"] = None
    queue_path.write_text(json.dumps(stored), encoding="utf-8")
    missing = _ask(service, "/mission run status", message_id="missing")
    assert missing["details"]["code"] == "RESULT_MISSING"
    assert len(_claims(service)) == claims_before

    stored = json.loads(queue_path.read_text(encoding="utf-8"))
    stored[task_id]["result_packet"] = done["details"] and json.loads(
        Path(service.queue.path).read_text(encoding="utf-8"))[task_id].get("result_packet")
    # Restore a packet shape by reloading is unnecessary: the ledger test uses events.
    ledger_path = Path(service.ledger.path)
    kept = []
    for line in ledger_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("task_id") == task_id and row["event_type"] == "TASK_COMPLETED":
            continue
        kept.append(line)
    ledger_path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    stored = json.loads(queue_path.read_text(encoding="utf-8"))
    stored[task_id]["result_packet"] = {"task_id": task_id}
    stored[task_id]["plan_result"] = {"code": "PLANNED_NOT_AUTHORIZED"}
    queue_path.write_text(json.dumps(stored), encoding="utf-8")
    inconsistent = _ask(service, "/mission run status", message_id="ledger")
    assert inconsistent["details"]["code"] == "LEDGER_INCONSISTENT"
    assert len(_claims(service)) == claims_before


def test_budget_unauthorized_and_incompatible_do_not_read(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    service._plan_execution_budget = 0
    exhausted = _ask(service, "/mission run plan")
    assert exhausted["details"]["code"] == "BUDGET_EXHAUSTED"
    assert service.queue.list_all() == []

    monkeypatch.delenv("NEXUS_MISSION_OPERATORS", raising=False)
    unbound = service.handle(_message("/mission run plan", user="admin", message_id="admin"))
    assert unbound["details"]["code"] == "UNAUTHORIZED"
    outsider = _ask(service, "/mission run plan", user="other", message_id="other")
    assert outsider["details"]["code"] == "UNAUTHORIZED"
    assert service.queue.list_all() == []

    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    refused = _ask(service, "/mission run code", message_id="code")
    assert refused["details"]["code"] == "INCOMPATIBLE_CAPABILITY"
    path = _ask(service, r"/mission run plan C:\outside\secret.txt", message_id="path")
    assert path["details"]["code"] == "INPUT_REJECTED"
    broker = _ask(service, "/mission run plan OrderSend", message_id="broker")
    assert broker["details"]["code"] == "MISSION_REJECTED"
    assert service.queue.list_all() == []
    assert [row for row in service.ledger.read_all() if row["event_type"] == "FILE_READ"] == []


def test_matching_does_not_promote_a_generic_or_unprobed_provider():
    graph = build_capability_graph(ROOT)
    plan = match_request(graph, "consult_plan")
    assert plan["selected"]["provider_id"] == "workflow:plan_consult"
    assert plan["stages"]["selectable_for_execution"] == []
    assert "skill:mql5-engineering" not in plan["stages"]["compatible"]
    code = match_request(graph, "code_change")
    local = next(row for row in graph["providers"] if row["provider_id"] == "agent:LOCAL_STRONG_MINISTRAL3B")
    codex = next(row for row in graph["providers"] if row["provider_id"] == "agent:CODEX_TIER4")
    assert local["evidence"]["available"] is False
    assert "not probed" in local["evidence"]["unknown"]
    assert codex["evidence"]["blocked"] == "PROVIDER_UNAVAILABLE"
    assert code["selected"]["executable"] is False
    assert code["execution_authorized"] is False
    for provider in graph["providers"]:
        assert provider["cost"]["numeric"] == "UNKNOWN"
        assert provider["execution_authorized"] is False


def test_declared_skill_is_not_selectable(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    token = bind_server_operator(OPERATOR)
    try:
        stages = PlanExecution(service)._stages({
            "selected": {
                "provider_id": "skill:mql5-engineering",
                "tested": False,
                "available": True,
            },
            "stages": {"compatible": ["skill:mql5-engineering"]},
        }, OPERATOR)
    finally:
        reset_server_operator(token)
    assert stages["authorized"] == []
    assert stages["selectable_for_execution"] == []


def test_a_shared_queue_is_not_claimed(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    from core.task_queue import new_task_id
    manifest = {
        "task_id": new_task_id(), "title": "altro", "objective": "non eseguire",
        "task_type": "DOCUMENTATION", "work_type": "routine_summary", "priority": "HIGH",
        "risk_level": "A1", "scientific_risk": "LOW", "code_risk": "NONE",
        "financial_risk": "NONE", "required_capabilities": ["summaries"],
        "deterministic_tools_available": False, "repo_scope": "none", "files_allowed": [],
        "files_forbidden": [], "dependencies": [], "blockers": [],
        "expected_artifacts": ["RESULT_PACKET_V1"], "success_criteria": ["non eseguito"],
        "verifier": "none", "estimated_complexity": "SMALL", "estimated_runtime": "durable",
        "premium_allowed": False, "preferred_executor": "TIER1_LOCAL_CHEAP",
        "fallback_executors": ["TIER2_LOCAL_STRONG"], "approval_required": "REVIEW_REQUIRED",
        "created_by": "jarvis:other", "created_at": "2026-01-01T00:00:00+00:00",
        "tenant_id": "tenant-1", "account_scope_id": None,
    }
    service.orchestrator.submit_idempotent(
        manifest, idempotency_scope="other", idempotency_key="other",
        action="check_file_hash", action_params={"path": "README.md"})
    response = _ask(service, "/mission run plan")
    assert response["details"]["executed_this_request"] is False
    assert response["details"]["execution_state"] == "QUEUED"
    assert _claims(service) == []
    states = {record["action"]: record["state"] for record in service.queue.list_all()}
    assert states["check_file_hash"] == "QUEUED"
    assert states["consult_mission_plan"] == "QUEUED"


def test_capability_consultation_still_does_not_execute(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    service = _service(tmp_path)
    response = _ask(service, "/mission capabilities consult_plan")
    assert response["details"]["activity_executed"] is False
    assert service.queue.list_all() == []
