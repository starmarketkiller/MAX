"""WF-04 / Mission 4 - the Resource Governor mediates RAM and residents for every call_local_model caller.

The canonical lease stays the only governor (resource_lease); model_admission adds what it never checked:
who is resident and whether the RAM is there. Nothing here waits, retries, or unloads another agent's model."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from core import ollama_worker as ow, resource_lease  # noqa: E402
from orchestrator_v1.core.orchestrator import LocalTaskHandler, VerifyResult  # noqa: E402
from test_non_blocking_policy_gate_03 import Env  # noqa: E402
from test_orchestrator_v1_core import _manifest  # noqa: E402
from test_resource_aware_cog03 import lease_held_by_another  # noqa: E402

M = "ministral-3:3b"
NEED = ow.MODEL_NEED_GB[M]


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(tmp_path / "absent.lock"))          # no lease unless a test makes one
    monkeypatch.delenv(ow.AUTHORIZED_RESIDENTS_ENV, raising=False)
    monkeypatch.delenv("NEXUS_RESOURCE_LEASE_DISABLED", raising=False)
    ow._LOADED_BY_US.clear()
    yield
    ow._LOADED_BY_US.clear()


def admit(residents, free, model=M):
    return ow.model_admission(model, residents=residents, free_gb=free)


# ---- the state table -------------------------------------------------------------------------------------
def test_resource_available_is_admitted():
    assert admit([], NEED + 0.5) == (True, "ADMITTED")


def test_the_ram_boundary_is_exact():
    assert admit([], NEED)[0] is True
    allowed, reason = admit([], round(NEED - 0.001, 3))
    assert allowed is False and reason.startswith("RESOURCE_RAM_INSUFFICIENT_")


def test_insufficient_ram_names_the_external_resident_that_holds_it():
    allowed, reason = admit(["gemma3:4b"], 4.85)
    assert allowed is False
    assert reason == f"RESOURCE_RAM_INSUFFICIENT_4.85GB_NEED_{NEED}GB_EXTERNAL_RESIDENT_gemma3:4b"


def test_a_resident_named_as_authorized_is_reported_as_own_not_external(monkeypatch):
    monkeypatch.setenv(ow.AUTHORIZED_RESIDENTS_ENV, "qwen3:4b")
    reason = admit(["qwen3:4b"], 3.0)[1]
    assert "_OWN_RESIDENT_qwen3:4b" in reason and "EXTERNAL" not in reason


def test_a_model_loaded_by_this_process_is_own():
    ow._LOADED_BY_US.add("qwen3:4b")
    reason = admit(["qwen3:4b"], 3.0)[1]
    assert "_OWN_RESIDENT_qwen3:4b" in reason and "EXTERNAL" not in reason


def test_the_target_model_already_resident_needs_no_ram():
    assert admit([M], 0.2) == (True, "RESIDENT_TARGET")


def test_enough_ram_with_an_external_resident_is_admitted_and_nothing_is_unloaded():
    assert admit(["gemma3:4b"], NEED + 1)[0] is True


def test_a_model_without_a_recorded_requirement_is_refused_not_guessed():
    allowed, reason = admit([], 64.0, model="qwen3:4b")
    assert allowed is False and reason == "RESOURCE_RAM_REQUIREMENT_UNKNOWN_qwen3:4b"


def test_unmeasurable_ram_is_a_denial_not_a_pass(monkeypatch):
    monkeypatch.setattr(ow, "free_ram_gb", lambda: None)
    assert ow.model_admission(M, residents=[]) == (False, "RESOURCE_RAM_UNMEASURABLE")


def test_an_unreadable_resident_state_is_a_denial_not_an_empty_list(monkeypatch):
    monkeypatch.setattr(ow, "resident_models", lambda timeout=3: (None, "OLLAMA_PS_UNAVAILABLE: ConnectionError"))
    allowed, reason = ow.model_admission(M, free_gb=99)
    assert allowed is False and reason.startswith("RESOURCE_STATE_UNREADABLE_") and ow.is_admission_denial(reason)


def test_a_valid_lease_held_by_another_denies_before_ram_or_residents(tmp_path, monkeypatch):
    lease_held_by_another(tmp_path, monkeypatch)
    allowed, reason = admit([], 99.0)
    assert allowed is False and resource_lease.is_denial(reason)


def test_a_lease_whose_holder_is_confirmed_dead_does_not_deny(tmp_path, monkeypatch):
    import subprocess
    child = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
    child.wait()                                                 # a real pid that no longer exists
    lease_held_by_another(tmp_path, monkeypatch, pid=child.pid)
    allowed, reason = admit([], NEED + 1)
    assert allowed is True                                       # STALE by confirmed death, the canonical rule


def test_an_old_lease_with_a_live_holder_still_denies_age_alone_never_frees_it(tmp_path, monkeypatch):
    import json
    path = lease_held_by_another(tmp_path, monkeypatch)
    held = json.loads(path.read_text(encoding="utf-8"))
    held["started_epoch"] = 1                                    # far older than MAX_LEASE_AGE_SECONDS
    path.write_text(json.dumps(held), encoding="utf-8")
    allowed, reason = admit([], 99.0)
    assert allowed is False and resource_lease.is_denial(reason)


@pytest.mark.parametrize("reason,expected", [
    ("RESOURCE_RAM_INSUFFICIENT_1GB_NEED_6.95GB", True), ("RESOURCE_STATE_UNREADABLE_X", True),
    ("RESOURCE_RAM_UNMEASURABLE", True), ("MODEL_NOT_INSTALLED: x", False), ("TIMEOUT", False), (None, False)])
def test_only_admission_reasons_are_admission_denials(reason, expected):
    assert ow.is_admission_denial(reason) is expected


# ---- the call itself --------------------------------------------------------------------------------------
class Net:
    def __init__(self):
        self.calls = []

    def get(self, url, **k):
        self.calls.append(("GET", url))
        raise AssertionError("Ollama must not be reached: " + url)

    post = get


def test_a_denied_call_never_reaches_ollama(monkeypatch):
    net = Net()
    monkeypatch.setattr(ow, "requests", net)
    monkeypatch.setattr(ow, "model_admission", lambda model, **k: (False, "RESOURCE_RAM_INSUFFICIENT_4.85GB_NEED_6.95GB"))
    out = ow.call_local_model("p")
    assert out["success"] is False and out["error"].startswith("RESOURCE_RAM_") and out["wall_seconds"] == 0
    assert net.calls == []


class Rec:
    def __init__(self):
        self.posts = []

    def post(self, url, json=None, **k):
        self.posts.append(json["model"])

        class R:
            status_code = 200
        return R()


def test_single_resident_unloads_only_what_this_process_loaded(monkeypatch):
    rec = Rec()
    monkeypatch.setattr(ow, "requests", rec)
    ow._LOADED_BY_US.update({"qwen3:4b"})
    ow._unload_other_models(M)
    assert rec.posts == ["qwen3:4b"]                           # gemma3:4b / qwen2.5 of other agents are not in the set
    assert "qwen3:4b" not in ow._LOADED_BY_US


def test_with_nothing_loaded_by_us_nothing_is_unloaded(monkeypatch):
    rec = Rec()
    monkeypatch.setattr(ow, "requests", rec)
    ow._unload_other_models(M)
    assert rec.posts == []


def test_the_old_behaviour_is_gone_no_known_model_is_swept(monkeypatch):
    rec = Rec()
    monkeypatch.setattr(ow, "requests", rec)
    ow._unload_other_models("some-other")
    assert not set(rec.posts) & set(ow.KNOWN_MODELS)


def test_release_forgets_the_model(monkeypatch):
    monkeypatch.setattr(ow, "requests", Rec())
    ow._LOADED_BY_US.add(M)
    assert ow.release_model(M)["released"] is True and M not in ow._LOADED_BY_US


def test_a_successful_call_records_the_model_as_loaded_by_us(monkeypatch):
    class R:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    class Net2:
        def get(self, url, **k):
            return R({"models": [{"name": M}]})

        def post(self, url, **k):
            return R({"response": "ok", "eval_count": 1, "eval_duration": 10 ** 9})
    monkeypatch.setattr(ow, "requests", Net2())
    monkeypatch.setattr(ow, "free_ram_gb", lambda: 99.0)
    out = ow.call_local_model("p", ensure_single_resident=False)
    assert out["success"] is True and M in ow._LOADED_BY_US


# ---- park and resume --------------------------------------------------------------------------------------
class Handler(LocalTaskHandler):
    def build_prompt(self, task_record):
        return "x"

    def verify(self, task_record, response_text):
        return VerifyResult(passed=False, errors=["not reached"], is_logic_error=True)

    def apply(self, task_record, vr):
        raise AssertionError("not reachable")


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    e.orch.register_local_handler("wf04_local", Handler())
    return e


def test_a_ram_denial_parks_the_task_and_does_not_resume_until_the_ram_is_there(env, monkeypatch):
    state = {"free": 4.85}
    monkeypatch.setattr(ow, "free_ram_gb", lambda: state["free"])
    monkeypatch.setattr(ow, "resident_models", lambda timeout=3: (["gemma3:4b"], None))
    for module in (ow,):
        monkeypatch.setattr(module, "list_installed_models", lambda timeout=5: ([M], None))
    env.orch.submit(_manifest("TASK_RAM", task_type="CODE", required_capabilities=["small_python_functions"]),
                    action="wf04_local", action_params={})
    rec = env.orch.process_task("TASK_RAM")
    assert rec["state"] == "BLOCKED" and rec["block"]["reason"] == "RESOURCE"
    seen = [e["event_type"] for e in env.ledger.read_for_task("TASK_RAM")]
    for forbidden in ("RETRY_STARTED", "TASK_FAILED", "ESCALATION_REQUIRED"):
        assert forbidden not in seen
    for _ in range(3):                                          # RAM still short: it keeps waiting, writes nothing
        assert env.policy.evaluate()["waiting"] == ["TASK_RAM"]
    state["free"] = NEED + 1                                    # the other agent's model went away by itself
    assert env.policy.evaluate()["resumed"] == ["TASK_RAM"]
