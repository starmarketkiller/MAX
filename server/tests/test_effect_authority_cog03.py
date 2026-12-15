"""Cognitive Activation 03 / Mission C: authorisation at the moment of the EFFECT on the local (model) tiers, and an atomic claim-conditioned transition.
Three things are kept apart: the ACTION (inference), the PUBLICATION of the effect (handler.apply / proposal persistence) and the COMPLETION of the task.
Reproduced first on the unfixed tip: a claim released or a delegation revoked during inference still reached handler.apply and COMPLETED."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core.orchestrator import Orchestrator, LocalTaskHandler, VerifyResult, ApplyResult  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from core import ollama_worker  # noqa: E402
from test_orchestrator_v1_core import _manifest  # noqa: E402

TASK = "TASK_EFFECT_1"


class Handler(LocalTaskHandler):
    def __init__(self):
        self.applied = 0

    def build_prompt(self, task_record):
        return "x"

    def verify(self, task_record, response_text):
        return VerifyResult(passed=(response_text == "good"), errors=[] if response_text == "good" else ["bad"], is_logic_error=True)

    def apply(self, task_record, vr):
        self.applied += 1
        return ApplyResult(artifacts_created=["a.txt"])


class World:
    def __init__(self, tmp_path, monkeypatch, admit=None, replies=("good",)):
        self.orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
        self.queue, self.ledger = self.orch.queue, self.orch.ledger
        self.handler = Handler()
        self.orch.register_local_handler("cog03_effect", self.handler)
        self.dispatcher = DurableQueueDispatcher(self.orch, poll_seconds=0.01, lease_seconds=30, shutdown_timeout_seconds=1, admit=admit)
        self.replies = list(replies)
        self.during = []                 # callbacks run in the middle of each model call
        self.calls = 0
        monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(tmp_path / "absent.lock"))
        monkeypatch.setattr(ollama_worker, "resolve_model", lambda m: (m or "m", None))
        monkeypatch.setattr(ollama_worker, "call_local_model", self.fake_model)
        m = _manifest(TASK, task_type="CODE", required_capabilities=["small_python_functions"])
        self.orch.submit(m, action="cog03_effect", action_params={})

    def fake_model(self, *a, **k):
        index = self.calls
        self.calls += 1
        if index < len(self.during) and self.during[index]:
            self.during[index](self)
        text = self.replies[min(index, len(self.replies) - 1)]
        return {"success": True, "response_text": text, "model": "m", "wall_seconds": 0}

    def token(self):
        return self.queue.get(TASK)["dispatch_claim"]["token"]

    def release_claim(self, _w=None):
        self.queue.release_claim(TASK, self.token())

    def expire_claim(self, _w=None):
        data = self.queue._load()
        data[TASK]["dispatch_claim"]["lease_expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
        self.queue._save(data)

    def run(self):
        self.dispatcher._dispatch_once()
        return self.queue.get(TASK)

    def kinds(self):
        return [e["event_type"] for e in self.ledger.read_for_task(TASK)]


def test_normal_local_completion_is_unchanged(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, admit=lambda t: True)
    rec = w.run()
    assert rec["state"] == "COMPLETED" and w.handler.applied == 1


def test_a_claim_released_during_inference_publishes_no_effect(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.during = [World.release_claim]
    rec = w.run()
    assert w.handler.applied == 0 and rec["state"] != "COMPLETED"
    assert rec["state"] == "BLOCKED" and "CLAIM_LOST_BEFORE_EFFECT" in str(rec.get("dispatch_last_error"))
    assert "TEST_PASSED" not in w.kinds() and "FILE_CHANGED" not in w.kinds()


def test_a_claim_that_expires_during_inference_publishes_no_effect(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.during = [World.expire_claim]
    rec = w.run()
    assert w.handler.applied == 0 and rec["state"] == "BLOCKED"


def test_a_revoked_admission_during_inference_publishes_no_effect(tmp_path, monkeypatch):
    calls = []

    def admit(task_id):
        calls.append(task_id)
        return len(calls) == 1               # allowed before execution, revoked by the time the effect would be published

    w = World(tmp_path, monkeypatch, admit=admit)
    rec = w.run()
    assert len(calls) == 2, "the same admission must be asked again right before the effect"
    assert w.handler.applied == 0 and rec["state"] == "BLOCKED" and "AUTHORIZATION_LOST_BEFORE_EFFECT" in str(rec.get("dispatch_last_error"))


def test_an_admission_that_raises_at_the_effect_gate_is_a_denial(tmp_path, monkeypatch):
    calls = []

    def admit(task_id):
        calls.append(1)
        if len(calls) > 1:
            raise OSError("registry unreadable")
        return True

    w = World(tmp_path, monkeypatch, admit=admit)
    rec = w.run()
    assert w.handler.applied == 0 and rec["state"] == "BLOCKED"


def test_a_non_true_admission_value_is_a_denial(tmp_path, monkeypatch):
    calls = []
    w = World(tmp_path, monkeypatch, admit=lambda t: (calls.append(1) or (True if len(calls) == 1 else "yes")))
    rec = w.run()
    assert w.handler.applied == 0 and rec["state"] == "BLOCKED"


def test_the_gate_still_holds_on_a_retry_attempt(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, replies=("bad", "good"))
    w.during = [None, World.release_claim]        # first attempt fails verification and is retried; the claim is lost during the second call
    rec = w.run()
    assert w.calls == 2 and w.handler.applied == 0 and rec["state"] == "BLOCKED"


def test_without_a_dispatcher_there_is_no_extra_condition(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    rec = w.orch.process_task(TASK)               # no claim, no gate: the original direct-call contract
    assert rec["state"] == "COMPLETED" and w.handler.applied == 1


def test_the_completion_write_cannot_overtake_a_claim_lost_after_the_effect_check(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)

    def lose_during_apply(record, vr, _orig=w.handler.apply):
        out = _orig(record, vr)
        w.release_claim()                         # lost AFTER the gate passed, BEFORE the completion write
        return out

    w.handler.apply = lose_during_apply
    rec = w.run()
    assert w.handler.applied == 1                 # the effect happened and is on record: honestly not undone
    assert rec["state"] != "COMPLETED"            # but a non-owner never records the completion


def test_the_deterministic_completion_write_cannot_overtake_a_claim_lost_after_the_recheck(tmp_path, monkeypatch):
    """Convergence 02 re-checked the claim, then wrote: a window. The write itself is now conditioned on the claim."""
    from core import deterministic_worker
    orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    orch.submit(_manifest("TASK_T0"), action="check_files_exist", action_params={"paths": ["contracts/task-manifest.schema.json"]})
    dispatcher = DurableQueueDispatcher(orch, poll_seconds=0.01, lease_seconds=30, shutdown_timeout_seconds=1)
    real = deterministic_worker.execute

    def lose_after_the_action(action, params):
        out = real(action, params)
        token = orch.queue.get("TASK_T0")["dispatch_claim"]["token"]
        orch.queue.release_claim("TASK_T0", token)
        orch.queue.assert_claim = lambda *a, **k: None       # the earlier explicit recheck is blind to the loss: only the write can stop it
        return out

    monkeypatch.setattr(deterministic_worker, "execute", lose_after_the_action)
    dispatcher._dispatch_once()
    assert orch.queue.get("TASK_T0")["state"] != "COMPLETED"


# ---- the queue primitive itself
def claimed(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.queue.claim_next("owner-1", lease_seconds=60)
    return w


def test_transition_with_the_right_token_is_applied(tmp_path, monkeypatch):
    w = claimed(tmp_path, monkeypatch)
    w.queue.transition(TASK, "RUNNING", executor="x", _claim_token=w.token())
    assert w.queue.get(TASK)["state"] == "RUNNING"


@pytest.mark.parametrize("token", ["wrong", "", "tok-not-there"])
def test_transition_with_a_wrong_token_is_refused_and_writes_nothing(tmp_path, monkeypatch, token):
    w = claimed(tmp_path, monkeypatch)
    before = w.queue.get(TASK)
    with pytest.raises(AssertionError):
        w.queue.transition(TASK, "RUNNING", executor="x", _claim_token=token)
    assert w.queue.get(TASK) == before


def test_transition_with_an_expired_claim_is_refused(tmp_path, monkeypatch):
    w = claimed(tmp_path, monkeypatch)
    token = w.token()
    w.expire_claim()
    with pytest.raises(AssertionError):
        w.queue.transition(TASK, "RUNNING", executor="x", _claim_token=token)
    assert w.queue.get(TASK)["state"] == "QUEUED"


def test_transition_with_an_unreadable_expiry_is_refused(tmp_path, monkeypatch):
    w = claimed(tmp_path, monkeypatch)
    token = w.token()
    data = w.queue._load()
    data[TASK]["dispatch_claim"]["lease_expires_at"] = "garbage"
    w.queue._save(data)
    with pytest.raises(AssertionError):
        w.queue.transition(TASK, "RUNNING", executor="x", _claim_token=token)


def test_transition_without_a_token_keeps_the_original_behaviour(tmp_path, monkeypatch):
    w = claimed(tmp_path, monkeypatch)
    w.queue.transition(TASK, "RUNNING", executor="x")
    assert w.queue.get(TASK)["state"] == "RUNNING"
