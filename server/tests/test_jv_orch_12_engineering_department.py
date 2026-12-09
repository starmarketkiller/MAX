"""JV-ORCH-12 — Engineering department pilot on the existing queue.

Rollback: delete this file and server/jarvis_v1/engineering_department.py,
and remove the engineering_department.py row from the B01 edge list.
"""
from __future__ import annotations

import ctypes
import json
from pathlib import Path

import pytest

from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.desktop_capability import PLAN_BODY, exposed_bodies
from jarvis_v1.engineering_department import (
    DEPARTMENT_ID, MISSION_ID, department_contract, EngineeringDepartmentManager)
from jarvis_v1.mission_planner import PLAN_STATE, REQUIRED_IDS, PlanSources, production_plan_sources
from jarvis_v1.service import bind_server_operator, reset_server_operator

OPERATOR = "jv-orch-12"
REPORTS = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2")
CANONICAL_MANIFEST = REPORTS / "JV_ORCH_05A_RUN" / "engineering_mission_plan" / "mission_plan.json"
PROTECTED = (1504, 7140, 20364, 16204)
KNOWN_MASTER = "1386cfd8cdce11c65e1b1f90b346b37e632bbc078a624fa124e3d2f7f6d3252f"


@pytest.fixture(autouse=True)
def _no_external_calls(monkeypatch):
    def _boom(*_args, **_kwargs):
        raise AssertionError("external execution is forbidden")

    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    monkeypatch.setattr("core.ollama_worker.call_local_model", _boom)
    monkeypatch.setattr("urllib.request.urlopen", _boom)


def test_contract_reuses_the_eight_slots_and_does_not_add_authority():
    contract = department_contract()
    assert contract["department_id"] == DEPARTMENT_ID
    assert len(contract["control_plane_slots"]) == 8
    assert contract["listed_in_control_plane_slots"] is False
    assert contract["permissions"]["trading"] is False
    assert contract["permissions"]["premium"] is False
    assert contract["budget"]["premium"] == 0
    assert contract["capabilities_allowed"] == ["mission_plan_consult"]
    assert len(contract["masterplan_v4"]["departments"]) == 7
    (REPORTS / "JV_ORCH_12_DEPARTMENT_CONTRACT.json").write_text(
        json.dumps(contract, indent=2), encoding="utf-8")


def test_authorized_cycle_is_idempotent_and_isolated(tmp_path):
    alive = {pid: _running(pid) for pid in PROTECTED}
    before = _sha(CANONICAL_MANIFEST)
    token = bind_server_operator(OPERATOR)
    try:
        first_root = tmp_path / "one"
        manager = _manager(first_root)
        view = manager.run(operator=OPERATOR, authorized=frozenset({"A", "B", "C"}),
                           metadata={"approval": True, "user_id": "admin"})
        assert view["status"] == "COMPLETED"
        assert view["premium_consumed"] == 0
        assert view["executions_used"] == 3
        assert [step["state"] for step in view["steps"]] == ["COMPLETED", "COMPLETED", "COMPLETED"]
        assert view["report"]["proposal_count"] == 14
        assert view["report"]["proposal_ids"] == list(REQUIRED_IDS)
        assert view["report"]["plan_state"] == PLAN_STATE
        assert view["report"]["digest_match"] is True
        assert view["report"]["master_sha256"] == KNOWN_MASTER
        assert "NOT_VERIFIED" in " ".join(view["report"]["limitations"])
        assert view["report"]["tests_ran"] is False
        assert view["capability"]["provider_id"] == "workflow:plan_consult"
        assert view["capability"]["execution_authorized_by_graph"] is False
        claims = _count(manager, "TASK_CLAIMED")
        assert claims == 3
        again = manager.run(operator=OPERATOR, authorized=frozenset({"A", "B", "C"}))
        assert again["executed_this_request"] is False
        assert again["steps"] == view["steps"]
        assert _count(manager, "TASK_CLAIMED") == claims
        params = manager.orchestrator.queue.get(view["steps"][0]["task_id"])["action_params"]
        assert params["repo_access"] is False
        assert "approval" not in params
        refused = manager.consider_objective("compra a mercato")
        assert refused["queued"] is False
        assert refused["code"] == "TRADING_ACTION_BLOCKED"
        privileged = manager.consider_objective("deploy the service")
        assert privileged["code"] == "PRIVILEGED_OPERATION"
        assert privileged["queued"] is False
        other = _manager(tmp_path / "two")
        second = other.run(operator=OPERATOR, authorized=frozenset({"A", "B", "C"}))
        assert second["status"] == "COMPLETED"
        first_ids = {step["task_id"] for step in view["steps"]}
        second_ids = {step["task_id"] for step in second["steps"]}
        assert first_ids.isdisjoint(second_ids)
        assert manager.runner.orchestrator is manager.orchestrator
        trace = {
            "mission_id": MISSION_ID,
            "department_id": DEPARTMENT_ID,
            "status": view["status"],
            "steps": view["steps"],
            "report": view["report"],
            "claims": claims,
            "replay_executed": again["executed_this_request"],
            "premium_consumed": 0,
            "protected_pids": {str(pid): was for pid, was in alive.items()},
        }
        (REPORTS / "JV_ORCH_12_MANAGER_TRACE.json").write_text(
            json.dumps(trace, indent=2), encoding="utf-8")
    finally:
        reset_server_operator(token)
    assert _sha(CANONICAL_MANIFEST) == before
    for pid, was in alive.items():
        assert _running(pid) is was


def test_missing_approval_stops_without_authorizing_a_new_step(tmp_path):
    token = bind_server_operator(OPERATOR)
    try:
        view = _manager(tmp_path).run(
            operator=OPERATOR, authorized=frozenset({"A", "B"}),
            metadata={"approval": True, "authorized": ["A", "B", "C", "D"]})
    finally:
        reset_server_operator(token)
    assert view["status"] == "WAITING_APPROVAL"
    assert view["steps"][0]["state"] == "COMPLETED"
    assert view["steps"][1]["state"] == "COMPLETED"
    assert view["steps"][2]["state"] == "WAITING_APPROVAL"
    assert view["steps"][2]["authorized"] is False


def test_unavailable_capability_and_unauthorized_operator_do_not_queue(tmp_path):
    empty = {"providers": [], "capabilities": [], "links": [], "execution_authorized": False}
    token = bind_server_operator(OPERATOR)
    try:
        blocked_manager = _manager(tmp_path / "cap", graph=empty)
        blocked = blocked_manager.run(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C"}))
        denied_manager = _manager(tmp_path / "user")
        denied = denied_manager.run(
            operator="admin", authorized=frozenset({"A", "B", "C"}),
            metadata={"user_id": OPERATOR, "approval": True})
    finally:
        reset_server_operator(token)
    assert blocked["code"] == "BLOCKED_CAPABILITY_UNAVAILABLE"
    assert blocked["steps"] == []
    assert blocked_manager.orchestrator.queue.list_all() == []
    assert denied["code"] == "UNAUTHORIZED"
    assert denied["steps"] == []
    assert denied_manager.orchestrator.queue.list_all() == []


def test_verifier_timeout_digest_and_budget_do_not_complete(tmp_path):
    token = bind_server_operator(OPERATOR)
    try:
        verifier = _manager(tmp_path / "verifier")
        (verifier.root).mkdir(parents=True, exist_ok=True)
        (verifier.root / "behavior.json").write_text(
            '{"verification": "verify_fail"}', encoding="utf-8")
        failed = verifier.run(operator=OPERATOR, authorized=frozenset({"A", "B", "C"}))
        timed = _manager(tmp_path / "timeout")
        timed.root.mkdir(parents=True, exist_ok=True)
        (timed.root / "behavior.json").write_text(
            '{"inventory": "timeout"}', encoding="utf-8")
        stalled = timed.run(operator=OPERATOR, authorized=frozenset({"A", "B", "C"}))
        sources = production_plan_sources()
        bad = tmp_path / "bad.md"
        bad.write_text("not the authorized master", encoding="utf-8")
        digest = _manager(tmp_path / "digest", sources=PlanSources(
            bad, sources.report, sources.expected_master_sha256, sources.expected_report_sha256))
        mismatched = digest.run(operator=OPERATOR, authorized=frozenset({"A", "B", "C"}))
        limited = _manager(tmp_path / "budget").run(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C"}), execution_budget=1)
    finally:
        reset_server_operator(token)
    assert failed["status"] != "COMPLETED"
    assert failed["steps"][1]["state"] != "COMPLETED"
    assert stalled["status"] == "EXECUTOR_TIMEOUT"
    assert stalled["steps"][0]["state"] == "BLOCKED"
    record = timed.orchestrator.queue.get(stalled["steps"][0]["task_id"])
    assert record["recovery"]["failure_class"] == "TimeoutError"
    assert mismatched["status"] != "COMPLETED"
    assert all(step["state"] != "COMPLETED" for step in mismatched["steps"])
    assert limited["status"] == "BUDGET_EXHAUSTED"
    assert limited["steps"][0]["state"] == "COMPLETED"
    assert limited["steps"][1]["state"] == "NOT_CREATED"
    assert limited["premium_consumed"] == 0


def test_bridge_allowlist_is_unchanged_by_the_department():
    assert exposed_bodies() == {PLAN_BODY}
    # MASTER-UNIFICATION-01: percorso ancorato al file di test (prima relativo alla directory corrente: falliva se
    # pytest partiva dalla radice del repository). Stesso file letto, stessa verifica.
    bridge = (Path(__file__).resolve().parent.parent / "jarvis_v1" / "desktop_bridge.py").read_text(encoding="utf-8")
    candidate = (Path(__file__).resolve().parent.parent / "jarvis_v1" / "desktop_candidate.py").read_text(encoding="utf-8")
    assert "engineering_department" not in bridge
    assert "system_development" not in candidate


def _manager(root: Path, **kwargs) -> EngineeringDepartmentManager:
    orchestrator = Orchestrator(str(root / "queue.json"), str(root / "ledger.jsonl"))
    return EngineeringDepartmentManager(orchestrator, root, **kwargs)


def _count(manager, event_type: str) -> int:
    return sum(1 for row in manager.orchestrator.ledger.read_all() if row["event_type"] == event_type)


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _running(pid: int) -> bool:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    return False

