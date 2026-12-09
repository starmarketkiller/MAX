"""JV-ORCH-11 — reusable allowlist, lifecycle, and candidate-without-service.

Rollback: delete this file and desktop_capability.py, and restore the
allowlist constants in desktop_bridge.py to the JV-ORCH-10 literals.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from test_jv_orch_10_desktop_bridge import (
    CANDIDATE, OPERATOR, PY312, PY314, SECRET, SERVER, _bridge, _claims,
    _running, _wait_endpoint)
from jarvis_v1.desktop_capability import EXPOSED, PLAN_BODY, exposed_bodies
from jarvis_v1.desktop_candidate import STATUS_BODY, sign

PROTECTED = (1504, 7140, 20364, 16204)


def test_only_the_plan_capability_is_exposed():
    assert exposed_bodies() == {PLAN_BODY}
    assert [row["capability_id"] for row in EXPOSED] == ["mission_plan_consult"]
    assert EXPOSED[0]["exposed"] is True
    assert EXPOSED[0]["permissions"] == []
    assert EXPOSED[0]["budget"]["numeric"] == "UNKNOWN"
    assert EXPOSED[0]["provenance"] == "local_deterministic"


def test_stale_replay_and_altered_body_are_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    bridge, service = _bridge(tmp_path)
    first = sign(SECRET, STATUS_BODY, nonce="same-nonce")
    assert bridge.handle_line(json.dumps(first).encode("utf-8"))["code"] == "STATUS"
    again = bridge.handle_line(json.dumps(first).encode("utf-8"))
    assert again["code"] == "UNAUTHORIZED"
    stale = sign(SECRET, STATUS_BODY, timestamp=int(time.time()) - 120)
    assert bridge.handle_line(json.dumps(stale).encode("utf-8"))["code"] == "UNAUTHORIZED"
    signed = sign(SECRET, PLAN_BODY)
    signed["body"] = signed["body"] + " "
    assert bridge.handle_line(json.dumps(signed).encode("utf-8"))["code"] == "UNAUTHORIZED"
    assert _claims(service) == []


def test_restart_reuses_the_same_task(tmp_path):
    alive = {pid: _running(pid) for pid in PROTECTED}
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["NEXUS_DESKTOP_TRIAL"] = "1"
    env["NEXUS_MISSION_OPERATORS"] = OPERATOR
    env["NEXUS_DESKTOP_TRIAL_DIR"] = str(tmp_path)
    first = _start(env)
    try:
        endpoint = _wait_endpoint(tmp_path, first)
        secret = (tmp_path / "bridge.secret").read_text(encoding="utf-8").strip()
        published = (tmp_path / "endpoint.json").read_text(encoding="utf-8")
        assert secret not in published
        view = _run_client(tmp_path, endpoint)
        assert view.returncode == 0, view.stderr
        assert "servizio presente" in view.stdout
        assert "proposte 14" in view.stdout
        assert "eseguito True" in view.stdout
        assert secret not in view.stdout
        task = next(line for line in view.stdout.splitlines() if line.startswith("task "))
        _stop(tmp_path, first)
        stop = tmp_path / "stop"
        stop.unlink()
        (tmp_path / "endpoint.json").unlink()
        second = _start(env)
        try:
            restarted = _wait_endpoint(tmp_path, second)
            assert restarted["pid"] != endpoint["pid"]
            status = _run_client(tmp_path, restarted, status=True)
            assert "servizio presente" in status.stdout
            assert "mission_plan_consult" in status.stdout
            replay = _run_client(tmp_path, restarted)
            assert task in replay.stdout
            assert "eseguito False" in replay.stdout
            ledger = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
            assert ledger.count('"event_type": "TASK_CLAIMED"') == 1
            assert ledger.count('"event_type": "RESULT_DELIVERED"') == 1
            trace = {
                "trial_id": restarted["trial_id"],
                "first_pid": endpoint["pid"],
                "restarted_pid": restarted["pid"],
                "server_interpreter": restarted["interpreter"],
                "client_interpreter": str(PY314),
                "first_view": view.stdout,
                "status_view": status.stdout,
                "replay_after_restart": replay.stdout,
                "claim_count": 1,
                "result_delivered": 1,
                "protected_pids": {str(pid): was for pid, was in alive.items()},
            }
            Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2\JV_ORCH_11_END_TO_END_TRACE.json").write_text(
                json.dumps(trace, indent=2), encoding="utf-8")
        finally:
            _stop(tmp_path, second)
    finally:
        if first.poll() is None:
            _stop(tmp_path, first)
    for pid, was in alive.items():
        assert _running(pid) is was


def test_candidate_window_works_while_the_service_is_absent(tmp_path):
    secret = tmp_path / "bridge.secret"
    secret.write_text("o" * 32, encoding="utf-8")
    offline = subprocess.run(
        [str(PY314), str(CANDIDATE), "--offline", "--once", "--widget",
         "--secret-file", str(secret)],
        capture_output=True, text=True, timeout=20)
    assert offline.returncode == 0, offline.stderr
    assert "servizio assente" in offline.stdout
    assert "ERRORE LINK_DISABLED" in offline.stdout
    assert "WIDGET_OK" in offline.stdout
    assert "COMPLETED" not in offline.stdout
    assert "o" * 32 not in offline.stdout


def _start(env: dict) -> subprocess.Popen:
    return subprocess.Popen(
        [str(PY312), "-m", "jarvis_v1.desktop_bridge"],
        cwd=str(SERVER), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _stop(tmp_path: Path, process: subprocess.Popen) -> None:
    (tmp_path / "stop").write_text("stop", encoding="utf-8")
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.terminate()
        process.wait(timeout=8)


def _run_client(tmp_path, endpoint, *, status=False):
    command = [
        str(PY314), str(CANDIDATE), "--host", "127.0.0.1",
        "--port", str(endpoint["port"]),
        "--secret-file", str(tmp_path / "bridge.secret"),
        "--once", "--timeout", "30",
    ]
    if status:
        command.append("--status")
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return subprocess.run(command, capture_output=True, text=True, timeout=40, env=env)
