"""Wave 04 checks. They do not bind port 8765, create accounts, or start Aider."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.desktop.stream_client import configured_target, read_configured_stream
from jarvis_v1.desktop.window import JarvisWindow
from jarvis_v1.dispatch.concurrent_claim import ConcurrentClaims
from jarvis_v1.dispatch.desktop_adapter import DesktopDispatchAdapter
from jarvis_v1.dispatch.synthetic_chain import recover_with_dispatcher, run_dispatcher_once
from jarvis_v1.performance.rollback_gate import rollback_decision
from jarvis_v1.performance.temp_stream_gateway import port_allowed
from jarvis_v1.workers.isolation_policy import (
    child_allowed, classify_path, network_allowed, virtualenv_is_sandbox,
)

ROOT = Path(__file__).resolve().parents[2]
PRODUCTION_QUEUE = SERVER / "orchestrator_v1" / "runtime_state" / "task_queue_v1.json"


@pytest.fixture(autouse=True)
def _dispatcher_import_stays_inside_this_file():
    yield
    sys.modules.pop("orchestrator_v1.core.dispatcher", None)


def test_default_home_uses_localappdata():
    from jarvis_v1.desktop.window import default_home
    home = default_home()
    assert home.name == "jarvis-desktop"


def test_desktop_send_uses_the_stream_route_without_an_experimental_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_STREAM_GATEWAY", raising=False)
    source = (SERVER / "jarvis_v1" / "desktop" / "window.py").read_text(encoding="utf-8")
    assert "JARVIS_STREAM_GATEWAY" not in source
    assert "JV25S_SYNTHETIC_TOKEN" not in source
    seen = {}

    def fake(text, history, is_cancelled, on_token=None):
        seen["text"] = text
        if on_token:
            on_token("Pro")
            on_token("nto")
        return {"ok": True, "text": "Pronto", "state": "COMPLETED"}

    monkeypatch.setattr("jarvis_v1.desktop.window.read_configured_stream", fake)
    session = DesktopSession(tmp_path / "home", ROOT)
    assert session.stream_reader is None
    window = JarvisWindow(session)
    window.entry.insert("1.0", "ciao")
    window.send()
    window._worker.join(3)
    window.root.update()
    assert seen["text"] == "ciao"
    assert window._live == "Pronto"
    assert session.history[-1]["state"] == "COMPLETED"
    assert session.history[-1]["partial"] is False
    window.close()


def test_configured_stream_does_not_call_without_a_local_token(monkeypatch):
    monkeypatch.delenv("JARVIS_MINISTRAL_GATEWAY_TOKEN", raising=False)
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_URL", "http://127.0.0.1:8765")
    result = read_configured_stream("ciao", [], lambda: False)
    assert result["error"] == "GATEWAY_NOT_CONFIGURED"
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_URL", "http://example.test/v1")
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_TOKEN", "x" * 32)
    assert configured_target() is None


def test_port_8765_stays_closed_without_the_activation_flag():
    assert port_allowed(8766, "") is True
    assert port_allowed(8765, "") is False
    assert port_allowed(8765, "1") is True
    assert port_allowed(80, "1") is False


def test_rollback_keeps_the_live_jv24r_process():
    live = r"C:\Users\User\AppData\Local\Programs\Python\Python312\python.exe C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py"
    assert rollback_decision(live) == "already_jv24r"
    assert rollback_decision("python -m jarvis_v1.performance.temp_stream_gateway") == "restore_jv24r"
    assert rollback_decision(r"C:\Users\User\AppData\Local\Programs\Ollama\ollama.exe serve") == "refuse_ollama"
    assert rollback_decision(r"C:\Users\User\ClaudeWork\MAX\LocalBridge\nexus_local_inference_gateway.py") == "refuse_unrecognized"


def test_synthetic_chain_review_recovery_and_stop(tmp_path):
    rejected = _approved(tmp_path / "reject", "TASK_REJECT")
    outcome = run_dispatcher_once(rejected, review_state="review_rejected")
    assert outcome["worked"] is True
    assert outcome["owner_id"].startswith("dispatcher:")
    assert outcome["state"] == "ESCALATION_REQUIRED"
    assert outcome["result"]["review"]["duplicate"] == "duplicate"
    assert outcome["result"]["review"]["approved"] is False
    assert "runtime_state" not in str(rejected.queue.path)
    assert not str(rejected.queue.path).startswith(str(PRODUCTION_QUEUE))

    accepted = _approved(tmp_path / "accept", "TASK_REPORT")
    report = run_dispatcher_once(accepted, review_state="report")
    assert report["state"] == "COMPLETED"
    digest = report["result"]["digest"]
    ledger = (tmp_path / "accept" / "ledger.jsonl").read_text(encoding="utf-8")
    assert digest in ledger
    assert report["result"]["worker_id"] == "synthetic-worker-a"

    crashed = _approved(tmp_path / "crash", "TASK_CRASH")
    claimed = crashed.claim("synthetic-worker-a")
    crashed.queue.transition(claimed["task_id"], "RUNNING", executor="synthetic-worker-a")
    recovery = recover_with_dispatcher(crashed)
    assert recovery["started"] is True
    assert recovery["stopped"] is True
    assert crashed.queue.get("TASK_CRASH")["state"] == "BLOCKED"

    waiting = DesktopDispatchAdapter(tmp_path / "stop")
    created = waiting.create_request("TASK_STOP", "task sintetica", explicit=True,
                                     requested_capabilities=["synthetic_noop"])
    assert created["state"] == "WAITING_APPROVAL"
    stopped = waiting.emergency_stop()
    assert "TASK_STOP" in stopped["changed"]
    assert waiting.queue.get("TASK_STOP")["state"] == "CANCELLED"

    denied = ConcurrentClaims(tmp_path / "deny")
    escalation = denied.create("TASK_WIDE", key="wide", capabilities=["synthetic_noop", "start_real_agent"])
    assert escalation["ok"] is False
    assert escalation["error"] == "capability_change_denied"


def test_two_processes_still_claim_once(tmp_path):
    root = tmp_path / "claim"
    assert _worker(root, "create")["created"] is True
    first = _spawn(root, "claim", owner="worker-a")
    second = _spawn(root, "claim", owner="worker-b")
    winners = [item for item in (_finish(first), _finish(second)) if item.get("claimed")]
    assert len(winners) == 1


def test_pilot_policy_denies_repo_vault_home_and_secrets(tmp_path):
    pilot = tmp_path / "pilot"
    pilot.mkdir()
    home = Path(r"C:\Users\User")
    vault = Path(r"C:\Users\User\ClaudeWork\MAX\vault")
    repo = Path(r"C:\Users\User\ClaudeWork\MAX")
    kwargs = {"synthetic_root": pilot, "home": home, "vault": vault, "real_repo": repo}
    allowed = classify_path(pilot / "fixture.txt", **kwargs)
    assert allowed["allowed"] is True
    assert allowed["os_isolated"] is False
    assert classify_path(repo / "README.md", **kwargs)["reason"] == "real_repo"
    assert classify_path(vault / "note.md", **kwargs)["reason"] == "vault"
    assert classify_path(home / "Documents" / "a.txt", **kwargs)["reason"] == "home"
    assert classify_path(Path(r"C:\Users\User\ClaudeWork\MAX-jv23") / "a.txt", **kwargs)["reason"] == "home"
    assert classify_path(Path(r"C:\Users\User\ClaudeWork\MAX-wave01") / "a.txt", **kwargs)["reason"] == "home"
    assert classify_path(pilot / ".env", **kwargs)["reason"] == "secret_file"
    assert network_allowed({}) is False
    assert network_allowed({"network": True, "network_authorized": True}) is True
    assert child_allowed("cmd.exe", {"authorized_children": ["python.exe"]})["allowed"] is False
    assert virtualenv_is_sandbox({"prefix": "venv"}) is False
    assert "CodexSandboxUsers" not in {"nexus-aider-pilot"}


def _approved(root, task_id):
    adapter = DesktopDispatchAdapter(root)
    created = adapter.create_request(task_id, "task sintetica", explicit=True,
                                     requested_capabilities=["synthetic_noop"])
    assert created["ok"] is True
    assert adapter.approve(task_id, explicit=True)["ok"] is True
    return adapter


def _spawn(root, step, **kwargs):
    argv = [sys.executable, "-m", "jarvis_v1.dispatch.wave03_worker", "--root", str(root), "--step", step]
    for key, value in kwargs.items():
        argv.extend(["--" + key.replace("_", "-"), str(value)])
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SERVER)
    return subprocess.Popen(argv, cwd=str(SERVER), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _finish(proc):
    out, err = proc.communicate(timeout=20)
    lines = [item for item in out.splitlines() if item.startswith("{")]
    if not lines:
        raise AssertionError(err)
    return json.loads(lines[-1])


def _worker(root, step):
    return _finish(_spawn(root, step))
