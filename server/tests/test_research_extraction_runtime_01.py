import json
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from test_durable_queue_dispatcher_v1 import build, manifest
from core.research_extraction_handler import ResearchExtractionHandler
from core.orchestrator import Orchestrator

LINES = ["Reuse the existing verifier.", "Review before execution."]
RESPONSE = json.dumps({"selections": [{"index": 0, "quote": LINES[0]}]})

def setup(tmp_path, state):
    o, _ = build(tmp_path)
    o.register_local_handler("research_extraction", ResearchExtractionHandler())
    task = "TASK_RESEARCH_EXTRACT"
    o.submit(manifest(task, deterministic_tools_available=False),
             action="research_extraction", action_params={"source_lines": LINES})
    o.queue.transition(task, "RUNNING")
    if state == "WAITING_PROVIDER":
        o.queue.transition(task, state)
    return o, task

@pytest.mark.parametrize("bridge", [False, True])
def test_runtime_persists_and_requires_review(tmp_path, bridge):
    o, task = setup(tmp_path, "WAITING_PROVIDER" if bridge else "RUNNING")
    if bridge:
        r = o.accept_local_bridge_result(task, executor="local", response_text=RESPONSE,
                                         verification={"passed": True}, bridge_id="synthetic")
    else:
        decision = SimpleNamespace(executor="local", agent={"model_or_runtime":"ministral-3:3b"})
        with patch("core.orchestrator.ollama_worker.resolve_model", return_value=("ministral-3:3b", None)), patch(
            "core.orchestrator.ollama_worker.call_local_model", return_value={"success": True, "model": "ministral-3:3b", "response_text": RESPONSE}):
            r = o._run_local(task, o.queue.get(task), decision)
    assert r["state"] == "WAITING_APPROVAL"
    assert r["approval_effect"] == "ACCEPT_ONLY"
    assert r["result_packet"]["confidence"] == "UNKNOWN"
    assert r["action_params"]["extraction"] == json.loads(RESPONSE)
    assert not r["action_params"]["execution_authorized"]
    events = o.ledger.read_for_task(task)
    assert sum(e["event_type"] == "APPROVAL_REQUIRED" for e in events) == 1
    assert not any(e["event_type"] == "TASK_COMPLETED" for e in events)
    reopened = Orchestrator(queue_path=o.queue.path, ledger_path=o.ledger.path)
    saved = reopened.queue.get(task)
    reopened.queue._check_proposal_integrity(saved)
    reopened.queue.decide_accept_only(task, "APPROVE")
    assert reopened.queue.claim_next("worker") is None
    with pytest.raises(AssertionError):
        reopened.process_task(task)

def test_invalid_bridge_response_not_persisted(tmp_path):
    o, task = setup(tmp_path, "WAITING_PROVIDER")
    with pytest.raises(AssertionError):
        o.accept_local_bridge_result(task, executor="local", response_text='{"selections":[{"index":0,"quote":"invented"}]}',
                                     verification={"passed": True}, bridge_id="synthetic")
    assert o.queue.get(task)["state"] == "WAITING_PROVIDER"
    assert not any(e["event_type"] == "APPROVAL_REQUIRED" for e in o.ledger.read_for_task(task))

def test_stale_snapshot_rejected(tmp_path):
    o, task = setup(tmp_path, "RUNNING")
    old = o.queue.get(task)
    vr = ResearchExtractionHandler().verify(old, RESPONSE)
    o.queue.annotate(task, diagnostic="changed")
    with pytest.raises(AssertionError, match="record changed"):
        o._finalize_research_extraction(old, vr, executor="local", tool_label="synthetic")
    assert o.queue.get(task)["state"] == "RUNNING"
