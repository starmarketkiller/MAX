"""TC-03 - (1) parked waits are resumed by the production dispatcher (the policy existed, app.py never passed it); (2) the rollback `off` never removes the owner STOP."""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import ollama_worker as ow  # noqa: E402
from jarvis_v1 import dispatch_admission as da  # noqa: E402
from jarvis_v1 import implement_cognitive as ic  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402

BUSY = "RESOURCE_MODEL_IN_USE_ministral-3:3b"


@pytest.fixture
def orch(tmp_path):
    return Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))


def submit(orch, task_id, who=None):
    orch.submit(ic.manifest(task_id, who or pa.configured_owner_user()), action="implement_fix", action_params={"fixture_id": "listkit_chunk"})


def park(orch, task_id, who=None):
    submit(orch, task_id, who)
    orch._defer_for_resource(task_id, BUSY)
    record = orch.queue.get(task_id)
    assert record["state"] == "BLOCKED" and record["block"]["reason"] == "RESOURCE"


def run_once(orch, *, admit=None, policy=None):
    d = DurableQueueDispatcher(orch, poll_seconds=0.05, lease_seconds=60, shutdown_timeout_seconds=2, admit=admit, policy=policy)
    d.run_once()
    d.stop()


def state(tmp_path, mode):
    p = tmp_path / "protective.json"
    p.write_text(json.dumps({"mode": mode, "generation": 1}), encoding="utf-8")
    return p


# ---- parked waits are resumed --------------------------------------------------------------------------------------------------
def test_without_a_policy_a_parked_task_never_resumes(orch, monkeypatch):
    """The gap, pinned: app.py used to build the dispatcher with no policy, so nothing ever called evaluate()."""
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(ow, "model_admission", lambda model, **k: (True, "OK"))
    park(orch, "TASK_P0")
    for _ in range(3):
        run_once(orch)
    assert calls == [] and orch.queue.get("TASK_P0")["state"] == "BLOCKED"


def test_with_the_policy_a_parked_task_resumes_when_the_resource_allows(orch, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: calls.append(task_id))
    monkeypatch.setattr(ow, "model_admission", lambda model, **k: (True, "OK"))
    park(orch, "TASK_P1")
    run_once(orch, policy=NonBlockingPolicy(orch.queue, orch.ledger))
    assert calls == ["TASK_P1"]


def test_with_the_policy_a_parked_task_stays_parked_while_the_resource_does_not_allow(orch, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: calls.append(task_id))
    monkeypatch.setattr(ow, "model_admission", lambda model, **k: (False, "RESOURCE_RAM_INSUFFICIENT_3.1GB_NEED_6.95GB"))
    park(orch, "TASK_P2")
    for _ in range(3):
        run_once(orch, policy=NonBlockingPolicy(orch.queue, orch.ledger))
    assert calls == [] and orch.queue.get("TASK_P2")["state"] == "BLOCKED"


def test_an_unmeasurable_resource_does_not_resume(orch, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: calls.append(task_id))
    monkeypatch.setattr(ow, "model_admission", lambda model, **k: (False, "RESOURCE_RAM_UNMEASURABLE"))
    park(orch, "TASK_P3")
    run_once(orch, policy=NonBlockingPolicy(orch.queue, orch.ledger))
    assert calls == []


def test_a_resumed_task_still_has_to_pass_the_authority_check(orch, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: calls.append(task_id))
    monkeypatch.setattr(ow, "model_admission", lambda model, **k: (True, "OK"))
    park(orch, "TASK_P4")
    run_once(orch, policy=NonBlockingPolicy(orch.queue, orch.ledger), admit=da.build_dispatch_admit(orch.queue, state_path=state(tmp_path, "STOP")))
    assert calls == [] and orch.queue.get("TASK_P4")["dispatch_last_error"] == "AUTHORIZATION_PERIMETER"


def test_a_policy_failure_never_stops_the_dispatcher(orch, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: calls.append(task_id))

    class Broken:
        def evaluate(self):
            raise RuntimeError("policy down")
    submit(orch, "TASK_P5")
    run_once(orch, policy=Broken())
    assert calls == ["TASK_P5"]


# ---- the rollback `off` keeps the owner STOP ------------------------------------------------------------------------------------------
def test_off_with_a_configured_stop_is_a_stop_only_admit(orch, tmp_path):
    admit = da.build_dispatch_admit(orch.queue, mode="off", state_path=state(tmp_path, "STOP"))
    assert callable(admit) and admit("ANY") is False


def test_off_with_a_configured_run_admits_without_checking_authority(orch, tmp_path):
    admit = da.build_dispatch_admit(orch.queue, mode="off", state_path=state(tmp_path, "RUN"))
    assert admit("ANY_TASK_AT_ALL") is True


def test_off_with_an_unreadable_configured_state_is_a_stop(orch, tmp_path):
    assert da.build_dispatch_admit(orch.queue, mode="off", state_path=tmp_path / "absent.json")("T") is False


def test_off_without_a_configured_state_has_no_perimeter(orch, monkeypatch):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    assert da.build_dispatch_admit(orch.queue, mode="off") is None


def test_the_dispatcher_honours_a_stop_even_under_off(orch, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: calls.append(task_id))
    submit(orch, "TASK_O1")
    run_once(orch, admit=da.build_dispatch_admit(orch.queue, mode="off", state_path=state(tmp_path, "STOP")))
    assert calls == [] and orch.queue.get("TASK_O1")["state"] == "BLOCKED"


def test_the_bridge_honours_a_stop_even_under_off(tmp_path):
    admit = da.build_dispatch_admit(None, mode="off", base=da.owner_admit(None), state_path=state(tmp_path, "STOP"))
    assert admit("ANY") is False


# ---- app.py wiring (static) -----------------------------------------------------------------------------------------------------------
def app_tree():
    return (SERVER / "app.py").read_text(encoding="utf-8")


def test_app_passes_the_policy_to_the_main_dispatcher():
    tree = ast.parse(app_tree())
    [call] = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "DurableQueueDispatcher"]
    kw = {k.arg: k.value for k in call.keywords}
    assert isinstance(kw.get("policy"), ast.Call) and getattr(kw["policy"].func, "id", None) == "NonBlockingPolicy"


def test_app_reports_the_bridge_perimeter_in_the_dispatcher_status():
    assert '"bridge_admission": "ENFORCED" if JARVIS_BRIDGE_ADMIT is not None else "OFF_BY_OPERATOR"' in app_tree()
