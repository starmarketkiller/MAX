"""WF-06 - resource stability, qualified WITHOUT real memory pressure and WITHOUT a model: injected pressure sources, a fake agent that honours the
abort check, the real A02 job object for the abort test, the original queue/ledger for the recovery tests."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "research_scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import autoprog_boundary as ab  # noqa: E402
from jarvis_v1 import implement_cognitive as ic  # noqa: E402
from jarvis_v1 import mission_recovery as mr  # noqa: E402
from jarvis_v1 import principal_admission as pa  # noqa: E402
from jarvis_v1.protective_state import ProtectiveState  # noqa: E402
from jarvis_v1.runtime_link import guarded_admit  # noqa: E402
from orchestrator_v1.core import ollama_worker as ow  # noqa: E402
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
import orchestrator_v1.core.orchestrator as orch_module  # noqa: E402

TASK = "TASK_RS_1"


# ---- pressure levels and the watchdog ---------------------------------------------------------------------------
@pytest.mark.parametrize("free,level", [(None, "UNKNOWN"), (8.0, "OK"), (4.0, "OK"), (3.99, "WARN"), (3.5, "WARN"), (3.49, "CRITICAL"), (0.1, "CRITICAL")])
def test_pressure_level_table(free, level):
    assert ow.pressure_level(free) == level


def seq(values):
    it = iter(values)
    last = {"v": values[-1]}
    return lambda: next(it, last["v"])


def dog(tmp_path, values, consecutive=2):
    return ow.MissionWatchdog(tmp_path / "t.jsonl", mission_id="M", interval_s=0.01, free_fn=seq(values), consecutive=consecutive)


def test_every_sample_is_on_disk_before_stop_so_a_kill_leaves_a_trace(tmp_path):
    w = dog(tmp_path, [8.0, 7.5])
    w.sample_once()
    assert len((tmp_path / "t.jsonl").read_text().splitlines()) == 1
    w.sample_once()
    rows = [json.loads(x) for x in (tmp_path / "t.jsonl").read_text().splitlines()]
    assert [r["free_gb"] for r in rows] == [8.0, 7.5] and all(r["mission"] == "M" for r in rows)


def test_a_breach_needs_consecutive_critical_samples(tmp_path):
    w = dog(tmp_path, [3.0, 3.0])
    w.sample_once()
    assert w.breach is None
    w.sample_once()
    assert w.breach and w.breach.startswith("RESOURCE_RAM_PRESSURE_ABORT_")


def test_one_recovered_sample_resets_the_count(tmp_path):
    w = dog(tmp_path, [3.0, 6.0, 3.0, 6.0, 3.0])
    for _ in range(5):
        w.sample_once()
    assert w.breach is None


def test_a_few_unmeasurable_samples_are_recorded_and_are_not_a_breach(tmp_path):
    w = dog(tmp_path, [None] * 5)
    for _ in range(5):
        w.sample_once()
    assert w.breach is None and json.loads((tmp_path / "t.jsonl").read_text().splitlines()[0])["level"] == "UNKNOWN"


def test_sustained_unmeasurable_memory_stops_the_mission_as_a_wait(tmp_path):
    w = dog(tmp_path, [None] * 6)
    for _ in range(6):
        w.sample_once()
    assert w.breach == "RESOURCE_RAM_UNMEASURABLE_ABORT" and ow.is_admission_denial(w.breach)


def test_one_readable_sample_resets_the_unmeasurable_count(tmp_path):
    w = dog(tmp_path, [None] * 5 + [8.0] + [None] * 5)
    for _ in range(11):
        w.sample_once()
    assert w.breach is None


def test_warn_is_not_a_breach(tmp_path):
    w = dog(tmp_path, [3.8] * 6)
    for _ in range(6):
        w.sample_once()
    assert w.breach is None


def test_the_breach_is_recorded_once_with_the_sample_that_caused_it(tmp_path):
    w = dog(tmp_path, [3.0] * 5)
    for _ in range(5):
        w.sample_once()
    rows = [json.loads(x) for x in (tmp_path / "t.jsonl").read_text().splitlines()]
    assert sum("breach" in r for r in rows) == 1


def test_the_breach_reason_is_a_resource_wait_for_the_runtime():
    assert ow.is_admission_denial("RESOURCE_RAM_PRESSURE_ABORT_3.0GB") is True


def test_the_thread_samples_and_stops_cleanly(tmp_path):
    w = dog(tmp_path, [8.0] * 50).start()
    time.sleep(0.15)
    s = w.stop()
    assert s["samples"] >= 3 and s["breach"] is None and s["min_free_gb"] == 8.0


# ---- the abort reaches ONLY the mission's own process tree (real A02 job object) -----------------------------------
def test_abort_check_terminates_the_mission_tree_and_leaves_an_unrelated_process_alive(tmp_path):
    ws = ab.build_workspace(tmp_path / "w", {"a.py": b"x = 1\n"}, ["a.py"], ["a.py"], allowed_parent=str(tmp_path))
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        t0 = time.time()
        rep = ab.run_confined(ws, [sys.executable, "-c", "import time; time.sleep(60)"], timeout_s=50,
                              abort_check=lambda: "RESOURCE_RAM_PRESSURE_ABORT_1.0GB" if time.time() - t0 > 0.5 else None)
        assert rep["aborted"] == "RESOURCE_RAM_PRESSURE_ABORT_1.0GB" and rep["seconds"] < 15 and not rep["timed_out"]
        assert bystander.poll() is None, "a process that does not belong to the mission was terminated"
    finally:
        bystander.kill()


def test_without_an_abort_check_the_runner_behaves_as_before(tmp_path):
    ws = ab.build_workspace(tmp_path / "w", {"a.py": b"x = 1\n"}, ["a.py"], ["a.py"], allowed_parent=str(tmp_path))
    rep = ab.run_confined(ws, [sys.executable, "-c", "pass"], timeout_s=30)
    assert rep["aborted"] is None and rep["exit_code"] == 0


# ---- the executor inside the original runtime --------------------------------------------------------------------
class Agent:
    def __init__(self, honour=True):
        self.calls, self.honour = [], honour

    def __call__(self, ws, argv, **kw):
        self.calls.append(ws["root"])
        check = kw.get("abort_check")
        deadline = time.time() + 5
        while time.time() < deadline and self.honour:
            reason = check() if check else None
            if reason:
                return {"exit_code": None, "timed_out": False, "aborted": reason, "seconds": 0.1, "applied": [], "created": [], "deleted": [],
                        "violations": [], "processes_seen": [], "peak_processes": 0, "limits": {}, "stdout": "", "stderr": ""}
            time.sleep(0.01)
        (Path(ws["root"]) / "listkit.py").write_text("def chunk(items, size):\n    return [items[i:i + size] for i in range(0, len(items), size)]\n", encoding="utf-8")
        return {"exit_code": 0, "timed_out": False, "aborted": None, "seconds": 0.1, "applied": ["listkit.py"], "created": [], "deleted": [], "violations": [],
                "processes_seen": ["python.exe"], "peak_processes": 1, "limits": {}, "stdout": "Applied edit to listkit.py", "stderr": ""}


@pytest.fixture
def world(tmp_path, monkeypatch):
    state_path = tmp_path / "protective.json"
    state_path.write_text(json.dumps({"mode": "RUN", "generation": 1}), encoding="utf-8")
    parent = tmp_path / "ws"
    parent.mkdir()
    released, admission, residents = [], {"v": (True, "ADMITTED")}, {"v": []}
    monkeypatch.setattr(ic.ow, "model_admission", lambda m, **k: admission["v"])
    monkeypatch.setattr(ic.ow, "resident_models", lambda *a, **k: (list(residents["v"]), None))
    monkeypatch.setattr(ic.ow, "release_model", lambda m: released.append(m) or {"released": True})
    monkeypatch.setattr(orch_module.ollama_worker, "call_local_model", lambda *a, **k: (_ for _ in ()).throw(AssertionError("model path used")))
    orch = Orchestrator(queue_path=str(tmp_path / "queue.json"), ledger_path=str(tmp_path / "ledger.jsonl"))

    class W:
        pass
    w = W()
    w.orch, w.state_path, w.state, w.parent, w.released, w.admission, w.residents, w.agent = orch, state_path, ProtectiveState(state_path), parent, released, admission, residents, Agent()
    w.install = lambda free_fn=None: orch.register_local_handler(
        ic.ACTION, ic.ImplementHandler(ic.ImplementExecutor(runner=w.agent, work_parent=str(parent), free_fn=free_fn, watch_interval_s=0.01)))
    return w


def submit(w, task_id=TASK):
    w.orch.submit(ic.manifest(task_id, pa.configured_owner_user()), action=ic.ACTION, action_params={"fixture_id": "listkit_chunk"})


def run(w):
    d = DurableQueueDispatcher(w.orch, poll_seconds=0.05, lease_seconds=60, shutdown_timeout_seconds=2, admit=guarded_admit(lambda t: True, w.state))
    d.run_once()
    d.stop()


def rec(w, t=TASK):
    return w.orch.queue.get(t)


def verdict(w, t=TASK):
    return mr.classify(rec(w, t), w.orch.ledger.read_for_task(t))


def test_pressure_during_the_mission_parks_it_as_a_wait_and_leaves_no_evidence(world):
    world.install(free_fn=lambda: 2.0)
    submit(world)
    run(world)
    r = rec(world)
    assert r["state"] == "BLOCKED" and (r.get("block") or {}).get("reason") == "RESOURCE"
    assert not (r.get("result_packet") or {}).get("artifacts_created")
    assert verdict(world)["state"] == mr.WAITING_RESOURCE
    kinds = [e["event_type"] for e in world.orch.ledger.read_for_task(TASK)]
    assert "TASK_FAILED" not in kinds and "ESCALATION_REQUIRED" not in kinds           # a wait, not a failure, not an escalation


def test_the_model_the_mission_loaded_is_released_after_a_pressure_abort(world):
    world.install(free_fn=lambda: 2.0)
    submit(world)
    run(world)
    assert world.released == [ic.ow.DEFAULT_MODEL]


def test_without_pressure_the_mission_completes_and_carries_the_resource_trace(world):
    world.install(free_fn=lambda: 8.0)
    submit(world)
    run(world)
    assert rec(world)["state"] == "COMPLETED" and verdict(world)["state"] == mr.VERIFIED_RESULT
    from jarvis_v1.ministral_task_compiler import decode_bounded_output
    ev = decode_bounded_output(rec(world)["result_packet"]["artifacts_created"])
    assert ev["resource"]["samples"] >= 1 and ev["resource"]["breach"] is None and Path(ev["resource"]["trace"]).exists()


def test_not_enough_memory_before_the_start_means_the_agent_is_never_spawned(world):
    world.admission["v"] = (False, "RESOURCE_RAM_INSUFFICIENT_3.1GB_NEED_6.95GB")
    world.install()
    submit(world)
    run(world)
    assert world.agent.calls == [] and verdict(world)["state"] == mr.WAITING_RESOURCE


def test_a_resource_held_by_another_agent_is_a_wait_and_that_model_is_never_touched(world):
    world.admission["v"] = (False, "RESOURCE_RAM_INSUFFICIENT_3.1GB_NEED_6.95GB_EXTERNAL_RESIDENT_other-model:7b")
    world.residents["v"] = ["other-model:7b"]
    world.install()
    submit(world)
    run(world)
    assert world.agent.calls == [] and world.released == [] and verdict(world)["state"] == mr.WAITING_RESOURCE


def test_stop_during_the_watched_run_prevents_the_publication(world):
    def stop_during(ws, argv, **kw):
        world.state_path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
        return Agent()(ws, argv, **{**kw, "abort_check": None})
    world.agent = stop_during
    world.install(free_fn=lambda: 8.0)
    submit(world)
    run(world)
    assert rec(world)["state"] != "COMPLETED" and not (rec(world).get("result_packet") or {}).get("artifacts_created")


# ---- recovery: the ORIGINAL orphan recovery, then a classification that never repeats an uncertain effect --------------------------------
def in_flight(w, action="implement_fix", task_id="TASK_FLIGHT"):
    m = ic.manifest(task_id, pa.configured_owner_user())
    w.orch.submit(m, action=action, action_params={"fixture_id": "listkit_chunk"})
    w.orch.queue.claim_next("worker-dead", lease_seconds=60)
    w.orch.queue.transition(task_id, "RUNNING", executor="x")
    return task_id


def test_an_interrupted_effect_free_mission_is_retry_allowed_but_never_automatic(world):
    t = in_flight(world)
    out = mr.recovery_report(world.orch.queue, world.orch.ledger, "recoverer")
    v = next(x for x in out["tasks"] if x["task_id"] == t)
    assert out["recovered"] == [t] and rec(world, t)["state"] == "BLOCKED"
    assert v["state"] == mr.INTERRUPTED_RETRY_ALLOWED and v["retry_allowed"] is True and v["automatic"] is False


def test_an_interruption_after_a_recorded_effect_is_uncertain_and_not_retryable(world):
    t = in_flight(world)
    world.orch.ledger.append("FILE_CHANGED", t, {"files": ["x.py"]})
    v = mr.recovery_report(world.orch.queue, world.orch.ledger, "recoverer")["tasks"][0]
    assert v["state"] == mr.UNCERTAIN_EFFECT and v["retry_allowed"] is False and v["automatic"] is False


def test_an_interrupted_action_not_known_to_be_effect_free_is_uncertain(world):
    t = in_flight(world, action="apply_approved_backfill", task_id="TASK_BACKFILL")
    v = next(x for x in mr.recovery_report(world.orch.queue, world.orch.ledger, "r")["tasks"] if x["task_id"] == t)
    assert v["state"] == mr.UNCERTAIN_EFFECT and v["retry_allowed"] is False


def test_recovery_does_not_requeue_anything(world):
    t = in_flight(world)
    mr.recovery_report(world.orch.queue, world.orch.ledger, "recoverer")
    assert rec(world, t)["state"] == "BLOCKED"            # fail-closed, exactly as the original recovery leaves it
    mr.recovery_report(world.orch.queue, world.orch.ledger, "recoverer")
    assert rec(world, t)["state"] == "BLOCKED"


def test_a_completed_task_without_durable_evidence_is_not_a_verified_result():
    assert mr.classify({"state": "COMPLETED", "result_packet": {}}, [{"event_type": "TASK_COMPLETED"}])["state"] == mr.UNCERTAIN_EFFECT
    assert mr.classify({"state": "COMPLETED", "result_packet": {"artifacts_created": ["x"]}}, [])["state"] == mr.UNCERTAIN_EFFECT


def test_a_queued_task_is_not_interrupted():
    assert mr.classify({"state": "QUEUED", "action": "implement_fix"}, [])["state"] == mr.NOT_INTERRUPTED


# ---- WF-06 convergence: model-use lease, unmeasurable policy in the runtime, honest recovery states ---------------------------------------
@pytest.fixture
def use_dir(tmp_path, monkeypatch):
    d = tmp_path / "use"
    d.mkdir()
    monkeypatch.setenv("NEXUS_MODEL_USE_DIR", str(d))
    return d


def test_a_second_user_of_the_same_model_is_a_wait_and_the_first_is_not_disturbed(use_dir):
    with ow.model_use("m1"):
        with pytest.raises(ow.ModelInUse) as busy:
            with ow.model_use("m1"):
                pass
        assert busy.value.reason == "RESOURCE_MODEL_IN_USE_m1" and ow.is_admission_denial(busy.value.reason)
        with pytest.raises(ow.ModelInUse):
            with ow.model_use("m1"):
                pass


def test_the_model_is_usable_again_after_release_and_after_an_exception(use_dir):
    with ow.model_use("m1"):
        pass
    with pytest.raises(RuntimeError):
        with ow.model_use("m1"):
            raise RuntimeError("inside")
    with ow.model_use("m1"):
        pass


def test_different_models_do_not_block_each_other(use_dir):
    with ow.model_use("m1"):
        with ow.model_use("m2"):
            pass


def test_a_hard_killed_holder_does_not_block_forever(use_dir):
    script = ("import os,sys,time\nsys.path.insert(0, sys.argv[1])\nfrom orchestrator_v1.core import ollama_worker as ow\n"
              "with ow.model_use(\"m9\"):\n    print(\"held\", flush=True)\n    time.sleep(120)\n")
    child = subprocess.Popen([sys.executable, "-c", script, str(SERVER)], stdout=subprocess.PIPE, text=True, env={**__import__("os").environ})
    try:
        assert child.stdout.readline().strip() == "held"
        with pytest.raises(ow.ModelInUse):
            with ow.model_use("m9"):
                pass
        child.kill()
        child.wait(timeout=10)
        deadline = time.time() + 10
        while True:
            try:
                with ow.model_use("m9", timeout=1.0):
                    break
            except ow.ModelInUse:
                assert time.time() < deadline, "a dead holder kept the model locked"
                time.sleep(0.2)
    finally:
        child.kill()


def test_call_local_model_does_not_reach_ollama_while_another_user_holds_the_model(use_dir, monkeypatch):
    monkeypatch.setattr(ow, "model_admission", lambda m, **k: (True, "ADMITTED"))
    monkeypatch.setattr(ow, "list_installed_models", lambda **k: (["m1"], None))
    monkeypatch.setattr(ow, "model_is_installed", lambda m, names: True)
    monkeypatch.setattr(ow, "_unload_other_models", lambda m: None)
    monkeypatch.setattr(ow.requests, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Ollama was called")))
    with ow.model_use("m1"):
        out = ow.call_local_model("hi", model="m1")
    assert out["success"] is False and out["error"] == "RESOURCE_MODEL_IN_USE_m1"


def test_a_mission_whose_model_is_in_use_by_another_never_spawns_the_agent_and_parks_as_a_wait(world, use_dir):
    world.install(free_fn=lambda: 8.0)
    submit(world)
    with ow.model_use(ic.ow.DEFAULT_MODEL):
        run(world)
    r = rec(world)
    assert world.agent.calls == [] and r["state"] == "BLOCKED" and (r.get("block") or {}).get("reason") == "RESOURCE"
    assert verdict(world)["state"] == mr.WAITING_RESOURCE and world.released == [ic.ow.DEFAULT_MODEL]


def test_unmeasurable_memory_during_the_mission_parks_it_as_a_wait(world):
    world.install(free_fn=lambda: None)
    submit(world)
    run(world)
    r = rec(world)
    assert r["state"] == "BLOCKED" and (r.get("block") or {}).get("reason") == "RESOURCE" and not (r.get("result_packet") or {}).get("artifacts_created")


def test_a_running_task_not_confirmed_orphaned_is_in_flight_unverified_not_interrupted(world):
    m = ic.manifest("TASK_LIVE", pa.configured_owner_user())
    world.orch.submit(m, action="implement_fix", action_params={"fixture_id": "listkit_chunk"})
    world.orch.queue.claim_next("worker-alive", lease_seconds=60)
    world.orch.queue.transition("TASK_LIVE", "RUNNING", executor="x")
    v = verdict(world, "TASK_LIVE")
    assert v["state"] == mr.IN_FLIGHT_UNVERIFIED and v["retry_allowed"] is False and v["automatic"] is False


def test_when_recovery_is_disabled_a_running_task_stays_unverified_and_untouched(world, monkeypatch):
    tq = sys.modules[type(world.orch.queue).__module__]      # the module the queue really lives in (orchestrator imports it as `core.task_queue`)

    class Held:
        reason = "COORDINATOR_HELD_BY_ANOTHER_PROCESS"

        def acquire(self):
            return False
    monkeypatch.setattr(tq, "coordinator_for", lambda path: Held())
    t = in_flight(world)
    out = mr.recovery_report(world.orch.queue, world.orch.ledger, "recoverer")
    v = next(x for x in out["tasks"] if x["task_id"] == t)
    assert out["recovery_enabled"] is False and out["recovered"] == [] and rec(world, t)["state"] == "RUNNING"
    assert v["state"] == mr.IN_FLIGHT_UNVERIFIED and v["retry_allowed"] is False


def test_a_real_process_killed_mid_run_is_recovered_and_classified_retry_allowed_but_not_automatic(world, tmp_path):
    m = ic.manifest("TASK_KILLED", pa.configured_owner_user())
    world.orch.submit(m, action="implement_fix", action_params={"fixture_id": "listkit_chunk"})
    script = ("import os,sys\nsys.path.insert(0, sys.argv[1])\nfrom orchestrator_v1.core.orchestrator import Orchestrator\n"
              "o = Orchestrator(queue_path=sys.argv[2], ledger_path=sys.argv[3])\n"
              "o.queue.claim_next(\"worker-dead\", lease_seconds=60)\no.queue.transition(\"TASK_KILLED\", \"RUNNING\", executor=\"x\")\nos._exit(3)\n")
    done = subprocess.run([sys.executable, "-c", script, str(SERVER), str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl")], timeout=60)
    assert done.returncode == 3 and rec(world, "TASK_KILLED")["state"] == "RUNNING"
    out = mr.recovery_report(world.orch.queue, world.orch.ledger, "recoverer")
    v = next(x for x in out["tasks"] if x["task_id"] == "TASK_KILLED")
    assert out["recovered"] == ["TASK_KILLED"] and v["state"] == mr.INTERRUPTED_RETRY_ALLOWED and v["automatic"] is False
    assert rec(world, "TASK_KILLED")["state"] == "BLOCKED"          # never requeued
