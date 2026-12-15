"""WF-04 / Mission 2 - the PROPOSE handler: confined authorised slices, a fixed mechanical rubric, claim-derived admission, owner STOP.
The model is simulated; the real-model run is a separate artefact."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "research_scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1 import propose_cognitive as pc  # noqa: E402
from jarvis_v1.ministral_task_compiler import decode_bounded_output  # noqa: E402
from jarvis_v1.protective_state import ProtectiveState  # noqa: E402
from jarvis_v1.runtime_link import guarded_admit  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
import orchestrator_v1.core.orchestrator as orch_module  # noqa: E402

TASK = "TASK_PROPOSE_1"
FAILURE = "FAILED tests/test_x.py::test_the_receipt_wait - AttributeError: 'str' object has no attribute 'with_name'"
GOOD = {"cause": "`ledger.path` is a `str` (os.fspath), and `with_name` exists only on Path objects",
        "fix": "wrap it: `Path(service.ledger.path).with_name(\"watcher.json\")` in the test",
        "risks": ["changing EventLedger.path to a Path would break the string concatenation self.path + '.append'"],
        "acceptance_tests": ["test_the_receipt_wait passes", "the ledger append tests still pass"]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "server" / "tests").mkdir(parents=True)
    (repo / "server" / "orchestrator_v1" / "core").mkdir(parents=True)
    (repo / "server" / "tests" / "test_x.py").write_text("\n".join("line %d" % i for i in range(1, 11)) + "\nheld = W(service.ledger.path.with_name('w'))\n", encoding="utf-8")
    (repo / "server" / "orchestrator_v1" / "core" / "ledger.py").write_text("class EventLedger:\n    def __init__(self, path):\n        self.path = os.fspath(path)\n", encoding="utf-8")
    (repo / ".env").write_text("X=1", encoding="utf-8")
    (tmp_path / "outside.py").write_text("a\nb\n", encoding="utf-8")           # a REAL file one level above the repository
    state_path = tmp_path / "protective.json"
    state_path.write_text(json.dumps({"mode": "RUN", "generation": 1}), encoding="utf-8")
    orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))
    handler = pc.ProposeFixHandler(repo)
    orch.register_local_handler(pc.ACTION, handler)
    answer = {"text": json.dumps(GOOD), "during": None}
    calls = []

    def fake(prompt, **kw):
        calls.append(prompt)
        if answer["during"]:
            answer["during"]()
        return {"success": True, "response_text": answer["text"], "model": "fake", "wall_seconds": 0.0, "error": None}
    monkeypatch.setattr(orch_module.ollama_worker, "call_local_model", fake)

    class W:
        pass
    w = W()
    w.repo, w.orch, w.handler, w.answer, w.calls, w.state_path, w.state = repo, orch, handler, answer, calls, state_path, ProtectiveState(state_path)
    return w


SLICES = [{"path": "server/tests/test_x.py", "start": 9, "end": 11}, {"path": "server/orchestrator_v1/core/ledger.py", "start": 1, "end": 3}]
NAMES = ("test_the_receipt_wait", "with_name")


def submit(w, slices=None, task_id=TASK):
    m = pc.manifest(task_id, pa.configured_owner_user())
    w.orch.submit(m, action=pc.ACTION, action_params={"failure": FAILURE, "slices": slices or SLICES, "must_name": list(NAMES)})


def run(w):
    d = DurableQueueDispatcher(w.orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2, admit=guarded_admit(lambda t: True, w.state))
    d.run_once()
    d.stop()


def out(w):
    return decode_bounded_output((w.orch.queue.get(TASK).get("result_packet") or {}).get("artifacts_created") or [])


# ---- confined slices ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("sl,reason", [
    ({"path": ".env", "start": 1, "end": 1}, "SLICE_DENIED_SENSITIVE_NAME"),
    ({"path": "server/tests/../../.env", "start": 1, "end": 1}, "SLICE_DENIED_SENSITIVE_NAME"),
    ({"path": "docs/x.md", "start": 1, "end": 2}, "SLICE_OUTSIDE_AUTHORISED_PREFIXES"),
    ({"path": "server/tests/../../../outside.py", "start": 1, "end": 2}, "SLICE_OUTSIDE_REPOSITORY"),
    ({"path": "server/tests/missing.py", "start": 1, "end": 2}, "SLICE_OUTSIDE_REPOSITORY"),
    ({"path": "server/tests/test_x.py", "start": 5, "end": 2}, "SLICE_RANGE_INVALID"),
    ({"path": "server/tests/test_x.py", "start": 1, "end": 500}, "SLICE_RANGE_INVALID")])
def test_a_slice_outside_the_authorised_perimeter_is_refused(world, sl, reason):
    with pytest.raises(pc.SliceDenied) as exc:
        pc.read_slices(world.repo, world.handler.allowed_prefixes, [sl])
    assert exc.value.reason == reason


def test_a_slice_carries_the_digest_of_what_was_read(world):
    got = pc.read_slices(world.repo, world.handler.allowed_prefixes, SLICES)
    import hashlib
    assert got[0]["sha256"] == hashlib.sha256(got[0]["text"].encode()).hexdigest() and "with_name" in got[0]["text"]


# ---- the fixed rubric -------------------------------------------------------------------------------------
MATERIAL = FAILURE + " ledger.path with_name self.path = os.fspath(path) EventLedger"


def test_a_good_proposal_satisfies_the_rubric():
    checks, extra = pc.rubric(GOOD, MATERIAL, must_name=NAMES)
    assert all(checks.values()), checks


@pytest.mark.parametrize("mutate,failed", [
    (lambda p: p.pop("risks"), "C1_schema"), (lambda p: p.update(risks="none"), "C1_schema"),
    (lambda p: p.update(cause="something is wrong with the path object"), "C2_cause_names_str_path_and_with_name"),
    (lambda p: p.update(fix="fix it"), "C3_fix_is_actionable"),
    (lambda p: p.update(fix="please make the necessary adjustments somewhere in the code"), "C3_fix_is_actionable"),   # long enough, names no mechanism
    (lambda p: p.update(fix="use Path(x)"), "C3_fix_is_actionable"),                                                   # names the mechanism, too short to act on
    (lambda p: p.update(risks=[]), "C4_risks_listed"), (lambda p: p.update(risks=["no"]), "C4_risks_listed"),
    (lambda p: p.update(acceptance_tests=["it works"]), "C5_acceptance_names_the_test"),
    (lambda p: p.update(cause="`ledger.path` is a `str` and `invented_helper` and `other_fake` are involved, with_name"), "C6_grounded")])

def test_each_rubric_check_can_fail_on_its_own(mutate, failed):
    p = json.loads(json.dumps(GOOD))
    mutate(p)
    checks, _ = pc.rubric(p, MATERIAL, must_name=NAMES)
    assert checks.get(failed) is False


def test_new_code_quoted_in_the_fix_is_not_penalised_as_ungrounded():
    p = json.loads(json.dumps(GOOD))
    p["fix"] = "use `Path(service.ledger.path).with_name('watcher.json')` and `brand_new_helper()`"
    assert pc.rubric(p, MATERIAL, must_name=NAMES)[0]["C6_grounded"] is True


def test_a_non_object_response_fails_the_schema_and_never_raises():
    assert pc.rubric(None, MATERIAL, must_name=NAMES)[0] == {"C1_schema": False}


# ---- the chain ---------------------------------------------------------------------------------------------
def test_a_conforming_proposal_completes_with_sources_and_a_claim_derived_admission(world):
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] == "COMPLETED"
    o = out(world)
    assert o["authority"] == "PRODUCER_RUBRIC_ONLY" and o["admission"]["proof_kind"] == pa.PROOF_TASK_CLAIM
    assert len(o["sources"]) == 2 and all(len(s["sha256"]) == 64 for s in o["sources"])
    assert "ledger.path" in world.calls[0] and "os.fspath" in world.calls[0]          # the model was shown the material


def test_the_prompt_does_not_contain_the_diagnosis_or_the_fix(world):
    submit(world)
    run(world)
    prompt = world.calls[0]
    assert "Path(" not in prompt and "is a `str`" not in prompt and "wrap" not in prompt.lower()


def test_a_non_conforming_proposal_is_not_completed_and_produces_no_artifact(world):
    world.answer["text"] = json.dumps({"cause": "unknown", "fix": "fix it", "risks": [], "acceptance_tests": []})
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] != "COMPLETED" and out(world) is None


def test_a_denied_slice_blocks_the_task_and_the_model_is_never_called(world):
    submit(world, slices=[{"path": ".env", "start": 1, "end": 1}])
    run(world)
    rec = world.orch.queue.get(TASK)
    assert rec["state"] == "BLOCKED" and "SLICE_DENIED_SENSITIVE_NAME" in str(rec.get("dispatch_last_error"))
    assert world.calls == [] and out(world) is None


def test_stop_before_execution_never_calls_the_model(world):
    world.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] == "BLOCKED" and world.calls == []


def test_stop_during_the_call_prevents_the_effect(world):
    world.answer["during"] = lambda: world.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] != "COMPLETED" and out(world) is None
