"""RESOURCE_MODEL_IN_USE is a wait. No Ollama process is contacted."""
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER.parent / "LocalBridge"))
sys.path.insert(0, str(SERVER))

from free_coding_worker_v1 import tiers
from jarvis_v1.cache_pilot.local_batch_acceleration import run_batch
from orchestrator_v1.core.ollama_worker import is_admission_denial
import nexus_local_inference_gateway as gw


BUSY = "RESOURCE_MODEL_IN_USE_ministral-3:3b"


def _busy(*_args, **_kwargs):
    return {"success": False, "response_text": None, "error": BUSY, "model": "ministral-3:3b"}


def test_admission_denial_names_the_model_lease():
    assert is_admission_denial(BUSY) is True
    assert is_admission_denial("connection refused") is False


def test_gateway_chat_complete_and_interpret_wait():
    chat = gw.chat("ciao", [], call_local_model=_busy)
    complete = gw.complete("prompt", call_local_model=_busy)
    interpret = gw.interpret("ciao", {"candidate_task_ids": []}, call_local_model=_busy)
    for result in (chat, complete, interpret):
        assert result["status"] == 503
        assert result["admission"] == "WAIT"
        assert result["error"] == BUSY
        assert not str(result["error"]).startswith("MODEL_CALL_FAILED")


def test_batch_defers_the_rest_without_a_local_failure():
    calls = {"n": 0}

    def worker_call(*_a, **_k):
        calls["n"] += 1
        return {"success": False, "error": BUSY}

    class Worker:
        call_local_model = staticmethod(worker_call)

    rows = run_batch(Worker(), [{"id": "a", "prompt": "one"}, {"id": "b", "prompt": "two"}],
                     lambda _job: True, lambda _job, _value: True)
    assert calls["n"] == 1
    assert [row["status"] for row in rows] == ["DEFERRED", "DEFERRED"]
    assert all(row["model_called"] is False for row in rows)


def test_local_coding_tier_marks_the_wait(monkeypatch):
    monkeypatch.setattr(tiers.ollama_worker, "is_ollama_reachable", lambda timeout=2: True)
    monkeypatch.setattr(tiers.ollama_worker, "call_local_model", _busy)
    monkeypatch.setattr(tiers.ollama_worker, "is_admission_denial", is_admission_denial)

    class Workspace:
        def read(self, _path):
            return "x"

    result = tiers.try_local("add a line", Workspace(), ["note.txt"])
    assert result["success"] is False
    assert result["admission"] == "WAIT"
    assert result["changed_files"] == {}
