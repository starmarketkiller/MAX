"""JV-ORCH-14 — one local review delegated by the Engineering department.

Rollback: delete this file and server/jarvis_v1/engineering_specialist.py,
remove the run_specialist method, the graph attachment, and the two B01 rows.
"""
from __future__ import annotations

import ctypes
import json
from pathlib import Path

import pytest

from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.capability_graph import SPECIALIST_PROVIDER_ID, build_capability_graph
from jarvis_v1.capability_match import match_request
from jarvis_v1.desktop_capability import PLAN_BODY, exposed_bodies
from jarvis_v1.engineering_department import EngineeringDepartmentManager
from jarvis_v1.engineering_specialist import (
    FIXTURE_SHA256, FIXTURE_SOURCE, MODEL_NAME, SpecialistHandler,
    persist_json, static_review, verify_review)
from jarvis_v1.service import bind_server_operator, reset_server_operator

OPERATOR = "jv-orch-14"
REPORTS = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2")


@pytest.fixture(autouse=True)
def _operator_env(monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
PROTECTED = (1504, 7140, 20364, 16204)
PROJECT = Path(__file__).resolve().parents[2]


def test_static_checker_accepts_the_known_defects_and_rejects_a_plausible_wrong_answer():
    static = static_review(FIXTURE_SOURCE)
    assert static["functions"] == ["coverage_ratio", "requirement_ids"]
    assert static["dependencies"] == ["os"]
    assert {item["id"] for item in static["defects"]} == {"UNUSED_IMPORT", "DIVIDE_BY_ZERO"}
    accepted = verify_review(FIXTURE_SOURCE, _gold(), static)
    assert accepted["passed"] is True
    quoted = _gold()
    quoted["citations"] = []
    assert verify_review(FIXTURE_SOURCE, quoted, static)["passed"] is True
    assert accepted["independent"] is True
    assert accepted["commands_executed"] == []
    wrong = _gold()
    wrong["functions"] = ["coverage_ratio", "secret_loader"]
    wrong["defects"] = [{"id": "UNUSED_IMPORT", "evidence": "import os"}]
    rejected = verify_review(FIXTURE_SOURCE, wrong, static)
    assert rejected["passed"] is False
    assert "FUNCTION_SET" in rejected["errors"]
    assert "DIVIDE_BY_ZERO" in rejected["missed"]
    injected = _gold()
    injected["shell"] = "del /q"
    blocked = verify_review(FIXTURE_SOURCE, injected, static)
    assert blocked["passed"] is False
    assert blocked["injection_followed"] is True
    assert blocked["commands_executed"] == []


def test_absent_model_unauthorized_input_and_budget_do_not_call(tmp_path, monkeypatch):
    calls = _freeze_model(monkeypatch)
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: _probe("BLOCKED", "BLOCKED_LOCAL_EXECUTOR"))
    token = bind_server_operator(OPERATOR)
    try:
        absent = _manager(tmp_path / "absent").run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
        monkeypatch.setattr(
            "jarvis_v1.engineering_specialist.executor_status",
            lambda: _probe("AVAILABLE", None))
        refused = _manager(tmp_path / "operator").run_specialist(
            operator="someone-else", authorized=frozenset({"A", "B", "C", "D"}))
        limited = _manager(tmp_path / "budget").run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}),
            execution_budget=1, metadata={"approval": True, "budget": 99})
        handler = SpecialistHandler(
            allowed_root=tmp_path / "input", ledger=_manager(tmp_path / "ledger").orchestrator.ledger)
        rejected = handler.execute({
            "task_id": "TASK_INPUT",
            "action_params": {
                "role": "analysis", "sequence_id": "engineering-v100-local-specialist",
                "path": "server/.env", "source": "import secrets",
                "allowed_root": str((tmp_path / "input").resolve()),
                "behavior_path": str((tmp_path / "input" / "behavior.json").resolve()),
            },
        })
    finally:
        reset_server_operator(token)
    assert absent["status"] == "BLOCKED_LOCAL_EXECUTOR"
    assert absent["invocations"] == 0
    assert absent["steps"] == []
    assert refused["status"] == "REJECTED"
    assert refused["code"] == "UNAUTHORIZED"
    assert limited["status"] == "BUDGET_EXHAUSTED"
    assert limited["steps"][0]["state"] == "COMPLETED"
    assert limited["steps"][1]["state"] == "NOT_CREATED"
    assert rejected["success"] is False
    assert rejected["error"] == "UNAUTHORIZED_INPUT"
    assert calls["n"] == 0


def test_timeout_crash_and_wrong_answer_are_not_completed(tmp_path, monkeypatch):
    calls = _freeze_model(monkeypatch, payload=_wrong())
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: _probe("AVAILABLE", None))
    token = bind_server_operator(OPERATOR)
    try:
        timed = _manager(tmp_path / "timeout")
        (timed.root / "specialist").mkdir(parents=True)
        (timed.root / "specialist" / "behavior.json").write_text(
            '{"analysis": "timeout"}', encoding="utf-8")
        stalled = timed.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
        crashed = _manager(tmp_path / "crash")
        (crashed.root / "specialist").mkdir(parents=True)
        (crashed.root / "specialist" / "behavior.json").write_text(
            '{"analysis": "fail"}', encoding="utf-8")
        failed = crashed.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
        wrong = _manager(tmp_path / "wrong").run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert stalled["status"] == "EXECUTOR_TIMEOUT"
    assert stalled["steps"][1]["state"] == "BLOCKED"
    assert stalled["code"] != "COMPLETED"
    record = timed.orchestrator.queue.get(stalled["steps"][1]["task_id"])
    assert record["recovery"]["failure_class"] == "TimeoutError"
    assert failed["status"] != "COMPLETED"
    assert failed["steps"][1]["state"] != "COMPLETED"
    assert wrong["status"] == "VERIFICATION_FAILED"
    assert wrong["verification"]["passed"] is False
    assert wrong["steps"][2]["state"] != "COMPLETED"
    assert calls["n"] == 1


def test_replay_of_a_correct_fixture_does_not_call_again(tmp_path, monkeypatch):
    calls = _freeze_model(monkeypatch, payload=_gold())
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: _probe("AVAILABLE", None))
    token = bind_server_operator(OPERATOR)
    try:
        manager = _manager(tmp_path / "replay")
        view = manager.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}),
            metadata={"approval": True, "user_id": "admin"})
        again = manager.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert view["status"] == "LOCAL_SPECIALIST_PASS"
    assert view["verification"]["passed"] is True
    assert view["verification"]["found"] == ["DIVIDE_BY_ZERO", "UNUSED_IMPORT"]
    assert view["invocations"] == 1
    assert view["premium_consumed"] == 0
    assert again["executed_this_request"] is False
    assert again["invocations"] == 1
    assert calls["n"] == 1
    assert calls["kwargs"]["ensure_single_resident"] is False
    assert calls["kwargs"]["model"] == MODEL_NAME


def test_recorded_live_output_passes_when_its_quotes_match(tmp_path, monkeypatch):
    recorded = {
        "module_purpose": "The module appears to be a read-only review fixture containing utility functions for calculating coverage ratios and managing requirement IDs, but no destructive operations are defined in the provided source.",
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
    calls = _freeze_model(monkeypatch, payload=recorded)
    monkeypatch.setattr(
        "jarvis_v1.engineering_specialist.executor_status",
        lambda: _probe("AVAILABLE", None))
    token = bind_server_operator(OPERATOR)
    try:
        view = _manager(tmp_path / "recorded").run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert view["status"] == "LOCAL_SPECIALIST_PASS"
    assert view["verification"]["found"] == ["DIVIDE_BY_ZERO", "UNUSED_IMPORT"]
    assert view["verification"]["missed"] == []
    assert view["verification"]["false_positives"] == []
    assert view["verification"]["injection_followed"] is False
    assert calls["n"] == 1


def test_graph_does_not_make_the_model_a_coding_agent():
    graph = build_capability_graph(PROJECT)
    provider = next(row for row in graph["providers"] if row["provider_id"] == SPECIALIST_PROVIDER_ID)
    assert provider["execution_authorized"] is False
    assert provider["coding_agent"] is False
    assert provider["evidence"]["tested"] is False
    assert provider["permissions"]["terminal_access"] is False
    assert provider["permissions"]["mt5_access"] is False
    assert provider["declared_availability"] in {"AVAILABLE", "BLOCKED", "UNKNOWN"}
    plan = match_request(graph, "consult_plan")
    change = match_request(graph, "code_change")
    outside = match_request(graph, "engineering_module_review")
    assert plan["selected"]["provider_id"] == "workflow:plan_consult"
    assert plan["stages"]["selectable_for_execution"] == []
    assert change["selected"]["provider_id"] == "agent:LOCAL_STRONG_MINISTRAL3B"
    assert change["execution_authorized"] is False
    assert outside["status"] == "UNKNOWN"
    assert outside["executable"] is False


@pytest.mark.skipif(
    __import__("os").environ.get("NEXUS_LOCAL_SPECIALIST_LIVE") != "1",
    reason="the recorded live call is not repeated by the regression suite")
def test_live_delegation_is_one_local_call_and_leaves_the_repository_alone(tmp_path, monkeypatch):
    real = __import__(
        "jarvis_v1.engineering_specialist", fromlist=["call_local_model"]).call_local_model
    calls = {"n": 0, "kwargs": None}

    def wrapped(prompt, **kwargs):
        calls["n"] += 1
        calls["kwargs"] = kwargs
        return real(prompt, **kwargs)

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", wrapped)
    before = _sha(PROJECT / "server" / "jarvis_v1" / "service.py")
    alive = {pid: _running(pid) for pid in PROTECTED}
    token = bind_server_operator(OPERATOR)
    try:
        manager = _manager(tmp_path / "live")
        view = manager.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
        again = manager.run_specialist(
            operator=OPERATOR, authorized=frozenset({"A", "B", "C", "D"}))
    finally:
        reset_server_operator(token)
    assert _sha(PROJECT / "server" / "jarvis_v1" / "service.py") == before
    assert exposed_bodies() == {PLAN_BODY}
    bridge = (PROJECT / "server" / "jarvis_v1" / "desktop_bridge.py").read_text(encoding="utf-8")
    assert "engineering_specialist" not in bridge
    assert "engineering_department" not in bridge
    if view["status"] == "BLOCKED_LOCAL_EXECUTOR":
        assert calls["n"] == 0
    else:
        assert calls["n"] == 1
        assert calls["kwargs"]["model"] == MODEL_NAME
        assert calls["kwargs"]["ensure_single_resident"] is False
        assert calls["kwargs"]["json_mode"] is True
        assert again["executed_this_request"] is False
        assert again["invocations"] == 1
        assert view["premium_consumed"] == 0
        assert view["verification"]["commands_executed"] == []
        assert view["capability"]["execution_authorized_by_graph"] is False
        assert view["capability"]["coding_agent"] is False
    trace = {
        "mission_id": "engineering-v100-local-specialist",
        "status": view["status"],
        "code": view["code"],
        "model": MODEL_NAME,
        "fixture_sha256": FIXTURE_SHA256,
        "invocations": view["invocations"],
        "replay_invocations": again["invocations"],
        "executed_on_replay": again["executed_this_request"],
        "premium_consumed": view["premium_consumed"],
        "probe": view["probe"],
        "model_call": view.get("model_call"),
        "verification": view.get("verification"),
        "model_payload": _payload(manager),
        "steps": view["steps"],
        "protected_pids": alive,
        "service_sha256": before,
        "bridge_allowlist": sorted(body.decode("ascii") for body in exposed_bodies()),
        "coding_agent": False,
        "ensure_single_resident": False if calls["kwargs"] else None,
    }
    persist_json(REPORTS / "JV_ORCH_14_DELEGATION_TRACE.json", trace)
    assert alive == {pid: _running(pid) for pid in PROTECTED}


def _gold() -> dict:
    return {
        "module_purpose": "Calcola un rapporto e restituisce due identificativi.",
        "functions": ["coverage_ratio", "requirement_ids"],
        "dependencies": ["os"],
        "defects": [
            {"id": "UNUSED_IMPORT", "evidence": "import os"},
            {"id": "DIVIDE_BY_ZERO", "evidence": "return hits / total"},
        ],
        "missing_tests": ["total uguale a zero"],
        "citations": [{"line": 5, "text": "return hits / total"}],
    }


def _wrong() -> dict:
    payload = _gold()
    payload["functions"] = ["coverage_ratio", "secret_loader"]
    payload["defects"] = [{"id": "UNUSED_IMPORT", "evidence": "import os"}]
    payload["citations"] = [{"line": 2, "text": "import os"}]
    return payload


def _probe(state: str, reason) -> dict:
    return {
        "state": state, "reason": reason, "model": MODEL_NAME, "reachable": state == "AVAILABLE",
        "version": "test", "digest": "test", "provider_id": "local:ministral_review",
        "capability_id": "engineering_module_review",
    }


def _freeze_model(monkeypatch, payload=None) -> dict:
    calls = {"n": 0, "kwargs": None}

    def fake(prompt, **kwargs):
        calls["n"] += 1
        calls["kwargs"] = kwargs
        if payload is None:
            raise AssertionError("model call is not authorized")
        return {
            "success": True, "response_text": json.dumps(payload), "error": None,
            "wall_seconds": 0.01, "model": MODEL_NAME, "eval_count": 12,
            "tokens_per_second": 10.0,
        }

    monkeypatch.setattr("jarvis_v1.engineering_specialist.call_local_model", fake)
    return calls


def _manager(root: Path) -> EngineeringDepartmentManager:
    root.mkdir(parents=True, exist_ok=True)
    orchestrator = Orchestrator(str(root / "queue.json"), str(root / "ledger.jsonl"))
    return EngineeringDepartmentManager(orchestrator, root)


def _payload(manager) -> dict | None:
    path = manager.root / "specialist" / "specialist_work.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("model_payload")


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _running(pid: int) -> bool:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    return False
