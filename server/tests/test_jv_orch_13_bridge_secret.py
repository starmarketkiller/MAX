"""JV-ORCH-13 — real Windows ACL and rotation for the candidate secret.

Rollback: delete this file and server/jarvis_v1/bridge_secret.py, and restore
the previous secret write in desktop_bridge.py.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from orchestrator_v1.core.orchestrator import Orchestrator
from jarvis_v1.bridge_secret import ensure_trial_dir, load_or_create, rotate
from jarvis_v1.desktop_bridge import DesktopBridge, trial_operator
from jarvis_v1.desktop_candidate import STATUS_BODY, sign
from jarvis_v1.desktop_capability import PLAN_BODY, exposed_bodies
from test_jv_orch_10_desktop_bridge import (
    CANDIDATE, PY312, PY314, SERVER, _client, _running, _wait_endpoint)

REPORTS = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2")
OPERATOR = "jv-orch-13"
PROTECTED = (1504, 7140, 20364, 16204)


def test_real_acl_names_only_the_current_user(tmp_path):
    material = load_or_create(tmp_path)
    path = tmp_path / "bridge.secret"
    assert path.read_text(encoding="utf-8").strip() == material
    identities = _identities(path)
    user = os.environ["USERNAME"]
    assert identities
    assert all(row["identity"].endswith("\\" + user) for row in identities)
    assert not any(row["identity"].endswith("\\SYSTEM") or "Administrators" in row["identity"]
                   for row in identities)
    again = load_or_create(tmp_path)
    assert again == material
    evidence = {
        "identities": identities,
        "system_or_administrators_on_dacl": False,
        "second_account_access": "NOT_DEMONSTRATED",
        "same_user_process_can_read": True,
        "localhost_is_authentication": False,
        "secret_recorded": False,
    }
    (REPORTS / "JV_ORCH_13_ACL_OBSERVATION.json").write_text(
        json.dumps(evidence, indent=2), encoding="utf-8")
    assert material not in json.dumps(evidence)


def test_corrupt_symlink_and_failed_check_stay_closed(tmp_path, monkeypatch):
    load_or_create(tmp_path)
    path = tmp_path / "bridge.secret"
    path.write_text("short", encoding="utf-8")
    with pytest.raises(PermissionError, match="SECRET_CORRUPT"):
        load_or_create(tmp_path)
    assert path.read_text(encoding="utf-8") == "short"
    fresh = tmp_path / "new"
    fresh.mkdir()

    def _reject(target):
        raise PermissionError("ACL_UNVERIFIED")

    monkeypatch.setattr("jarvis_v1.bridge_secret.assert_owner_only", _reject)
    with pytest.raises(PermissionError, match="ACL_UNVERIFIED"):
        load_or_create(fresh)
    assert not (fresh / "bridge.secret").exists()
    link = tmp_path / "linked"
    try:
        os.symlink(fresh, link, target_is_directory=True)
    except OSError:
        return
    with pytest.raises(PermissionError, match="PATH_DENIED"):
        ensure_trial_dir(link)


def test_corrupt_secret_does_not_open_the_listener(tmp_path):
    load_or_create(tmp_path)
    (tmp_path / "bridge.secret").write_text("short", encoding="utf-8")
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["NEXUS_DESKTOP_TRIAL"] = "1"
    env["NEXUS_MISSION_OPERATORS"] = OPERATOR
    env["NEXUS_DESKTOP_TRIAL_DIR"] = str(tmp_path)
    completed = subprocess.run(
        [str(PY312), "-m", "jarvis_v1.desktop_bridge"],
        cwd=str(SERVER), env=env, capture_output=True, text=True, timeout=20)
    assert completed.returncode == 4
    assert completed.stdout.strip() == "SECRET_CORRUPT"
    assert "short" not in completed.stdout
    assert not (tmp_path / "endpoint.json").exists()


def test_rotation_rejects_the_previous_secret_and_keeps_the_nonce(tmp_path):
    secret = load_or_create(tmp_path)
    host = type("Host", (), {})()
    host.orchestrator = Orchestrator(str(tmp_path / "queue.json"), str(tmp_path / "ledger.jsonl"))
    bridge = DesktopBridge(
        host, secret, OPERATOR, state_path=tmp_path / "state.json", expires_at=time.time() + 900)
    first = sign(secret, STATUS_BODY, nonce="once")
    assert bridge.handle_line(json.dumps(first).encode("utf-8"))["code"] == "STATUS"
    rotated = rotate(tmp_path)
    assert rotated != secret
    identities = _identities(tmp_path / "bridge.secret")
    assert all(row["identity"].endswith("\\" + os.environ["USERNAME"]) for row in identities)
    bridge.adopt_secret(rotated)
    stale = sign(rotated, STATUS_BODY, nonce="once")
    assert bridge.handle_line(json.dumps(stale).encode("utf-8"))["code"] == "UNAUTHORIZED"
    old = sign(secret, STATUS_BODY)
    assert bridge.handle_line(json.dumps(old).encode("utf-8"))["code"] == "UNAUTHORIZED"
    accepted = sign(rotated, STATUS_BODY)
    assert bridge.handle_line(json.dumps(accepted).encode("utf-8"))["code"] == "STATUS"
    expired = sign(rotated, STATUS_BODY, timestamp=int(time.time()) - 120)
    assert bridge.handle_line(json.dumps(expired).encode("utf-8"))["code"] == "UNAUTHORIZED"
    altered = sign(rotated, PLAN_BODY)
    altered["body"] = altered["body"] + " "
    assert bridge.handle_line(json.dumps(altered).encode("utf-8"))["code"] == "UNAUTHORIZED"
    other = sign(rotated, b'{"command":"/mission engineering"}')
    assert bridge.handle_line(json.dumps(other).encode("utf-8"))["code"] == "COMMAND_REJECTED"
    assert exposed_bodies() == {PLAN_BODY}
    with pytest.raises(PermissionError, match="BLOCKED_AUTH_BOUNDARY"):
        trial_operator("admin")
    ledger = tmp_path / "ledger.jsonl"
    text = ledger.read_text(encoding="utf-8") if ledger.is_file() else ""
    assert secret not in text
    assert rotated not in text


def test_restart_after_rotation_keeps_one_claim(tmp_path):
    alive = {pid: _running(pid) for pid in PROTECTED}
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["NEXUS_DESKTOP_TRIAL"] = "1"
    env["NEXUS_MISSION_OPERATORS"] = OPERATOR
    env["NEXUS_DESKTOP_TRIAL_DIR"] = str(tmp_path)
    first = _start(env)
    try:
        endpoint = _wait_endpoint(tmp_path, first)
        previous = (tmp_path / "bridge.secret").read_text(encoding="utf-8").strip()
        view = _client(tmp_path, endpoint, widget=False)
        assert view.returncode == 0, view.stderr
        assert "proposte 14" in view.stdout
        assert "PLANNED_NOT_AUTHORIZED" in view.stdout
        assert previous not in view.stdout
        _stop(tmp_path, first)
        assert previous not in _read(first)
        (tmp_path / "stop").unlink()
        (tmp_path / "endpoint.json").unlink()
        rotate(tmp_path)
        current = (tmp_path / "bridge.secret").read_text(encoding="utf-8").strip()
        assert current != previous
        assert _identities(tmp_path / "bridge.secret")
        second = _start(env)
        try:
            restarted = _wait_endpoint(tmp_path, second)
            old_path = tmp_path / "previous.material"
            old_path.write_text(previous, encoding="utf-8")
            denied = _client(tmp_path, restarted, widget=False, secret=old_path)
            assert "ERRORE UNAUTHORIZED" in denied.stdout
            replay = _client(tmp_path, restarted, widget=False)
            assert "eseguito False" in replay.stdout
            assert "proposte 14" in replay.stdout
            ledger = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
            assert ledger.count('"event_type": "TASK_CLAIMED"') == 1
            assert ledger.count('"event_type": "RESULT_DELIVERED"') == 1
            assert previous not in ledger and current not in ledger
            trace = {
                "status": "SECURITY_PASS_CANDIDATE",
                "allowlist": ["/mission run plan"],
                "proposals": 14,
                "plan_state": "PLANNED_NOT_AUTHORIZED",
                "claim_count": 1,
                "result_delivered": 1,
                "old_secret_rejected_after_rotation": True,
                "second_account_access": "NOT_DEMONSTRATED",
                "same_user_residual": True,
                "protected_pids": {str(pid): was for pid, was in alive.items()},
                "secret_recorded": False,
            }
            (REPORTS / "JV_ORCH_13_BRIDGE_TRACE.json").write_text(
                json.dumps(trace, indent=2), encoding="utf-8")
        finally:
            _stop(tmp_path, second)
            assert current not in _read(second)
    finally:
        if first.poll() is None:
            _stop(tmp_path, first)
    for pid, was in alive.items():
        assert _running(pid) is was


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


def _read(process: subprocess.Popen) -> str:
    if process.poll() is None:
        return ""
    stdout, stderr = process.communicate(timeout=5)
    return (stdout or "") + (stderr or "")


def _identities(path: Path) -> list[dict]:
    script = (
        f"$acl = Get-Acl -LiteralPath '{path}'\n"
        "$acl.Access | ForEach-Object { "
        "Write-Output ($_.IdentityReference.Value + '|' + $_.FileSystemRights) }"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, text=True, timeout=20, check=True)
    rows = []
    for line in completed.stdout.splitlines():
        if "|" not in line:
            continue
        identity, rights = line.split("|", 1)
        rows.append({"identity": identity, "rights": rights})
    return rows
