"""TC-02 - the local-agent bridge path: authority at claim and at result, and a WAIT does not eat a bridge attempt. Real queue, real bridge; no model, no network."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import dispatch_admission as da  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1.free_coding_worker import FreeCodingWorkerHandler  # noqa: E402
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402

CAP = "complex_code_change"
BUSY = "RESOURCE_MODEL_IN_USE_ministral-3:3b"


def manifest(task_id, who):
    return {
        "task_id": task_id, "title": "Bridge bounded patch", "objective": "Update src/sample.py", "task_type": "CODE", "work_type": "complex_code",
        "priority": "NORMAL", "risk_level": "A1", "scientific_risk": "NONE", "code_risk": "HIGH", "financial_risk": "NONE",
        "required_capabilities": ["small_python_functions", "unit_test_writing"], "deterministic_tools_available": False, "repo_scope": "task-scoped",
        "files_allowed": ["src/sample.py"], "files_forbidden": [".env", "MQL5/**"], "dependencies": [], "blockers": [], "expected_artifacts": ["RESULT_PACKET_V1"],
        "success_criteria": ["bounded patch verified"], "verifier": "free_coding_worker_v1", "estimated_complexity": "SMALL", "estimated_runtime": "5m",
        "premium_allowed": False, "preferred_executor": "TIER2_LOCAL_STRONG", "fallback_executors": ["TIER4_CODEX"], "approval_required": "REVIEW_REQUIRED",
        "created_by": who, "created_at": datetime.now(timezone.utc).isoformat(), "tenant_id": "tenant-1", "account_scope_id": None,
    }


def build(tmp_path, admit=None):
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
    orch = Orchestrator(tmp_path / "queue.json", tmp_path / "ledger.jsonl")
    orch.register_local_handler("conversational_programming", FreeCodingWorkerHandler(project_root=project, workspace_root=tmp_path / "workspaces"))
    bridge = LocalAgentBridgeV1(orch, state_path=tmp_path / "bridge.json", secret="s" * 48, admit=admit)
    orch.set_local_bridge(bridge)
    bridge.heartbeat("pc-1", [CAP])
    return orch, bridge


def waiting(orch, task_id, who=None):
    orch.submit(manifest(task_id, who or "jarvis:" + pa.configured_owner_user()), action="conversational_programming",
                action_params={"execution_plan": {"intent": "PATCH"}, "test_commands": []})
    assert orch.process_task(task_id)["state"] == "WAITING_PROVIDER"


def state(tmp_path, mode):
    p = tmp_path / "protective.json"
    p.write_text(json.dumps({"mode": mode, "generation": 1}), encoding="utf-8")
    return p


def job(bridge, task_id):
    return json.loads(Path(bridge.state_path).read_text(encoding="utf-8"))["jobs"][task_id]


# ---- a WAIT is not an attempt ----------------------------------------------------------------------------------------------
def test_repeated_waits_do_not_make_the_job_unclaimable(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_W")
    for i in range(4):                                   # MAX_ATTEMPTS is 2: before TC-02 the job was dead after the second wait
        claimed = bridge.claim("pc-1", [CAP])
        assert claimed is not None, f"claim #{i + 1} returned None: the job is stuck"
        out = bridge.report_failure("TASK_W", "pc-1", claimed["lease"]["token"], BUSY)
        assert out["admission"] == "WAIT" and out["retry_scheduled"] is True
    j = job(bridge, "TASK_W")
    assert j["status"] == "QUEUED" and j["attempts"] == 0 and j["waits"] == 4
    assert orch.queue.get("TASK_W")["state"] == "WAITING_PROVIDER"


def test_a_real_failure_is_still_bounded(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_F")
    first = bridge.claim("pc-1", [CAP])
    assert bridge.report_failure("TASK_F", "pc-1", first["lease"]["token"], "MODEL_CRASH")["retry_scheduled"] is True
    second = bridge.claim("pc-1", [CAP])
    assert bridge.report_failure("TASK_F", "pc-1", second["lease"]["token"], "MODEL_CRASH")["retry_scheduled"] is False
    assert job(bridge, "TASK_F")["status"] == "FAILED" and bridge.claim("pc-1", [CAP]) is None


def test_waits_do_not_hide_a_later_real_failure_budget(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_M")
    c = bridge.claim("pc-1", [CAP]); bridge.report_failure("TASK_M", "pc-1", c["lease"]["token"], BUSY)
    c = bridge.claim("pc-1", [CAP]); assert bridge.report_failure("TASK_M", "pc-1", c["lease"]["token"], "MODEL_CRASH")["retry_scheduled"] is True
    c = bridge.claim("pc-1", [CAP]); assert bridge.report_failure("TASK_M", "pc-1", c["lease"]["token"], "MODEL_CRASH")["retry_scheduled"] is False


# ---- authority at the bridge claim -------------------------------------------------------------------------------------------
def test_without_an_admit_the_bridge_behaves_as_before(tmp_path):
    orch, bridge = build(tmp_path)
    waiting(orch, "TASK_N", who="mallory")
    assert bridge.claim("pc-1", [CAP]) is not None       # no perimeter configured = the explicit rollback


def test_an_owner_task_is_handed_out_under_the_owner_admit(tmp_path):
    orch, bridge = build(tmp_path)
    bridge.admit = da.build_dispatch_admit(orch.queue, base=da.owner_admit(orch.queue))
    waiting(orch, "TASK_OK")
    assert bridge.claim("pc-1", [CAP])["task_id"] == "TASK_OK"


def test_a_task_of_another_author_is_never_handed_out(tmp_path):
    orch, bridge = build(tmp_path)
    bridge.admit = da.build_dispatch_admit(orch.queue, base=da.owner_admit(orch.queue))
    waiting(orch, "TASK_FOREIGN", who="mallory")
    assert bridge.claim("pc-1", [CAP]) is None
    assert job(bridge, "TASK_FOREIGN")["attempts"] == 0 and job(bridge, "TASK_FOREIGN")["status"] == "QUEUED"


def test_a_stop_set_after_dispatch_blocks_the_claim_and_a_run_releases_it(tmp_path):
    orch, bridge = build(tmp_path)
    path = state(tmp_path, "RUN")
    bridge.admit = da.build_dispatch_admit(orch.queue, state_path=path, base=da.owner_admit(orch.queue))
    waiting(orch, "TASK_S")
    path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    assert bridge.claim("pc-1", [CAP]) is None
    assert job(bridge, "TASK_S")["attempts"] == 0         # a refusal does not consume an attempt
    path.write_text(json.dumps({"mode": "RUN", "generation": 3}), encoding="utf-8")
    assert bridge.claim("pc-1", [CAP])["task_id"] == "TASK_S"


def test_a_failing_admit_is_a_refusal(tmp_path):
    orch, bridge = build(tmp_path)

    def broken(task_id):
        raise RuntimeError("unreadable")
    bridge.admit = broken
    waiting(orch, "TASK_B")
    assert bridge.claim("pc-1", [CAP]) is None


def test_the_admit_must_return_exactly_true(tmp_path):
    orch, bridge = build(tmp_path)
    bridge.admit = lambda task_id: "yes"
    waiting(orch, "TASK_T")
    assert bridge.claim("pc-1", [CAP]) is None


# ---- authority at the result ---------------------------------------------------------------------------------------------------
def test_a_stop_after_the_claim_refuses_the_result_and_nothing_is_accepted(tmp_path, monkeypatch):
    orch, bridge = build(tmp_path)
    path = state(tmp_path, "RUN")
    bridge.admit = da.build_dispatch_admit(orch.queue, state_path=path, base=da.owner_admit(orch.queue))
    waiting(orch, "TASK_R")
    claimed = bridge.claim("pc-1", [CAP])
    accepted = []
    monkeypatch.setattr(orch, "accept_local_bridge_result", lambda *a, **k: accepted.append(1))
    path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    with pytest.raises(PermissionError, match="authority withdrawn"):
        bridge.submit_result("TASK_R", "pc-1", claimed["lease"]["token"], "r1", "text", {})
    assert accepted == [] and job(bridge, "TASK_R")["status"] == "LEASED"


def test_the_result_is_accepted_while_the_authority_holds(tmp_path, monkeypatch):
    orch, bridge = build(tmp_path)
    bridge.admit = da.build_dispatch_admit(orch.queue, base=da.owner_admit(orch.queue))
    waiting(orch, "TASK_G")
    claimed = bridge.claim("pc-1", [CAP])
    def apply_with_receipt(task_id, **k):
        # TC-07: history - this stub used to return a bare dict, i.e. an effect with NO receipt, and the job still became COMPLETED. That is exactly what
        # TC-07 forbids (see the next test). The effect now writes the receipt the way the real orchestrator does: in the queue transition.
        orch.queue.transition(task_id, "COMPLETED", bridge_receipt=dict(k["receipt"], applied_state="COMPLETED"))
        return orch.queue.get(task_id)

    monkeypatch.setattr(orch, "accept_local_bridge_result", apply_with_receipt)
    out = bridge.submit_result("TASK_G", "pc-1", claimed["lease"]["token"], "r1", "text", {})
    assert out["state"] == "COMPLETED" and job(bridge, "TASK_G")["status"] == "COMPLETED"


def test_an_effect_without_a_receipt_is_not_completed_even_while_the_authority_holds(tmp_path, monkeypatch):
    orch, bridge = build(tmp_path)
    bridge.admit = da.build_dispatch_admit(orch.queue, base=da.owner_admit(orch.queue))
    waiting(orch, "TASK_G")
    claimed = bridge.claim("pc-1", [CAP])
    monkeypatch.setattr(orch, "accept_local_bridge_result", lambda *a, **k: {"state": "REVIEW_REQUIRED"})
    with pytest.raises(PermissionError, match="no matching receipt"):
        bridge.submit_result("TASK_G", "pc-1", claimed["lease"]["token"], "r1", "text", {})
    assert job(bridge, "TASK_G")["status"] == "FINALIZING"


# ---- owner_admit itself -----------------------------------------------------------------------------------------------------------
def test_owner_admit_requires_the_waiting_state_and_a_known_task(tmp_path):
    orch, _ = build(tmp_path)
    admit = da.owner_admit(orch.queue)
    assert admit("NOPE") is False
    orch.submit(manifest("TASK_Q", "jarvis:" + pa.configured_owner_user()), action="conversational_programming", action_params={})
    assert orch.queue.get("TASK_Q")["state"] == "QUEUED" and admit("TASK_Q") is False
    waiting(orch, "TASK_P")
    assert admit("TASK_P") is True


def test_off_removes_the_bridge_perimeter_explicitly(tmp_path):
    orch, _ = build(tmp_path)
    assert da.build_dispatch_admit(orch.queue, mode="off", base=da.owner_admit(orch.queue)) is None


# ---- app.py wires it (static) ----------------------------------------------------------------------------------------------------
def test_app_builds_the_bridge_with_an_admit():
    import ast
    tree = ast.parse((SERVER / "app.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "LocalAgentBridgeV1"]
    assert len(calls) == 1
    kw = {k.arg: k.value for k in calls[0].keywords}
    assert getattr(kw.get("admit"), "id", None) == "JARVIS_BRIDGE_ADMIT"
    assert "JARVIS_BRIDGE_ADMIT = build_dispatch_admit(JARVIS_SERVICE.queue, base=owner_admit(JARVIS_SERVICE.queue))" in (SERVER / "app.py").read_text(encoding="utf-8")
