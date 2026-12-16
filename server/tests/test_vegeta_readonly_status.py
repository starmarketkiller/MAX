"""Candidate checks for the isolated status-readonly projection.

The grants, tokens, and checkouts in this file are synthetic. The tests do
not bind port 8765, start the chat gateway, open the Vault, or start
MetaTrader.
"""
from __future__ import annotations

import json
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest

from jarvis_v1.awareness.export_status import status_export
from jarvis_v1.awareness.grant import ReadGrant
from jarvis_v1.awareness.readonly_projection import build_receipt, classify_bool
from jarvis_v1.awareness.skills import _git_dir, _head
from jarvis_v1.desktop.status_view import format_status, grant as desktop_grant
from jarvis_v1.performance.readonly_status_loopback import (
    ReadonlyStatusConfig,
    fetch_status,
    peer_allowed,
    serve_readonly,
)

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = ROOT
EXPORT_SCHEMA = json.loads((ROOT / "NEXUS_JV07_LOCAL_CHAT" / "JARVIS_STATUS_EXPORT_V1.schema.json").read_text(encoding="utf-8"))
RECEIPT_SCHEMA = json.loads((ROOT / "NEXUS_JV07_LOCAL_CHAT" / "JARVIS_STATUS_READ_RECEIPT_V1.schema.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc)
SECRET = "synthetic-queue-secret"
OPS_LEDGER = Path(r"C:\Users\User\ClaudeWork\MAX\server\orchestrator_v1\runtime_state\event_ledger_v1.jsonl")


def status_grant(*, expires=None, revoked=False, skills=("get_nexus_status",)):
    return ReadGrant(
        "status-reader", "status-session", frozenset(skills),
        session_generation=4, revoked=revoked,
        expires_at=NOW + timedelta(hours=1) if expires is None else expires,
    )


def git_checkout(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=synthetic@example.invalid", "-c", "user.name=synthetic",
         "commit", "--allow-empty", "-m", "synthetic"],
        cwd=path, check=True, capture_output=True,
    )


def write_queue(path: Path) -> bytes:
    runtime = path / "server" / "orchestrator_v1" / "runtime_state"
    runtime.mkdir(parents=True, exist_ok=True)
    payload = {"TASK_SYNTHETIC": {
        "task_id": "TASK_SYNTHETIC",
        "state": "BLOCKED",
        "executor": "TIER4_CODEX",
        "updated_at": "2026-12-03T17:00:00+00:00",
        "manifest": {"title": "synthetic"},
        "action_params": {"secret": SECRET},
    }}
    target = runtime / "task_queue_v1.json"
    target.write_text(json.dumps(payload), encoding="utf-8")
    return target.read_bytes()


def packet(reachable, ollama, commit="a" * 40):
    return {"limits": [], "facts": [
        {"subject": "repository", "commit": commit, "source": ".git/HEAD", "verification": "verified"},
        {"subject": "local_gateway", "reachable": reachable, "ollama_reachable": ollama,
         "source": "127.0.0.1:8765/v1/jarvis/health", "verification": "verified"},
    ]}


@contextmanager
def running(config):
    server = serve_readonly(config, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        assert host == "127.0.0.1"
        assert port != 8765
        yield f"http://{host}:{port}/v1/jarvis/status", port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_unknown_is_not_stored_as_false():
    assert classify_bool(True, present=True) == "OBSERVED_POSITIVE"
    assert classify_bool(False, present=True) == "OBSERVED_NEGATIVE"
    assert classify_bool(None, present=True) == "UNKNOWN"
    assert classify_bool(None, present=False) == "SOURCE_ABSENT"
    assert classify_bool(False, present=True, stale=True) == "SOURCE_STALE"
    assert classify_bool(False, present=True, denied=True) == "AUTHORIZATION_DENIED"
    assert classify_bool(False, present=True, transport=True) == "TRANSPORT_ERROR"
    with pytest.raises(ValueError, match="OBSERVATION_UNKNOWN"):
        status_export(packet(True, None), status_grant(), generated_at=NOW)
    with pytest.raises(ValueError, match="OBSERVATION_UNKNOWN"):
        status_export({"facts": []}, status_grant(), generated_at=NOW)
    export = status_export(packet(False, False), status_grant(), generated_at=NOW)
    jsonschema.validate(export, EXPORT_SCHEMA)
    assert export["gateway"]["reachable"] is False
    assert export["gateway"]["ollama_reachable"] is False
    assert export["revision"] == 2
    receipt = build_receipt(packet(False, False), status_grant(), request_id="b" * 32,
                            generated_at=NOW, now=NOW, schema=EXPORT_SCHEMA)
    jsonschema.validate(receipt, RECEIPT_SCHEMA)
    states = {item["subject"]: item["state"] for item in receipt["observations"]}
    assert states["gateway.reachable"] == "OBSERVED_NEGATIVE"
    assert states["gateway.ollama_reachable"] == "OBSERVED_NEGATIVE"
    assert receipt["contract_constants"][0]["state"] == "UNKNOWN"
    withheld = build_receipt(packet(False, None), status_grant(), request_id="c" * 32,
                             generated_at=NOW, now=NOW, schema=EXPORT_SCHEMA)
    assert withheld["export"] is None
    assert withheld["outcome"] == "DEGRADED"
    ollama = next(item for item in withheld["observations"] if item["subject"] == "gateway.ollama_reachable")
    assert ollama["state"] == "UNKNOWN"
    assert ollama["value"] is None


def test_grant_expiry_is_separate_from_snapshot_freshness():
    expired = status_grant(expires=NOW - timedelta(seconds=1))
    with pytest.raises(PermissionError, match="GRANT_EXPIRED"):
        expired.require("get_nexus_status", now=NOW)
    both = status_grant(expires=NOW - timedelta(seconds=1), revoked=True)
    with pytest.raises(PermissionError, match="GRANT_REVOKED"):
        both.require_status(now=NOW)
    with pytest.raises(PermissionError, match="SCOPE_REJECTED"):
        desktop_grant().require_status(now=NOW)
    with pytest.raises(PermissionError, match="GRANT_EXPIRY_REQUIRED"):
        ReadGrant("status-reader", "status-session", frozenset({"get_nexus_status"})).require_status()
    stale = build_receipt(
        packet(True, True), status_grant(), request_id="d" * 32,
        generated_at=NOW - timedelta(hours=1), now=NOW, schema=EXPORT_SCHEMA,
    )
    assert stale["grant"]["state"] == "VALID"
    assert stale["snapshot"]["state"] == "SOURCE_STALE"
    assert stale["outcome"] == "DEGRADED"
    assert stale["export"]["gateway"]["reachable"] is True
    text = format_status({"limits": [], "facts": [{
        "subject": "local_gateway", "verification": "verified",
        "reachable": None, "ollama_reachable": None,
    }]})
    assert "Gateway locale: UNKNOWN." in text
    assert "Ollama: UNKNOWN." in text


def test_pointer_file_reads_only_the_designated_gitdir(tmp_path, monkeypatch):
    parent = tmp_path / "parent"
    git_checkout(parent)
    child = parent / "child"
    child.mkdir()
    assert _git_dir(child) is None
    assert _head(child, timeout_s=2) is None
    designated = _head(CANDIDATE, timeout_s=2)
    # TC-06: the pointer resolution only exists when the candidate is a LINKED WORKTREE (".git" is a file). The isolated suite checkout is a
    # real clone (".git" is a directory), where the same read is a plain gitdir: the key must be absent, not mistaken for a pointer.
    if (CANDIDATE / ".git").is_file():
        assert designated["resolution"] == "gitdir-pointer"
        assert designated["commit"]
    else:
        assert (CANDIDATE / ".git").is_dir()
        assert designated is not None and designated.get("resolution") != "gitdir-pointer"
    linked = tmp_path / "linked"
    gitdir = tmp_path / "linked.git"
    gitdir.mkdir()
    (gitdir / "HEAD").write_text("ref: refs/heads/candidate\n", encoding="utf-8")
    linked.mkdir()
    (linked / ".git").write_text("gitdir: ../linked.git\n", encoding="utf-8")
    monkeypatch.setattr("jarvis_v1.awareness.skills._git_rev_parse", lambda *args, **kwargs: None)
    fact = _head(linked, timeout_s=2)
    assert fact["resolution"] == "gitdir-pointer"
    assert fact["ref"] == "ref: refs/heads/candidate"
    assert "commit" not in fact
    assert "canonical" not in fact["ref"]


def test_injected_clock_is_the_only_expiry_clock(tmp_path):
    root = tmp_path / "old"
    git_checkout(root)
    frozen = datetime(2020, 1, 1, tzinfo=timezone.utc)
    token = "synthetic-status-token"
    config = ReadonlyStatusConfig(
        root=root,
        grants={token: status_grant(expires=frozen + timedelta(minutes=10))},
        health_probe=lambda _timeout: {"reachable": True, "ollama_reachable": True},
        now=lambda: frozen,
    )
    with running(config) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
    assert result["http_status"] == 200
    assert result["receipt"]["outcome"] == "OK"
    assert result["receipt"]["grant"]["state"] == "VALID"


def test_loopback_reads_are_scoped_and_leave_no_side_effects(tmp_path):
    root = tmp_path / "checkout"
    git_checkout(root)
    queue_before = write_queue(root)
    ledger_before = OPS_LEDGER.stat().st_mtime_ns if OPS_LEDGER.exists() else None
    candidate_ledger = root / "server" / "orchestrator_v1" / "runtime_state" / "event_ledger_v1.jsonl"
    audit = tmp_path / "audit" / "events.jsonl"
    token = "synthetic-status-token"
    calls = []

    def probe(timeout_s):
        calls.append(timeout_s)
        return {"reachable": True, "ollama_reachable": True}

    config = ReadonlyStatusConfig(
        root=root,
        grants={token: status_grant()},
        health_probe=probe,
        ledger_path=str(audit),
        now=lambda: NOW,
        source_timeout_s=2,
        overall_timeout_s=5,
    )
    with running(config) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["transport"] == "OK"
        assert result["http_status"] == 200
        assert result["retries"] == 0
        receipt = result["receipt"]
        jsonschema.validate(receipt, RECEIPT_SCHEMA)
        jsonschema.validate(receipt["export"], EXPORT_SCHEMA)
        assert receipt["outcome"] == "OK"
        assert receipt["scope"] == "status-readonly"
        assert receipt["identity"] == "status-reader"
        assert receipt["export"]["missions"] == {"read": False, "authorized": []}
        assert receipt["export"]["capabilities"] == []
        assert SECRET not in json.dumps(receipt)
        assert token not in json.dumps(receipt)
        assert "ClaudeWork" not in json.dumps(receipt)
        denied = fetch_status(url, "different-chat-token", authorized_port=port, timeout=5)
        assert denied["http_status"] == 401
        assert denied["receipt"]["outcome"] == "AUTHORIZATION_DENIED"
        query = urllib.request.Request(url + "?path=C:/secret", method="GET",
                                       headers={"Authorization": f"Bearer {token}"})
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(query, timeout=5)
        assert caught.value.code == 400
        malformed = json.loads(caught.value.read().decode("utf-8"))
        assert malformed["outcome"] == "MALFORMED"
        assert "secret" not in json.dumps(malformed).lower() or "AUTHORIZATION" in json.dumps(malformed)
        posted = urllib.request.Request(
            url, data=b'{"command":"dir","prompt":"run"}', method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as posted_error:
            urllib.request.urlopen(posted, timeout=5)
        assert posted_error.value.code == 400
        assert b"dir" not in posted_error.value.read()
    assert len(calls) == 1
    assert calls[0] <= 2
    assert queue_before == (root / "server" / "orchestrator_v1" / "runtime_state" / "task_queue_v1.json").read_bytes()
    assert not candidate_ledger.exists()
    if ledger_before is not None:
        assert OPS_LEDGER.stat().st_mtime_ns == ledger_before
    lines = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    assert lines
    assert {line["event_type"] for line in lines} == {"FILE_READ"}
    assert all(line["task_id"] is None for line in lines)
    assert token not in audit.read_text(encoding="utf-8")
    assert {line["payload"]["scope"] for line in lines} == {"status-readonly"}
    assert "OK" in {line["payload"]["outcome"] for line in lines}
    assert "status-reader" in {line["payload"]["identity"] for line in lines}


def test_degraded_revoked_expired_stale_and_unreachable(tmp_path):
    root = tmp_path / "checkout"
    git_checkout(root)
    write_queue(root)
    token = "synthetic-status-token"
    degraded = ReadonlyStatusConfig(
        root=root,
        grants={token: status_grant()},
        health_probe=lambda _timeout: {"reachable": False, "ollama_reachable": None},
        now=lambda: NOW,
    )
    with running(degraded) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["http_status"] == 200
        receipt = result["receipt"]
        assert receipt["outcome"] == "DEGRADED"
        assert receipt["export"] is None
        states = {item["subject"]: item["state"] for item in receipt["observations"]}
        assert states["gateway.reachable"] == "OBSERVED_NEGATIVE"
        assert states["gateway.ollama_reachable"] == "UNKNOWN"
    revoked = ReadonlyStatusConfig(
        root=root, grants={token: status_grant(revoked=True)}, now=lambda: NOW,
        health_probe=lambda _timeout: (_ for _ in ()).throw(AssertionError("read after revoke")),
    )
    with running(revoked) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["http_status"] == 403
        assert result["receipt"]["outcome"] == "GRANT_REVOKED"
        assert result["receipt"]["export"] is None
    expired = ReadonlyStatusConfig(
        root=root, grants={token: status_grant(expires=NOW - timedelta(seconds=5))}, now=lambda: NOW,
        health_probe=lambda _timeout: (_ for _ in ()).throw(AssertionError("read after expiry")),
    )
    with running(expired) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["http_status"] == 403
        assert result["receipt"]["outcome"] == "GRANT_EXPIRED"
    scoped = ReadonlyStatusConfig(
        root=root,
        grants={token: status_grant(skills=("get_nexus_status", "list_active_missions"))},
        now=lambda: NOW,
        health_probe=lambda _timeout: (_ for _ in ()).throw(AssertionError("mission scope read")),
    )
    with running(scoped) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["http_status"] == 403
        assert result["receipt"]["outcome"] == "SCOPE_REJECTED"
    absent = ReadonlyStatusConfig(root=root, grants={token: status_grant()}, health_probe=None, now=lambda: NOW)
    with running(absent) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["receipt"]["outcome"] == "DEGRADED"
        states = {item["subject"]: item["state"] for item in result["receipt"]["observations"]}
        assert states["gateway.reachable"] == "SOURCE_ABSENT"
        assert states["gateway.ollama_reachable"] == "SOURCE_ABSENT"
    stale = ReadonlyStatusConfig(
        root=root, grants={token: status_grant()}, now=lambda: NOW,
        generated_at=NOW - timedelta(hours=2),
        health_probe=lambda _timeout: {"reachable": True, "ollama_reachable": False},
    )
    with running(stale) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["receipt"]["snapshot"]["state"] == "SOURCE_STALE"
        assert result["receipt"]["grant"]["state"] == "VALID"
        assert result["receipt"]["outcome"] == "DEGRADED"
    incompatible = ReadonlyStatusConfig(
        root=root, grants={token: status_grant()}, now=lambda: NOW,
        health_probe=lambda _timeout: {"reachable": True, "ollama_reachable": True},
        export_fn=lambda *args, **kwargs: {"schema": "BROKEN"},
    )
    with running(incompatible) as (url, port):
        result = fetch_status(url, token, authorized_port=port, timeout=5)
        assert result["http_status"] == 422
        assert result["receipt"]["outcome"] == "INCOMPATIBLE"
        assert result["receipt"]["export"] is None
    closed_socket = socket.socket()
    closed_socket.bind(("127.0.0.1", 0))
    closed_port = closed_socket.getsockname()[1]
    closed_socket.close()
    closed = fetch_status(
        f"http://127.0.0.1:{closed_port}/v1/jarvis/status", token,
        authorized_port=closed_port, timeout=2,
    )
    assert closed["transport"] in {"TRANSPORT_ERROR", "TIMEOUT"}
    assert closed["http_status"] is None
    assert closed["retries"] == 0
    assert closed["token_transmitted"] is False
    assert closed["receipt"]["outcome"] == closed["transport"]
    assert peer_allowed("10.0.0.8") is False
    with pytest.raises(RuntimeError, match="LOOPBACK_ONLY"):
        serve_readonly(degraded, 8765)


def test_timeout_makes_one_attempt(tmp_path):
    root = tmp_path / "checkout"
    git_checkout(root)
    token = "synthetic-status-token"
    started = threading.Event()
    release = threading.Event()
    calls = []

    def probe(timeout_s):
        calls.append(timeout_s)
        started.set()
        release.wait(5)
        return {"reachable": True, "ollama_reachable": True}

    config = ReadonlyStatusConfig(
        root=root, grants={token: status_grant()}, health_probe=probe, now=lambda: NOW,
        source_timeout_s=2, overall_timeout_s=3,
    )
    with running(config) as (url, port):
        holder = {}

        def client():
            holder["result"] = fetch_status(url, token, authorized_port=port, timeout=5)

        thread = threading.Thread(target=client)
        thread.start()
        assert started.wait(4)
        time.sleep(3.2)
        assert calls and len(calls) == 1
        release.set()
        thread.join(5)
        assert holder["result"]["http_status"] == 504
        assert holder["result"]["receipt"]["outcome"] == "TIMEOUT"
        assert holder["result"]["retries"] == 0
        assert len(calls) == 1
