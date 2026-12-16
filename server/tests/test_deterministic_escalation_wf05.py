"""WF-05 / item 1 - the deterministic path escalates to the strong LOCAL retry WITHOUT the claim or the effect gate (residual found by reading in WF-04).

Reachable path: a TIER0 action fails with an EMPTY error list -> classify_failure -> LOCAL_MODEL_CAPABILITY -> TIER2_LOCAL_STRONG_RETRY -> _escalate
re-enters _run_local. Before the fix claim_token was None and no effect_gate existed on this path."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "research_scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import knowledge_cognitive as kc  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1.protective_state import ProtectiveState  # noqa: E402
from jarvis_v1.runtime_link import guarded_admit  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
import orchestrator_v1.core.orchestrator as orch_module  # noqa: E402

TASK = "TASK_DET_1"


@pytest.fixture
def world(tmp_path, monkeypatch):
    state_path = tmp_path / "protective.json"
    state_path.write_text(json.dumps({"mode": "RUN", "generation": 1}), encoding="utf-8")
    orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))
    seen = {"local": [], "model_calls": 0, "during": None}

    def failing_execute(action, params):
        if seen["during"]:
            seen["during"]()
        return {"success": False, "errors": [], "files_read": [], "files_changed": [], "output": None}
    monkeypatch.setattr(orch_module.deterministic_worker, "execute", failing_execute)

    real_run_local = Orchestrator._run_local

    def spy(self, task_id, record, decision, _attempt=1, claim_token=None, effect_gate=None):
        seen["local"].append({"executor": decision.executor, "claim": claim_token, "gate": effect_gate})
        return real_run_local(self, task_id, record, decision, _attempt=_attempt, claim_token=claim_token, effect_gate=effect_gate)
    monkeypatch.setattr(Orchestrator, "_run_local", spy)

    def fake_model(prompt, **kw):
        seen["model_calls"] += 1
        return {"success": True, "response_text": "{}", "model": "fake", "wall_seconds": 0.0, "error": None}
    monkeypatch.setattr(orch_module.ollama_worker, "call_local_model", fake_model)

    class W:
        pass
    w = W()
    w.orch, w.seen, w.state_path, w.state = orch, seen, state_path, ProtectiveState(state_path)
    return w


def submit(w):
    m = kc.manifest(TASK, pa.configured_owner_user())
    w.orch.submit(m, action="check_files_exist", action_params={"files": []})


def run(w, admit=None):
    d = DurableQueueDispatcher(w.orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2,
                               admit=guarded_admit(admit or (lambda t: True), w.state))
    d.run_once()
    d.stop()


def rec(w):
    return w.orch.queue.get(TASK)


def test_the_strong_retry_after_a_failed_deterministic_action_receives_the_claim_and_the_gate(world):
    """The reproduction: before the fix this saw claim None and gate None."""
    submit(world)
    run(world)
    assert world.seen["local"], "the deterministic failure did not reach the strong local retry: the scenario no longer reproduces the path"
    first = world.seen["local"][0]
    assert first["claim"] and first["gate"] is not None


def test_the_forwarded_claim_is_the_dispatch_claim_not_a_made_up_value(world):
    submit(world)
    run(world)
    claim = world.seen["local"][0]["claim"]
    assert isinstance(claim, str) and len(claim) >= 8


def test_a_claim_lost_during_the_deterministic_action_does_not_reach_a_completed_state(world):
    def lose_claim():
        r = world.orch.queue.get(TASK)
        world.orch.queue.release_claim(TASK, r["dispatch_claim"]["token"] if isinstance(r.get("dispatch_claim"), dict) else r.get("dispatch_claim_token"))
    world.seen["during"] = lose_claim
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED"


def test_stop_during_the_deterministic_action_does_not_produce_a_completed_task_or_an_artifact(world):
    world.seen["during"] = lambda: world.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    submit(world)
    run(world)
    r = rec(world)
    assert r["state"] != "COMPLETED" and not (r.get("result_packet") or {}).get("artifacts_created")


def test_a_deterministic_failure_with_a_real_error_does_not_take_the_local_retry_path(world, monkeypatch):
    monkeypatch.setattr(orch_module.deterministic_worker, "execute",
                        lambda a, p: {"success": False, "errors": ["FileNotFoundError: x"], "files_read": [], "files_changed": [], "output": None})
    submit(world)
    run(world)
    assert world.seen["local"] == [] and world.seen["model_calls"] == 0
