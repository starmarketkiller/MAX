"""Cognitive Activation 03 / Mission B: a resource-lease DENIAL is a wait, not a model failure.
Reproduced first on the unfixed tip: the denial text was classified UNKNOWN, retried immediately and then sent to escalation.
Same queue, same dispatcher, same NonBlockingPolicy, same canonical lease: no second governor."""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core.orchestrator import LocalTaskHandler, VerifyResult  # noqa: E402,F401
from core import ollama_worker, resource_lease  # noqa: E402  (module objects the orchestrator really uses)
from test_non_blocking_policy_gate_03 import Env  # noqa: E402
from test_orchestrator_v1_core import _manifest  # noqa: E402

TASK = "TASK_LOCAL_1"


class Handler(LocalTaskHandler):
    def build_prompt(self, task_record):
        return "x"

    def verify(self, task_record, response_text):
        return VerifyResult(passed=False, errors=["not reached"], is_logic_error=True)

    def apply(self, task_record, vr):
        raise AssertionError("not reachable")


class Reached(Exception):
    pass


def lease_held_by_another(tmp_path, monkeypatch, pid=None):
    """A real ACTIVE lease whose holder is a live process that is not us and presents no token."""
    pid = os.getpid() if pid is None else pid
    held = {"pid": pid, "owner": "test", "started": "2026-12-15T00:00:00", "version": 2, "pid_ctime": resource_lease._pid_ctime(pid),
            "token_sha256": hashlib.sha256(b"tok").hexdigest(), "started_epoch": int(time.time())}
    path = tmp_path / "heavy.lock"
    path.write_text(json.dumps(held), encoding="utf-8")
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(path))
    monkeypatch.delenv(resource_lease.HOLDER_ENV, raising=False)
    monkeypatch.delenv(resource_lease.TOKEN_ENV, raising=False)
    monkeypatch.delenv("NEXUS_RESOURCE_LEASE_DISABLED", raising=False)
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path)
    e.orch.register_local_handler("cog03_local", Handler())
    return e


def submit_local(env, task_id=TASK):
    m = _manifest(task_id, task_type="CODE", required_capabilities=["small_python_functions"])
    env.orch.submit(m, action="cog03_local", action_params={})


def kinds(env, task_id=TASK):
    return [e["event_type"] for e in env.ledger.read_for_task(task_id)]


@pytest.fixture
def no_ollama(monkeypatch):
    """Anything past the lease gate reaches Ollama: make that observable and impossible."""
    def boom(*a, **k):
        raise Reached("past the lease gate")
    monkeypatch.setattr(ollama_worker, "list_installed_models", boom)
    monkeypatch.setattr(ollama_worker, "_unload_other_models", boom)


def test_a_lease_denial_parks_the_task_with_no_retry_no_escalation_no_failure(env, tmp_path, monkeypatch, no_ollama):
    lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    rec = env.orch.process_task(TASK)
    assert rec["state"] == "BLOCKED"
    assert rec["block"]["reason"] == "RESOURCE" and rec["block"]["needs"] == ["resource:model_load"] and rec["block"]["auto_resume"] is True
    seen = kinds(env)
    assert "TASK_BLOCKED" in seen
    for forbidden in ("RETRY_STARTED", "TASK_FAILED", "ESCALATION_REQUIRED", "TEST_FAILED"):
        assert forbidden not in seen
    assert rec.get("escalation") is None


def test_independent_work_continues_while_the_resource_is_busy(env, tmp_path, monkeypatch, no_ollama):
    lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.submit("TASK_FREE")                      # deterministic, needs no model
    for _ in range(3):
        env.dispatcher._dispatch_once()
    assert env.state("TASK_FREE") == "COMPLETED"
    assert env.state(TASK) == "BLOCKED"


def test_it_keeps_waiting_without_writing_while_the_lease_is_held(env, tmp_path, monkeypatch, no_ollama):
    lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)
    before = (env.queue.get(TASK), kinds(env))
    for _ in range(5):
        assert env.policy.evaluate()["waiting"] == [TASK]
    assert (env.queue.get(TASK), kinds(env)) == before


def test_it_resumes_exactly_once_when_the_lease_is_released_and_then_reaches_the_model_gate(env, tmp_path, monkeypatch, no_ollama):
    path = lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)
    path.unlink()                                 # the heavy mission ended
    assert env.policy.evaluate()["resumed"] == [TASK]
    assert env.policy.evaluate()["resumed"] == []
    assert env.state(TASK) == "QUEUED" and kinds(env).count("RETRY_STARTED") == 1
    env.dispatcher._dispatch_once()               # the original dispatcher now runs it: the model gate is passed (and made observable)
    assert env.state(TASK) == "BLOCKED"           # the dispatcher turned the observable Reached into its own fail-closed BLOCK
    assert "past the lease gate" in (env.queue.get(TASK).get("dispatch_last_error") or "")


def test_a_stale_lease_is_not_a_confirmed_stop_but_it_does_free_the_gate(env, tmp_path, monkeypatch, no_ollama):
    path = lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)
    held = json.loads(path.read_text(encoding="utf-8"))
    held["pid_ctime"] = 12345                     # same pid, different creation time: the owner is gone
    path.write_text(json.dumps(held), encoding="utf-8")
    assert env.policy.evaluate()["resumed"] == [TASK]


def test_an_unreadable_lease_never_resumes(env, tmp_path, monkeypatch, no_ollama):
    path = lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)
    path.write_text("not json", encoding="utf-8")
    assert env.policy.evaluate()["resumed"] == []
    assert env.state(TASK) == "BLOCKED"


def test_a_failing_lease_check_never_resumes(env, tmp_path, monkeypatch, no_ollama):
    lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)
    monkeypatch.setattr(resource_lease, "model_load_allowed", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    import orchestrator_v1.core.resource_lease as pkg_lease
    monkeypatch.setattr(pkg_lease, "model_load_allowed", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    assert env.policy.evaluate()["resumed"] == []


def test_blocking_again_on_the_same_denial_is_idempotent(env, tmp_path, monkeypatch, no_ollama):
    lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)
    env.orch._defer_for_resource(TASK, "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_1")
    env.orch._defer_for_resource(TASK, "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_1")
    assert kinds(env).count("TASK_BLOCKED") == 1


def test_a_denial_never_unloads_or_touches_models_of_other_agents(env, tmp_path, monkeypatch, no_ollama):
    lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)                   # no_ollama makes any listing or unload raise Reached: reaching here proves neither happened


def test_a_non_denial_failure_keeps_its_original_retry_path(env, tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(tmp_path / "absent.lock"))
    monkeypatch.setattr(ollama_worker, "call_local_model",
                        lambda *a, **k: {"success": False, "response_text": None, "error": "boom", "wall_seconds": 0, "model": "m"})
    monkeypatch.setattr(ollama_worker, "resolve_model", lambda m: (m or "m", None))
    submit_local(env)
    env.orch.process_task(TASK)
    seen = kinds(env)
    assert "RETRY_STARTED" in seen
    assert env.queue.get(TASK).get("block") is None


def test_the_block_survives_a_new_process_view_of_the_queue(env, tmp_path, monkeypatch, no_ollama):
    lease_held_by_another(tmp_path, monkeypatch)
    submit_local(env)
    env.orch.process_task(TASK)
    from core.task_queue import TaskQueue
    again = TaskQueue(str(tmp_path / "queue.json")).get(TASK)
    assert again["state"] == "BLOCKED" and again["block"]["needs"] == ["resource:model_load"]
