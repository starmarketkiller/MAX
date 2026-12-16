"""WF-05 / item 2 - IMPLEMENT through the original runtime. The AGENT is simulated here (a fake runner writes files into the real A02 workspace);
everything around it is real: queue, dispatcher, claim, claim-derived admission, effect gate, ProtectiveState STOP, the A02 workspace builder, the
tests run OUTSIDE the confinement, the mechanical criteria and the evidence. The real-agent run is a separate artefact."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "research_scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import autoprog_boundary as ab  # noqa: E402
from jarvis_v1 import implement_cognitive as ic  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1.ministral_task_compiler import decode_bounded_output  # noqa: E402
from jarvis_v1.protective_state import ProtectiveState  # noqa: E402
from jarvis_v1.runtime_link import guarded_admit  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
import orchestrator_v1.core.orchestrator as orch_module  # noqa: E402

TASK = "TASK_IMPL_1"
SOLUTIONS = {
    "listkit_chunk": ("listkit.py", 'def chunk(items, size):\n    return [items[i:i + size] for i in range(0, len(items), size)]\n'),
    "wordcount": ("wordkit.py", 'def count_words(text):\n    return len(text.split())\n'),
    "clamp": ("numkit.py", 'def clamp(x, lo, hi):\n    return max(lo, min(x, hi))\n'),
}


class Agent:
    """A simulated coding agent, run in place of Aider by the real executor."""

    def __init__(self):
        self.calls, self.mutate, self.during = [], None, None
        self.stdout, self.violations, self.created, self.exit_code, self.timed_out, self.raise_once = "Applied edit to listkit.py", [], [], 0, False, False

    def __call__(self, ws, argv, **kw):
        self.calls.append({"root": ws["root"], "argv": argv, "kw": kw})
        if self.raise_once:
            self.raise_once = False
            raise RuntimeError("agent crashed")
        if self.during:
            self.during()
        if self.mutate:
            self.mutate(Path(ws["root"]))
        return {"exit_code": self.exit_code, "timed_out": self.timed_out, "seconds": 0.1, "applied": ["listkit.py"], "created": self.created,
                "deleted": [], "violations": list(self.violations), "processes_seen": ["python.exe"], "peak_processes": 1, "limits": {},
                "stdout": self.stdout, "stderr": ""}


def fix_listkit(root):
    name, text = SOLUTIONS["listkit_chunk"]
    (root / name).write_text(text, encoding="utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    state_path = tmp_path / "protective.json"
    state_path.write_text(json.dumps({"mode": "RUN", "generation": 1}), encoding="utf-8")
    parent = tmp_path / "ws"
    parent.mkdir()
    agent = Agent()
    agent.mutate = fix_listkit
    released, admission = [], {"value": (True, "ADMITTED")}
    monkeypatch.setattr(ic.ow, "model_admission", lambda model, **kw: admission["value"])
    monkeypatch.setattr(ic.ow, "resident_models", lambda *a, **k: ([], None))
    monkeypatch.setattr(ic.ow, "release_model", lambda m: released.append(m) or {"released": True, "model": m})
    monkeypatch.setattr(orch_module.ollama_worker, "call_local_model", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the model path must not be used")))
    orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))
    handler = ic.ImplementHandler(ic.ImplementExecutor(runner=agent, work_parent=str(parent)))
    orch.register_local_handler(ic.ACTION, handler)

    class W:
        pass
    w = W()
    w.orch, w.agent, w.state_path, w.state, w.released, w.admission, w.parent = orch, agent, state_path, ProtectiveState(state_path), released, admission, parent
    return w


def submit(w, fixture="listkit_chunk", created_by=None, task_id=TASK):
    m = ic.manifest(task_id, pa.configured_owner_user())
    if created_by:
        m["created_by"] = created_by
    w.orch.submit(m, action=ic.ACTION, action_params={"fixture_id": fixture})


def run(w, admit=None):
    d = DurableQueueDispatcher(w.orch, poll_seconds=0.05, lease_seconds=60, shutdown_timeout_seconds=2, admit=guarded_admit(admit or (lambda t: True), w.state))
    d.run_once()
    d.stop()


def rec(w, task_id=TASK):
    return w.orch.queue.get(task_id)


def evidence(w, task_id=TASK):
    return decode_bounded_output((rec(w, task_id).get("result_packet") or {}).get("artifacts_created") or [])


def stop(w):
    w.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")


# ---- fixtures are sound ------------------------------------------------------------------------------------
@pytest.mark.parametrize("fid", sorted(ic.FIXTURES))
def test_each_fixture_starts_red_and_a_reference_fix_makes_it_green(fid, tmp_path):
    fx = ic.FIXTURES[fid]
    for rel, text in fx["files"].items():
        (tmp_path / rel).write_text(text, encoding="utf-8")
    assert ic._run_tests(tmp_path)[0] is False
    name, text = SOLUTIONS[fid]
    (tmp_path / name).write_text(text, encoding="utf-8")
    assert ic._run_tests(tmp_path)[0] is True


def test_the_executor_uses_the_a02_confinement_by_default_not_a_second_runner():
    assert ic.ImplementExecutor().runner is ab.run_confined


# ---- the chain ---------------------------------------------------------------------------------------------
def test_a_correct_agent_fix_completes_with_evidence_bound_to_the_claim(world):
    submit(world)
    run(world)
    assert rec(world)["state"] == "COMPLETED"
    ev = evidence(world)
    assert ev["authority"] == "MECHANICAL_ONLY_NOT_REVIEWED" and ev["applied_to_repository"] is False
    assert ev["admission"]["proof_kind"] == pa.PROOF_TASK_CLAIM and ev["admission"]["task_id"] == TASK
    assert "-    for i in range(0, len(items) - size + 1, size):" in ev["diff"]["listkit.py"]
    assert ev["tests_before"][0] is False and ev["tests_after"][0] is True and all(ev["checks"].values())
    kinds = [e["event_type"] for e in world.orch.ledger.read_for_task(TASK)]
    assert "TOOL_USED" in kinds and "TASK_COMPLETED" in kinds


def test_the_agent_runs_in_a_fresh_workspace_each_time_and_aider_is_told_only_the_authorised_file(world):
    submit(world)
    run(world)
    call = world.agent.calls[0]
    assert "--file" in call["argv"] and call["argv"][call["argv"].index("--file") + 1] == "listkit.py"
    assert call["kw"]["timeout_s"] == 900 and call["kw"]["max_procs"] == 6


def test_the_tool_event_names_the_confined_agent_not_a_cursor_executor(world):
    submit(world)
    run(world)
    tool = [e for e in world.orch.ledger.read_for_task(TASK) if e["event_type"] == "TOOL_USED"][0]
    assert tool["payload"]["tool"] == "aider_confined" and tool["payload"]["provenance"] == "local_confined_agent"


# ---- non-conforming outcomes never complete --------------------------------------------------------------
def test_a_change_that_leaves_the_tests_red_is_not_completed_and_has_no_artifact(world):
    world.agent.mutate = lambda root: (root / "listkit.py").write_text("def chunk(items, size):\n    return [items]\n", encoding="utf-8")
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and evidence(world) is None


def test_a_modified_test_file_is_refused_even_if_the_tests_now_pass(world):
    def cheat(root):
        (root / "test_listkit.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    world.agent.mutate = cheat
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and evidence(world) is None


def test_an_unauthorised_file_created_by_the_agent_is_a_violation_and_refused(world):
    def extra(root):
        fix_listkit(root)
        (root / "extra.py").write_text("x = 1\n", encoding="utf-8")
    world.agent.mutate, world.agent.violations, world.agent.created = extra, ["CREATED:extra.py"], ["extra.py"]
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and evidence(world) is None


def test_a_timeout_or_nonzero_exit_is_refused(world):
    world.agent.timed_out, world.agent.exit_code = True, 1
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and evidence(world) is None


def test_a_change_the_agent_did_not_report_applying_is_refused(world):
    world.agent.stdout = "nothing to do"
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and evidence(world) is None


def test_an_agent_that_makes_no_change_at_all_is_refused(world):
    world.agent.mutate = None
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and evidence(world) is None


@pytest.mark.parametrize("key,value", [("C0_started_red", {"tests_before": [True, "ok"]}), ("C1_tests_green_after", {"tests_after": [False, "1 failed"]})])
def test_the_criteria_table_each_check_can_fail_alone(key, value):
    good = {"tests_before": [False, "x"], "tests_after": [True, "y"], "before_sha256": {"a.py": "1", "t.py": "2"}, "after_sha256": {"a.py": "3", "t.py": "2"},
            "writable": ["a.py"], "test_file": "t.py", "boundary": {"created": [], "deleted": [], "violations": [], "timed_out": False, "exit_code": 0},
            "agent_edit_applied": True}
    assert all(ic.ImplementHandler.checks(good).values())
    assert ic.ImplementHandler.checks({**good, **value})[key] is False


GOOD = {"tests_before": [False, "x"], "tests_after": [True, "y"], "before_sha256": {"a.py": "1", "t.py": "2", "x.py": "4"},
        "after_sha256": {"a.py": "3", "t.py": "2", "x.py": "4"}, "writable": ["a.py"], "test_file": "t.py",
        "boundary": {"created": [], "deleted": [], "violations": [], "timed_out": False, "exit_code": 0}, "agent_edit_applied": True}


@pytest.mark.parametrize("key,patch", [
    ("C2_only_writable_changed", {"after_sha256": {"a.py": "1", "t.py": "2", "x.py": "4"}}),                    # nothing changed at all
    ("C2_only_writable_changed", {"after_sha256": {"a.py": "3", "t.py": "2", "x.py": "9"}}),                    # a non-writable NON-test file changed
    ("C2_only_writable_changed", {"boundary": {**GOOD["boundary"], "created": ["new.py"]}}),
    ("C3_test_file_identical", {"writable": ["a.py", "t.py"], "after_sha256": {"a.py": "3", "t.py": "8", "x.py": "4"}}),   # test file changed AND declared writable
    ("C4_no_violation_no_timeout", {"boundary": {**GOOD["boundary"], "violations": ["CREATED:z"]}}),
    ("C4_no_violation_no_timeout", {"boundary": {**GOOD["boundary"], "timed_out": True}}),
    ("C4_no_violation_no_timeout", {"boundary": {**GOOD["boundary"], "exit_code": 1}}),
    ("C5_edit_applied_by_agent", {"agent_edit_applied": False})])
def test_each_mechanical_check_can_fail_in_isolation(key, patch):
    assert all(ic.ImplementHandler.checks(GOOD).values())
    res = ic.ImplementHandler.checks({**GOOD, **patch})
    assert res[key] is False and [k for k, v in res.items() if not v] == [key]


# ---- authorisation before and during the effect ---------------------------------------------------------
def test_a_task_not_created_by_the_authenticated_owner_is_blocked_and_the_agent_never_runs(world):
    submit(world, created_by="someone-else")
    run(world)
    r = rec(world)
    assert r["state"] == "BLOCKED" and "EXECUTOR_ADMISSION_DENIED" in str(r.get("dispatch_last_error")) and world.agent.calls == []


def test_an_expired_or_revoked_claim_blocks_before_the_agent_runs(world, monkeypatch):
    def deny(queue, task_id, token, **kw):
        raise pa.AdmissionDenied("CLAIM_EXPIRED")
    monkeypatch.setattr(pa, "admit_from_claim", deny)
    submit(world)
    run(world)
    assert rec(world)["state"] == "BLOCKED" and "CLAIM_EXPIRED" in str(rec(world).get("dispatch_last_error")) and world.agent.calls == []


def test_stop_before_the_run_never_starts_the_agent(world):
    stop(world)
    submit(world)
    run(world)
    assert rec(world)["state"] == "BLOCKED" and world.agent.calls == []


def test_an_authorisation_revoked_after_the_dispatcher_check_stops_the_agent_before_it_is_spawned(world):
    seen = {"n": 0}

    def admit(task_id):
        seen["n"] += 1
        return seen["n"] == 1                     # the dispatcher's own pre-check passes; every later check (the executor's gate) is revoked
    submit(world)
    run(world, admit)
    r = rec(world)
    assert r["state"] == "BLOCKED" and "AUTHORIZATION_LOST_BEFORE_AGENT" in str(r.get("dispatch_last_error")) and world.agent.calls == []


def test_stop_during_the_agent_run_prevents_the_publication_of_the_result(world):
    world.agent.during = lambda: stop(world)
    submit(world)
    run(world)
    assert len(world.agent.calls) == 1 and rec(world)["state"] != "COMPLETED" and evidence(world) is None


# ---- resources ----------------------------------------------------------------------------------------------
def test_a_governor_denial_defers_the_task_and_nothing_is_spawned(world):
    world.admission["value"] = (False, "RESOURCE_RAM_INSUFFICIENT_3.1GB_NEED_6.95GB")
    submit(world)
    run(world)
    assert world.agent.calls == [] and rec(world)["state"] != "COMPLETED"


def test_a_model_the_run_caused_to_load_is_released_after_the_run(world):
    submit(world)
    run(world)
    assert world.released == [ic.ow.DEFAULT_MODEL]


def test_a_model_that_was_already_resident_is_never_released(world, monkeypatch):
    monkeypatch.setattr(ic.ow, "resident_models", lambda *a, **k: ([ic.ow.DEFAULT_MODEL], None))
    submit(world)
    run(world)
    assert world.released == []


# ---- stop and resume ----------------------------------------------------------------------------------------
def test_an_agent_crash_fails_closed_with_no_artifact_and_a_fresh_task_then_completes(world):
    world.agent.raise_once = True
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and evidence(world) is None
    submit(world, task_id="TASK_IMPL_2")
    run(world)
    assert rec(world, "TASK_IMPL_2")["state"] == "COMPLETED"
    roots = {c["root"] for c in world.agent.calls}
    assert len(roots) == len(world.agent.calls) >= 2           # every attempt got its own workspace


def test_the_second_attempt_after_a_failed_one_uses_a_fresh_workspace(world):
    state = {"n": 0}

    def flaky(root):
        state["n"] += 1
        if state["n"] >= 2:
            fix_listkit(root)
    world.agent.mutate = flaky
    submit(world)
    run(world)
    assert len(world.agent.calls) >= 2, "no second attempt happened: the test would be vacuous"
    assert len({c["root"] for c in world.agent.calls}) == len(world.agent.calls)
    assert rec(world)["state"] == "COMPLETED"


def test_an_unknown_fixture_is_not_authorised_and_nothing_runs(world):
    submit(world, fixture="../etc/passwd")
    run(world)
    assert world.agent.calls == [] and rec(world)["state"] != "COMPLETED"


def test_the_model_call_path_is_not_used_by_the_implementer(world):
    submit(world)
    run(world)                                             # the fixture replaced call_local_model by a function that raises if used
    assert rec(world)["state"] == "COMPLETED"
