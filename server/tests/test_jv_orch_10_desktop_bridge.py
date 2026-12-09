"""JV-ORCH-10 — candidate desktop process to a trial JarvisService.

The client process is Python 3.14 and imports only the candidate module.
Rollback: delete this file, desktop_bridge.py and desktop_candidate.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest

from test_b02_jarvis_indirect_execution_boundary import _service
from jarvis_v1.desktop_bridge import DesktopBridge, trial_operator
from jarvis_v1.desktop_candidate import PLAN_BODY, exchange, render
from jarvis_v1.mission_planner import PlanSources

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"
PY312 = Path(r"C:\Users\User\AppData\Local\Programs\Python\Python312\python.exe")
PY314 = Path(r"C:\Users\User\AppData\Local\Python\pythoncore-3.14-64\python.exe")
CANDIDATE = SERVER / "jarvis_v1" / "desktop_candidate.py"
MASTER = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2\NEXUS_RICERCA_MASTER_UNICO_v100.md")
KNOWN_MASTER = "1386cfd8cdce11c65e1b1f90b346b37e632bbc078a624fa124e3d2f7f6d3252f"
OPERATOR = "jv-orch-10"
SECRET = "h" * 32
PROTECTED = (1504, 7140, 20364, 16204)


def _bridge(tmp_path, *, expires_at=None, flag="1"):
    os.environ["NEXUS_DESKTOP_TRIAL"] = flag
    os.environ["NEXUS_MISSION_OPERATORS"] = OPERATOR
    service = _service(tmp_path)
    return DesktopBridge(
        service, SECRET, OPERATOR,
        state_path=tmp_path / "bridge_state.json",
        expires_at=expires_at if expires_at is not None else time.time() + 600,
    ), service


def _ask(bridge, body=PLAN_BODY, secret=SECRET):
    envelope = __import__("jarvis_v1.desktop_candidate", fromlist=["sign"]).sign(secret, body)
    return bridge.handle_line(json.dumps(envelope).encode("utf-8"))


def _claims(service):
    return [row for row in service.ledger.read_all() if row["event_type"] == "TASK_CLAIMED"]


def test_admin_fallback_is_refused():
    with pytest.raises(PermissionError, match="BLOCKED_AUTH_BOUNDARY"):
        trial_operator("")
    with pytest.raises(PermissionError, match="BLOCKED_AUTH_BOUNDARY"):
        trial_operator("admin")
    with pytest.raises(PermissionError, match="BLOCKED_AUTH_BOUNDARY"):
        trial_operator("jv-orch-10,other")


def test_request_text_cannot_select_another_command_or_operator(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    bridge, service = _bridge(tmp_path)
    for body in (
        b'{"command":"/mission run plan","approval":true}',
        b'{"command":"/mission run plan","user_id":"admin"}',
        b'{"command":"shell"}',
        b'{"command":"compra ora XAUUSD"}',
    ):
        result = _ask(bridge, body)
        assert result["code"] == "COMMAND_REJECTED"
    assert _claims(service) == []
    wrong = _ask(bridge, PLAN_BODY, secret="x" * 32)
    assert wrong["code"] == "UNAUTHORIZED"
    assert _claims(service) == []


def test_disabled_link_does_not_execute(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    bridge, service = _bridge(tmp_path, flag="0")
    result = _ask(bridge)
    assert result["code"] == "LINK_DISABLED"
    assert _claims(service) == []


def test_timeout_stays_blocked_and_is_not_shown_as_completed(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    bridge, service = _bridge(tmp_path)
    folder = tmp_path / "sources"
    folder.mkdir()
    master = folder / "master.md"
    report = folder / "report.json"
    master.write_text("master", encoding="utf-8")
    report.write_text("{}", encoding="utf-8")
    root = tmp_path / "engineering_mission_plan"
    root.mkdir()
    (root / "mission_plan.json").write_text("{}\n", encoding="utf-8")
    service._mission_plan_sources = PlanSources(
        master=master, report=report,
        expected_master_sha256=hashlib.sha256(master.read_bytes()).hexdigest(),
        expected_report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
    service._mission_plan_root = root

    def _timeout(*_args, **_kwargs):
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr("jarvis_v1.mission_planner.consult_plan", _timeout)
    result = _ask(bridge)
    assert result["ok"] is True
    assert result["status"] == "BLOCKED"
    assert result["status"] != "COMPLETED"
    text = render(result)
    assert "stato BLOCKED" in text
    assert "stato COMPLETED" not in text
    assert "nessun esito di missione" not in text


def test_expired_trial_does_not_execute(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", OPERATOR)
    bridge, service = _bridge(tmp_path, expires_at=time.time() - 5)
    result = _ask(bridge)
    assert result["code"] == "TRIAL_EXPIRED"
    assert _claims(service) == []


def test_candidate_process_shows_the_real_plan_and_replay(tmp_path):
    alive = {pid: _running(pid) for pid in PROTECTED}
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["NEXUS_DESKTOP_TRIAL"] = "1"
    env["NEXUS_MISSION_OPERATORS"] = OPERATOR
    env["NEXUS_DESKTOP_TRIAL_DIR"] = str(tmp_path)
    env["NEXUS_OTEL_TRIAL"] = "1"
    server = subprocess.Popen(
        [str(PY312), "-m", "jarvis_v1.desktop_bridge"],
        cwd=str(SERVER), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        endpoint = _wait_endpoint(tmp_path, server)
        assert endpoint["pid"] == server.pid
        assert endpoint["interpreter"].lower().endswith("python312\\python.exe")
        first = _client(tmp_path, endpoint, widget=True)
        assert first.returncode == 0, first.stderr
        assert "proposte 14" in first.stdout
        assert "piano PLANNED_NOT_AUTHORIZED" in first.stdout
        assert "provenienza local_deterministic" in first.stdout
        assert "eseguito True" in first.stdout
        assert "capability mission_plan_consult" in first.stdout
        assert f"master {KNOWN_MASTER}" in first.stdout
        assert "WIDGET_OK" in first.stdout
        assert "NEXUS_RICERCA" not in first.stdout
        assert "stato COMPLETED" in first.stdout
        task_line = next(line for line in first.stdout.splitlines() if line.startswith("task "))
        second = _client(tmp_path, endpoint, widget=False)
        assert "eseguito False" in second.stdout
        assert task_line in second.stdout
        ledger = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
        assert ledger.count('"event_type": "TASK_CLAIMED"') == 1
        wrong = tmp_path / "wrong.secret"
        wrong.write_text("z" * 32, encoding="utf-8")
        denied = _client(tmp_path, endpoint, secret=wrong, widget=False)
        assert "ERRORE UNAUTHORIZED" in denied.stdout
        assert "nessun esito di missione" in denied.stdout
        ledger = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
        assert ledger.count('"event_type": "TASK_CLAIMED"') == 1
        assert ledger.count('"event_type": "RESULT_DELIVERED"') == 1
        assert hashlib.sha256(MASTER.read_bytes()).hexdigest() == KNOWN_MASTER
        trace = {
            "trial_id": "jv-orch-10",
            "server_pid": endpoint["pid"],
            "server_interpreter": endpoint["interpreter"],
            "client_interpreter": str(PY314),
            "host": endpoint["host"],
            "port": endpoint["port"],
            "first_view": first.stdout,
            "replay_view": second.stdout,
            "unauthorized_view": denied.stdout,
            "claim_count": ledger.count('"event_type": "TASK_CLAIMED"'),
            "result_delivered": ledger.count('"event_type": "RESULT_DELIVERED"'),
            "master_sha256": KNOWN_MASTER,
            "protected_pids": {str(pid): was for pid, was in alive.items()},
        }
        Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2\JV_ORCH_10_END_TO_END_TRACE.json").write_text(
            json.dumps(trace, indent=2), encoding="utf-8")
    finally:
        (tmp_path / "stop").write_text("stop", encoding="utf-8")
        try:
            server.wait(timeout=8)
        except subprocess.TimeoutExpired:
            server.terminate()
            server.wait(timeout=8)
    for pid, was_alive in alive.items():
        assert _running(pid) is was_alive


def test_candidate_reports_link_loss_without_a_false_result():
    lost = subprocess.run(
        [str(PY314), str(CANDIDATE), "--host", "127.0.0.1", "--port", "9",
         "--secret-file", str(_scratch_secret()), "--once", "--timeout", "0.4"],
        capture_output=True, text=True, timeout=8)
    assert "ERRORE LINK_LOST" in lost.stdout
    assert "nessun esito di missione" in lost.stdout
    assert "COMPLETED" not in lost.stdout
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    try:
        stalled = subprocess.run(
            [str(PY314), str(CANDIDATE), "--host", "127.0.0.1", "--port", str(port),
             "--secret-file", str(_scratch_secret()), "--once", "--timeout", "0.4"],
            capture_output=True, text=True, timeout=8)
    finally:
        listener.close()
    assert "ERRORE LINK_LOST" in stalled.stdout
    assert "stato COMPLETED" not in stalled.stdout


def test_candidate_source_does_not_import_the_service_or_sdk():
    text = CANDIDATE.read_text(encoding="utf-8")
    assert "jarvis_v1.service" not in text
    assert "opentelemetry" not in text
    assert "subprocess" not in text


def _client(tmp_path, endpoint, *, widget, secret=None):
    secret_path = secret or (tmp_path / "bridge.secret")
    command = [
        str(PY314), str(CANDIDATE), "--host", "127.0.0.1",
        "--port", str(endpoint["port"]), "--secret-file", str(secret_path),
        "--once", "--timeout", "30",
    ]
    if widget:
        command.append("--widget")
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return subprocess.run(command, capture_output=True, text=True, timeout=40, env=env)


def _wait_endpoint(tmp_path, server):
    deadline = time.time() + 20
    path = tmp_path / "endpoint.json"
    while time.time() < deadline:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        if server.poll() is not None:
            raise AssertionError(server.stderr.read())
        time.sleep(0.05)
    raise AssertionError("endpoint missing")


def _running(pid: int) -> bool:
    import ctypes
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    return False


def _scratch_secret() -> Path:
    path = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2\_jv10_wrong.secret")
    path.write_text("q" * 32, encoding="utf-8")
    return path
