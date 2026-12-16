"""TC-02 - what happens AFTER a refusal (retry) and what the explicit rollback `off` really lets through (pinned, so changing it is a conscious act)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import dispatch_admission as da  # noqa: E402
from jarvis_v1 import implement_cognitive as ic  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from orchestrator_v1.core.blocked_policy import NonBlockingPolicy  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402


@pytest.fixture
def orch(tmp_path):
    return Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))


def submit(orch, task_id, who=None):
    orch.submit(ic.manifest(task_id, who or pa.configured_owner_user()), action="implement_fix", action_params={"fixture_id": "listkit_chunk"})


def run_once(orch, admit):
    d = DurableQueueDispatcher(orch, poll_seconds=0.05, lease_seconds=60, shutdown_timeout_seconds=2, admit=admit)
    d.run_once()
    d.stop()


def stop_file(tmp_path, mode):
    p = tmp_path / "protective.json"
    p.write_text(json.dumps({"mode": mode, "generation": 1}), encoding="utf-8")
    return p


# ---- retry after a refusal -------------------------------------------------------------------------------------------------------
def test_a_task_refused_by_stop_stays_blocked_and_is_not_resumed_by_the_policy(orch, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda *a, **k: calls.append(a))
    path = stop_file(tmp_path, "STOP")
    submit(orch, "TASK_R1")
    run_once(orch, da.build_dispatch_admit(orch.queue, state_path=path))
    record = orch.queue.get("TASK_R1")
    assert record["state"] == "BLOCKED" and record["dispatch_last_error"] == "AUTHORIZATION_PERIMETER" and calls == []
    path.write_text(json.dumps({"mode": "RUN", "generation": 2}), encoding="utf-8")           # STOP lifted
    outcome = NonBlockingPolicy(orch.queue).evaluate()
    assert "TASK_R1" in outcome["unresumable"] and outcome["resumed"] == []
    run_once(orch, da.build_dispatch_admit(orch.queue, state_path=path))
    assert calls == [] and orch.queue.get("TASK_R1")["state"] == "BLOCKED"                      # a refusal needs an explicit re-queue, never a silent retry


def test_a_foreign_task_refused_once_is_not_claimed_again_on_the_next_cycles(orch, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda *a, **k: calls.append(a))
    submit(orch, "TASK_R2", who="mallory")
    admit = da.build_dispatch_admit(orch.queue)
    for _ in range(3):
        run_once(orch, admit)
    assert calls == [] and orch.queue.get("TASK_R2")["state"] == "BLOCKED"
    events = [e["event_type"] for e in orch.ledger.read_for_task("TASK_R2")]
    assert events.count("TASK_BLOCKED") == 1                                                       # one refusal, no ledger flood


# ---- the explicit rollback `off`: what it lets through (characterisation of the risk) -------------------------------------------------
def test_off_lets_a_foreign_author_task_run_and_gives_no_effect_gate(orch, monkeypatch):
    seen = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: seen.append(k))
    submit(orch, "TASK_OFF", who="mallory")
    run_once(orch, da.build_dispatch_admit(orch.queue, mode="off"))
    assert len(seen) == 1 and seen[0].get("effect_gate") is None                                   # RISK pinned: no perimeter, no gate before an effect


def test_off_keeps_a_configured_stop_at_the_dispatcher(orch, tmp_path, monkeypatch):
    """TC-03 changed this on purpose: TC-02 pinned that `off` dropped the owner STOP (a risk). The rollback now removes the authority check only."""
    seen = []
    monkeypatch.setattr(orch, "process_task", lambda task_id, **k: seen.append(task_id))
    submit(orch, "TASK_OFFSTOP")
    run_once(orch, da.build_dispatch_admit(orch.queue, mode="off", state_path=stop_file(tmp_path, "STOP")))
    assert seen == [] and orch.queue.get("TASK_OFFSTOP")["state"] == "BLOCKED"


def test_the_default_is_enforced_even_with_a_stray_environment_value(orch, monkeypatch):
    monkeypatch.setenv(da.MODE_ENV, "0")                       # not the word `off`: still enforced
    assert callable(da.build_dispatch_admit(orch.queue))
    monkeypatch.setenv(da.MODE_ENV, " OFF ")                   # whitespace/case tolerated, and only this disables
    assert da.build_dispatch_admit(orch.queue) is None
