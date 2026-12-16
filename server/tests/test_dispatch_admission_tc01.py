"""TC-01 - the main dispatcher carries an authorisation perimeter (VEGETA WF-05 finding on app.py). Real queue, real claims, real dispatcher; no model, no network."""
from __future__ import annotations

import ast
import json
import sys
import time
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import dispatch_admission as da  # noqa: E402
from jarvis_v1 import implement_cognitive as ic  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402


@pytest.fixture
def orch(tmp_path):
    return Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))


def submit(orch, task_id, who=None):
    orch.submit(ic.manifest(task_id, who or pa.configured_owner_user()), action="implement_fix", action_params={"fixture_id": "listkit_chunk"})


def claim(orch, lease=60):
    return orch.queue.claim_next("dispatcher-test", lease_seconds=lease)


# ---- the admit built from the claim ------------------------------------------------------------------------------
def test_an_owner_task_with_a_live_claim_is_admitted(orch):
    submit(orch, "TASK_OK")
    claim(orch)
    assert da.claim_admit(orch.queue)("TASK_OK") is True


def test_a_task_nobody_claimed_is_refused(orch):
    submit(orch, "TASK_Q")
    assert da.claim_admit(orch.queue)("TASK_Q") is False


def test_a_task_of_another_author_is_refused_even_with_a_live_claim(orch):
    submit(orch, "TASK_FOREIGN", who="mallory")
    claim(orch)
    assert da.claim_admit(orch.queue)("TASK_FOREIGN") is False


def test_an_unknown_task_is_refused(orch):
    assert da.claim_admit(orch.queue)("NOPE") is False


def test_an_expired_claim_is_refused(orch):
    submit(orch, "TASK_EXP")
    claim(orch, lease=1)
    time.sleep(1.3)
    assert da.claim_admit(orch.queue)("TASK_EXP") is False


def test_a_revoked_claim_is_refused(orch):
    submit(orch, "TASK_REV")
    claim(orch)
    admit = da.claim_admit(orch.queue)
    assert admit("TASK_REV") is True
    orch.queue.transition("TASK_REV", "BLOCKED", dispatch_last_error="x")        # the claim is gone with the task leaving the active states
    assert admit("TASK_REV") is False


def test_the_admit_re_verifies_the_proof_at_the_source_not_only_at_admission(orch, monkeypatch):
    """The full check is the contract: a principal that was admitted but no longer holds (claim released/expired between the two instants) must be refused."""
    class Stale:
        def check(self, **kw):
            assert kw.get("full") is True
            raise pa.AdmissionDenied("CLAIM_NO_LONGER_HELD")
    monkeypatch.setattr(pa, "admit_from_claim", lambda *a, **k: Stale())
    submit(orch, "TASK_STALE")
    claim(orch)
    assert da.claim_admit(orch.queue)("TASK_STALE") is False


def test_an_unreadable_queue_is_refused():
    class Broken:
        def get(self, task_id):
            raise OSError("unreadable")
    assert da.claim_admit(Broken())("T") is False


# ---- mode, STOP ------------------------------------------------------------------------------------------------------
def test_enforce_is_the_default_and_unknown_values_enforce(orch, monkeypatch):
    monkeypatch.delenv(da.MODE_ENV, raising=False)
    assert callable(da.build_dispatch_admit(orch.queue))
    monkeypatch.setenv(da.MODE_ENV, "maybe")
    assert callable(da.build_dispatch_admit(orch.queue))


def test_only_an_explicit_off_removes_the_perimeter(orch, monkeypatch):
    assert da.build_dispatch_admit(orch.queue, mode="off") is None
    monkeypatch.setenv(da.MODE_ENV, "OFF")
    assert da.build_dispatch_admit(orch.queue) is None


def state(tmp_path, mode):
    p = tmp_path / "protective.json"
    p.write_text(json.dumps({"mode": mode, "generation": 1}), encoding="utf-8")
    return p


def test_a_configured_stop_refuses_an_otherwise_valid_task(orch, tmp_path):
    submit(orch, "TASK_S")
    claim(orch)
    assert da.build_dispatch_admit(orch.queue, state_path=state(tmp_path, "STOP"))("TASK_S") is False
    assert da.build_dispatch_admit(orch.queue, state_path=state(tmp_path, "RUN"))("TASK_S") is True


def test_a_configured_but_unreadable_state_is_a_stop(orch, tmp_path):
    submit(orch, "TASK_U")
    claim(orch)
    assert da.build_dispatch_admit(orch.queue, state_path=tmp_path / "absent.json")("TASK_U") is False


def test_without_a_configured_state_there_is_no_stop(orch, monkeypatch):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    submit(orch, "TASK_N")
    claim(orch)
    assert da.build_dispatch_admit(orch.queue)("TASK_N") is True


def test_the_state_path_can_come_from_the_environment(orch, tmp_path, monkeypatch):
    submit(orch, "TASK_E")
    claim(orch)
    monkeypatch.setenv(da.STATE_ENV, str(state(tmp_path, "STOP")))
    assert da.build_dispatch_admit(orch.queue)("TASK_E") is False


# ---- through the real dispatcher -------------------------------------------------------------------------------------
def run_once(orch, admit):
    d = DurableQueueDispatcher(orch, poll_seconds=0.05, lease_seconds=60, shutdown_timeout_seconds=2, admit=admit)
    d.run_once()
    d.stop()


def test_the_dispatcher_blocks_a_foreign_task_before_any_execution(orch, monkeypatch):
    calls = []
    monkeypatch.setattr(orch, "process_task", lambda *a, **k: calls.append((a, k)))
    submit(orch, "TASK_F", who="mallory")
    run_once(orch, da.build_dispatch_admit(orch.queue))
    r = orch.queue.get("TASK_F")
    assert calls == [] and r["state"] == "BLOCKED" and r["dispatch_last_error"] == "AUTHORIZATION_PERIMETER"


def test_the_dispatcher_runs_an_owner_task_and_hands_it_an_effect_gate(orch, monkeypatch):
    seen = []

    def process(task_id, **k):                      # the gate is asked WHILE the task is being processed (afterwards the dispatcher has released the claim)
        seen.append((bool(k.get("claim_token")), callable(k.get("effect_gate")), k["effect_gate"]()))
    monkeypatch.setattr(orch, "process_task", process)
    submit(orch, "TASK_O")
    run_once(orch, da.build_dispatch_admit(orch.queue))
    assert seen == [(True, True, True)]


def test_the_effect_gate_closes_when_the_authority_is_withdrawn_after_start(orch, monkeypatch, tmp_path):
    path = state(tmp_path, "RUN")
    seen = []

    def process(task_id, **k):
        seen.append(k["effect_gate"]())
        path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")        # withdrawn AFTER the task started
        seen.append(k["effect_gate"]())
    monkeypatch.setattr(orch, "process_task", process)
    submit(orch, "TASK_W")
    run_once(orch, da.build_dispatch_admit(orch.queue, state_path=path))
    assert seen == [True, False]


# ---- app.py really passes it (static: importing the whole app is not needed to prove the wiring) -----------------------
def test_app_builds_the_main_dispatcher_with_an_admit():
    tree = ast.parse((SERVER / "app.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "DurableQueueDispatcher"]
    assert len(calls) == 1
    keywords = {k.arg: k.value for k in calls[0].keywords}
    assert "admit" in keywords and getattr(keywords["admit"], "id", None) == "JARVIS_DISPATCH_ADMIT"


def test_app_derives_that_admit_from_the_canonical_builder_and_reports_the_mode():
    source = (SERVER / "app.py").read_text(encoding="utf-8")
    assert "JARVIS_DISPATCH_ADMIT = build_dispatch_admit(JARVIS_SERVICE.queue)" in source
    assert '"OFF_BY_OPERATOR"' in source and '"ENFORCED"' in source
