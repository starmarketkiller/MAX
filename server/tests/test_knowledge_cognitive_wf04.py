"""WF-04 / Mission 1 - a read-only knowledge mission through the original path, with the runtime links under test.

The model is simulated here (no Ollama): what is qualified is the chain around it - admission derived from the claim, retrieval, the
mechanical oracle, the owner STOP before and at the effect, and the authorised evidence write. The real-model run is a separate artefact."""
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
from jarvis_v1.ministral_task_compiler import decode_bounded_output  # noqa: E402
from jarvis_v1.protective_state import ProtectiveState  # noqa: E402
from jarvis_v1.runtime_link import guarded_admit  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
import orchestrator_v1.core.orchestrator as orch_module  # noqa: E402
from research_intelligence_v1.memory import ResearchMemory  # noqa: E402

TASK = "TASK_KNOW_1"
NOTE = """---
epistemic: HYPOTHESIS
version: 3
---
# PC-OPT plan
- tip: 7c1de5f9
- status: PARTIAL
- owner_gate: pending
"""
OTHER = "# Unrelated\n- tip: aaaa0000\n- status: DONE\n"


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "know"
    notes = root / "vault" / "04-System"
    notes.mkdir(parents=True)
    (notes / "pc-opt-plan.md").write_text(NOTE, encoding="utf-8")
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(root))
    monkeypatch.delenv("NEXUS_ADMIN_USER", raising=False)
    state_path = tmp_path / "protective.json"
    state_path.write_text(json.dumps({"mode": "RUN", "generation": 1}), encoding="utf-8")
    memory = ResearchMemory(str(tmp_path / "memory.jsonl"))
    orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))
    handler = kc.KnowledgeAnswerHandler(memory=memory)
    orch.register_local_handler(kc.ACTION, handler)
    calls = []
    answer = {"text": json.dumps({"value": "7c1de5f9"}), "during": None}

    def fake_model(prompt, **kw):
        calls.append(prompt)
        if answer["during"]:
            answer["during"]()
        return {"success": True, "response_text": answer["text"], "model": "fake", "wall_seconds": 0.0, "error": None}
    monkeypatch.setattr(orch_module.ollama_worker, "call_local_model", fake_model)

    class W:
        pass
    w = W()
    w.root, w.notes, w.state_path, w.memory, w.orch, w.handler, w.calls, w.answer = root, notes, state_path, memory, orch, handler, calls, answer
    w.state = ProtectiveState(state_path)
    w.tmp = tmp_path
    return w


def submit(w, field="tip", query="pc-opt plan tip", created_by=None, task_id=TASK):
    m = kc.manifest(task_id, pa.configured_owner_user())
    if created_by:
        m["created_by"] = created_by
    w.orch.submit(m, action=kc.ACTION, action_params={"query": query, "field": field})


def run(w, admit=None):
    base = admit or (lambda task_id: True)
    d = DurableQueueDispatcher(w.orch, poll_seconds=0.05, lease_seconds=30, shutdown_timeout_seconds=2, admit=guarded_admit(base, w.state))
    d.run_once()
    d.stop()


def kinds(w, task_id=TASK):
    return [e["event_type"] for e in w.orch.ledger.read_for_task(task_id)]


def result(w, task_id=TASK):
    return decode_bounded_output((w.orch.queue.get(task_id).get("result_packet") or {}).get("artifacts_created") or [])


# ---- the oracle -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected,status", [
    ("- tip: 7c1de5f9", "7c1de5f9", "ORACLE_OK"), ("**tip**: `7c1de5f9`.", "7c1de5f9", "ORACLE_OK"),
    ("tip:    7C1DE5F9  ", "7c1de5f9", "ORACLE_OK"), ("nothing here", None, "RETRIEVAL_MISSED"),
    ("tip: a\ntip: b", None, "RETRIEVAL_AMBIGUOUS"), ("tip: a\n- tip: A", "a", "ORACLE_OK"),
    ("subtip: x", None, "RETRIEVAL_MISSED")])
def test_the_oracle_is_derived_from_the_source_text(text, expected, status):
    assert kc.derive_oracle([text], "tip") == (expected, status)


def test_the_expected_value_is_not_stored_in_the_task(world):
    submit(world)
    assert "7c1de5f9" not in json.dumps(world.orch.queue.get(TASK))          # the whole record: params, manifest, criteria


# ---- the chain ---------------------------------------------------------------------------------------------
def test_a_correct_answer_completes_with_an_admission_derived_from_the_claim_and_an_authorised_evidence_write(world):
    submit(world)
    run(world)
    rec = world.orch.queue.get(TASK)
    assert rec["state"] == "COMPLETED" and "TEST_PASSED" in kinds(world)
    out = result(world)
    assert out["oracle_status"] == "MATCH" and out["admission"]["proof_kind"] == pa.PROOF_TASK_CLAIM and out["admission"]["task_id"] == TASK
    assert out["evidence"]["written"] is True and out["evidence"]["source"].endswith("pc-opt-plan.md")
    record = world.memory.get(out["evidence"]["record_id"])
    assert record is not None
    import hashlib
    assert hashlib.sha256((world.notes / "pc-opt-plan.md").read_bytes()).hexdigest() == out["evidence"]["source_sha256"]
    assert len(world.calls) == 1 and "7c1de5f9" in world.calls[0]          # the model SEES the note; the oracle value is not handed over separately


def test_a_wrong_answer_is_not_completed_and_writes_no_evidence(world):
    world.answer["text"] = json.dumps({"value": "deadbeef"})
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] != "COMPLETED"
    assert world.memory.of_type("OBSERVATION") == [] and result(world) is None


def test_a_retrieval_miss_is_not_credited_to_the_model(world):
    submit(world, field="no_such_field")
    run(world)
    assert world.orch.queue.get(TASK)["state"] != "COMPLETED" and world.memory.of_type("OBSERVATION") == []


def test_conflicting_sources_are_ambiguous_not_guessed(world):
    (world.notes / "pc-opt-plan-b.md").write_text("# pc-opt plan\n- tip: 11112222\n", encoding="utf-8")
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] != "COMPLETED" and world.memory.of_type("OBSERVATION") == []


def test_a_task_not_owned_by_the_authenticated_owner_is_blocked_before_any_read(world, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the vault must not be read")
    monkeypatch.setattr(kc, "build_context_pack", boom)
    submit(world, created_by="jarvis:mallory")
    run(world)
    rec = world.orch.queue.get(TASK)
    assert rec["state"] == "BLOCKED" and "KNOWLEDGE_ADMISSION_DENIED" in str(rec.get("dispatch_last_error"))
    assert world.calls == [] and world.memory.of_type("OBSERVATION") == []


def test_a_claim_that_is_not_valid_denies_the_admission(world):
    from jarvis_v1.vault_context import SourceDenied  # noqa: F401
    submit(world)
    rec = world.orch.queue.claim_next("x", lease_seconds=30)
    with pytest.raises(pa.AdmissionDenied):
        pa.admit_from_claim(world.orch.queue, TASK, "wrong-token", kinds=("vault",))
    assert rec["dispatch_claim"]["token"]


# ---- the owner STOP -----------------------------------------------------------------------------------------
def test_stop_before_execution_blocks_the_task_and_the_model_is_never_called(world):
    world.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    submit(world)
    run(world)
    rec = world.orch.queue.get(TASK)
    assert rec["state"] == "BLOCKED" and rec.get("dispatch_last_error") == "AUTHORIZATION_PERIMETER"
    assert world.calls == [] and world.memory.of_type("OBSERVATION") == []


def test_stop_during_the_model_call_prevents_the_evidence_write(world):
    world.answer["during"] = lambda: world.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] != "COMPLETED"
    assert world.memory.of_type("OBSERVATION") == [] and result(world) is None
    assert len(world.calls) == 1                                           # the model ran: the STOP was caught at the effect, not before


def test_an_unreadable_protective_state_is_a_stop(world):
    world.state_path.write_text("not json", encoding="utf-8")
    submit(world)
    run(world)
    assert world.orch.queue.get(TASK)["state"] == "BLOCKED" and world.calls == []


@pytest.mark.parametrize("mode,base,expected", [("RUN", True, True), ("STOP", True, False), ("RUN", False, False), ("RUN", "yes", False)])
def test_guarded_admit_table(tmp_path, mode, base, expected):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"mode": mode, "generation": 1}), encoding="utf-8")
    assert guarded_admit(lambda t: base, ProtectiveState(p))("T") is expected


# ---- the evidence ---------------------------------------------------------------------------------------------
def test_the_canonical_memory_is_refused():
    class M:
        path = "C:/canon/memory.jsonl"
    with pytest.raises(ValueError):
        kc.KnowledgeAnswerHandler(memory=M(), canonical_memory_path="C:/canon/memory.jsonl")


def test_replaying_the_effect_does_not_duplicate_the_evidence(world):
    submit(world)
    run(world)
    rec = world.orch.queue.get(TASK)
    rec = dict(rec, retrieved=world.handler.retrieve_with_admission  # noqa: E501 - rebuild the same view the effect saw
               and {"notes": [{"source": "x", "sha256": "0" * 64, "snippet": "tip: 7c1de5f9"}], "admission": None})
    vr = world.handler.verify(rec, json.dumps({"value": "7c1de5f9"}))
    before = len(world.memory.of_type("OBSERVATION"))
    again = world.handler.apply(rec, vr)
    assert len(world.memory.of_type("OBSERVATION")) == before and again.artifacts_created


# ---- the escalated attempt keeps the claim and the effect gate (it used to drop both) ------------------------------
def sequence(world, texts, during=None):
    it = iter(texts)

    def fake(prompt, **kw):
        world.calls.append(prompt)
        step = len(world.calls)
        if during and step == len(texts):
            during()
        return {"success": True, "response_text": next(it), "model": "fake", "wall_seconds": 0.0, "error": None}
    orch_module.ollama_worker.call_local_model = fake


@pytest.fixture
def strong(world, monkeypatch):
    monkeypatch.setattr(world.handler, "retry_on_stronger_local", True, raising=False)
    monkeypatch.setattr(orch_module.ollama_worker, "call_local_model", orch_module.ollama_worker.call_local_model)   # restored at teardown
    return world


def test_an_escalated_attempt_keeps_the_claim_so_knowledge_admission_still_holds(strong):
    right, wrong = json.dumps({"value": "7c1de5f9"}), json.dumps({"value": "nope"})
    sequence(strong, [wrong, right])
    submit(strong)
    run(strong)
    assert "RETRY_STARTED" in kinds(strong)
    rec = strong.orch.queue.get(TASK)
    assert rec["state"] == "COMPLETED", " ".join([rec["state"], str(rec.get("dispatch_last_error"))] + kinds(strong))
    assert any(e["payload"].get("escalation") == "LOCAL_FAST->LOCAL_STRONG" for e in strong.orch.ledger.read_for_task(TASK) if e["event_type"] == "RETRY_STARTED")
    assert result(strong)["admission"]["proof_kind"] == pa.PROOF_TASK_CLAIM


def test_the_strong_retry_after_a_failed_task_keeps_the_claim_too(world):
    """The branch the real run took: retries exhausted -> TASK_FAILED -> LOCAL_FAST->LOCAL_STRONG, with no handler flag."""
    right, wrong = json.dumps({"value": "7c1de5f9"}), json.dumps({"value": "nope"})
    sequence(world, [wrong, wrong, right])
    submit(world)
    run(world)
    rec = world.orch.queue.get(TASK)
    assert rec["state"] == "COMPLETED", " ".join([rec["state"], str(rec.get("dispatch_last_error"))] + kinds(world))
    assert "TASK_FAILED" in kinds(world) and result(world)["admission"]["proof_kind"] == pa.PROOF_TASK_CLAIM


def test_a_stop_during_the_escalated_attempt_still_prevents_the_effect(strong):
    right, wrong = json.dumps({"value": "7c1de5f9"}), json.dumps({"value": "nope"})
    stop = lambda: strong.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")   # noqa: E731
    sequence(strong, [wrong, right], during=stop)
    submit(strong)
    run(strong)
    assert strong.orch.queue.get(TASK)["state"] != "COMPLETED"
    assert strong.memory.of_type("OBSERVATION") == [] and result(strong) is None


def _view(sha="0" * 64):
    return {"task_id": TASK, "action_params": {"field": "tip"},
            "retrieved": {"notes": [{"source": "x.md", "sha256": sha, "snippet": "tip: 7c1de5f9"}], "admission": None}}


def test_apply_writes_nothing_for_a_result_that_did_not_pass_the_oracle(world):
    rec = _view()
    vr = world.handler.verify(rec, json.dumps({"value": "wrong"}))
    assert vr.passed is False
    world.handler.apply(rec, vr)
    assert world.memory.of_type("OBSERVATION") == []


def test_apply_writes_nothing_without_a_source_digest_to_attach_as_provenance(world):
    rec = _view(sha=None)
    vr = world.handler.verify(rec, json.dumps({"value": "7c1de5f9"}))
    assert vr.passed is True
    out = world.handler.apply(rec, vr)
    assert world.memory.of_type("OBSERVATION") == [] and out.artifacts_created
