"""FIX 01 and FIX 02. Synthetic credentials only.

Platform tolerance: on this Windows host a socket timeout may overrun a
monotonic deadline by up to 0.75 seconds. A stacked pair of independent
timeouts would be visible well beyond that bound.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jarvis_v1.awareness.grant import ReadGrant
from jarvis_v1.performance.readonly_status_loopback import (
    FIX_VERSION,
    ReadonlyStatusConfig,
    fetch_status,
    project_status,
    validate_destination,
)

TOKEN = "synthetic-fix-token"
TOLERANCE_S = 0.75
PORT = 23456
NOW = datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc)


def _silent_transmit(*_args):
    raise AssertionError("token was transmitted")


def _result_hides_token(result: dict) -> None:
    assert TOKEN not in json.dumps(result)


def test_destination_is_rejected_before_the_token_is_attached(caplog):
    canonical = f"http://127.0.0.1:{PORT}/v1/jarvis/status"
    assert validate_destination(canonical, PORT) == canonical
    rejected = [
        "http://example.invalid/v1/jarvis/status",
        "http://8.8.8.8:23456/v1/jarvis/status",
        "http://localhost:23456/v1/jarvis/status",
        "http://[::1]:23456/v1/jarvis/status",
        "http://2130706433:23456/v1/jarvis/status",
        "https://127.0.0.1:23456/v1/jarvis/status",
        "http://127.0.0.1:8765/v1/jarvis/status",
        "http://127.0.0.1:8766/v1/jarvis/status",
        "http://127.0.0.1/v1/jarvis/status",
        "http://127.0.0.1:23456/v1/jarvis/health",
        "http://127.0.0.1:23456/v1/jarvis/status?next=http://example.invalid",
        "http://127.0.0.1:23456/v1/jarvis/status#fragment",
        "http://user:secret@127.0.0.1:23456/v1/jarvis/status",
        "http://127.0.0.1:23456/v1/jarvis/status/extra",
        "http://127.0.0.1:023456/v1/jarvis/status",
        "http://127.0.0.1:23456/v1/jarvis/status ",
        "not a url",
        "",
        canonical.replace("http://", "HTTP://"),
    ]
    caplog.set_level(logging.DEBUG)
    for url in rejected:
        result = fetch_status(url, TOKEN, authorized_port=PORT, timeout=5, _transmit=_silent_transmit)
        assert result["transport"] == "DESTINATION_REJECTED"
        assert result["token_transmitted"] is False
        assert result["redirect_followed"] is False
        assert result["retries"] == 0
        assert result["http_status"] is None
        _result_hides_token(result)
    mismatch = fetch_status(canonical, TOKEN, authorized_port=PORT + 1, timeout=5, _transmit=_silent_transmit)
    assert mismatch["transport"] == "DESTINATION_REJECTED"
    assert mismatch["token_transmitted"] is False
    _result_hides_token(mismatch)
    with pytest.raises(Exception):
        validate_destination(canonical, 8765)
    assert TOKEN not in "".join(record.getMessage() for record in caplog.records)


def test_immediate_refusal_does_not_send_the_token():
    def refuse(_port, _token, _deadline):
        error = ConnectionRefusedError(10061, "refused")
        error.token_transmitted = False
        raise error

    result = fetch_status(
        f"http://127.0.0.1:{PORT}/v1/jarvis/status", TOKEN,
        authorized_port=PORT, timeout=5, _transmit=refuse,
    )
    assert result["transport"] == "TRANSPORT_ERROR"
    assert result["token_transmitted"] is False
    assert result["retries"] == 0
    _result_hides_token(result)


def test_redirect_is_not_followed_and_proxy_is_not_used(monkeypatch):
    redirect_hits = []
    decoy_hits = []
    proxy_hits = []

    def serve_redirect(port_holder):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port_holder.append(server.getsockname()[1])
        server.settimeout(3)
        connection, _ = server.accept()
        data = b""
        connection.settimeout(1)
        while b"\r\n\r\n" not in data:
            data += connection.recv(1024)
        redirect_hits.append(data)
        connection.sendall(
            b"HTTP/1.1 302 Found\r\n"
            b"Location: http://127.0.0.1:9/v1/jarvis/status\r\n"
            b"Content-Length: 0\r\nConnection: close\r\n\r\n"
        )
        connection.close()
        server.close()

    def serve_decoy(port_holder, hits):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port_holder.append(server.getsockname()[1])
        server.settimeout(1.5)
        try:
            connection, _ = server.accept()
            hits.append(connection.recv(256))
            connection.close()
        except socket.timeout:
            pass
        server.close()

    redirect_port = []
    proxy_port = []
    redirect_thread = threading.Thread(target=serve_redirect, args=(redirect_port,))
    proxy_thread = threading.Thread(target=serve_decoy, args=(proxy_port, proxy_hits))
    redirect_thread.start()
    proxy_thread.start()
    while not redirect_port or not proxy_port:
        time.sleep(0.01)
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy_port[0]}")
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{proxy_port[0]}")
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{proxy_port[0]}")
    monkeypatch.setenv("ALL_PROXY", f"http://127.0.0.1:{proxy_port[0]}")
    url = f"http://127.0.0.1:{redirect_port[0]}/v1/jarvis/status"
    result = fetch_status(url, TOKEN, authorized_port=redirect_port[0], timeout=2)
    redirect_thread.join(3)
    proxy_thread.join(3)
    assert result["transport"] == "DESTINATION_REJECTED"
    assert result["redirect_followed"] is False
    assert result["retries"] == 0
    assert proxy_hits == []
    assert redirect_hits and TOKEN.encode() in redirect_hits[0]
    _result_hides_token(result)
    assert os.environ["HTTP_PROXY"].startswith("http://127.0.0.1:")


def test_one_monotonic_deadline_covers_a_slow_body_and_closes_it():
    closed = threading.Event()
    port_holder = []

    def drip():
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port_holder.append(server.getsockname()[1])
        server.settimeout(3)
        connection, _ = server.accept()
        data = b""
        connection.settimeout(1)
        while b"\r\n\r\n" not in data:
            piece = connection.recv(1024)
            if not piece:
                break
            data += piece
        connection.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Length: 40\r\n"
            b"Content-Type: application/json\r\nConnection: close\r\n\r\n"
        )
        try:
            for _ in range(40):
                time.sleep(0.2)
                connection.sendall(b"x")
        except OSError:
            closed.set()
        finally:
            connection.close()
            server.close()

    thread = threading.Thread(target=drip)
    thread.start()
    while not port_holder:
        time.sleep(0.01)
    deadline_s = 0.5
    started = time.monotonic()
    result = fetch_status(
        f"http://127.0.0.1:{port_holder[0]}/v1/jarvis/status",
        TOKEN, authorized_port=port_holder[0], timeout=deadline_s,
    )
    elapsed = time.monotonic() - started
    thread.join(2)
    assert result["transport"] == "TIMEOUT"
    assert result["retries"] == 0
    assert result["redirect_followed"] is False
    assert result["fix_version"] == FIX_VERSION
    _result_hides_token(result)
    assert elapsed < deadline_s + TOLERANCE_S
    assert elapsed < 2.0
    assert not thread.is_alive()


def test_header_stall_uses_the_same_deadline():
    port_holder = []

    def stall():
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port_holder.append(server.getsockname()[1])
        server.settimeout(3)
        connection, _ = server.accept()
        data = b""
        connection.settimeout(1)
        while b"\r\n\r\n" not in data:
            piece = connection.recv(1024)
            if not piece:
                break
            data += piece
        time.sleep(2)
        connection.close()
        server.close()

    thread = threading.Thread(target=stall)
    thread.start()
    while not port_holder:
        time.sleep(0.01)
    started = time.monotonic()
    result = fetch_status(
        f"http://127.0.0.1:{port_holder[0]}/v1/jarvis/status",
        TOKEN, authorized_port=port_holder[0], timeout=0.45,
    )
    elapsed = time.monotonic() - started
    thread.join(3)
    assert result["transport"] == "TIMEOUT"
    assert result["retries"] == 0
    _result_hides_token(result)
    assert elapsed < 0.45 + TOLERANCE_S
    assert elapsed < 1.5


def test_server_processing_shares_one_deadline(tmp_path: Path):
    root = tmp_path / "checkout"
    root.mkdir()
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=synthetic@example.invalid", "-c", "user.name=synthetic",
         "commit", "--allow-empty", "-m", "synthetic"],
        cwd=root, check=True, capture_output=True,
    )
    release = threading.Event()
    calls = []

    def probe(_timeout):
        calls.append(1)
        release.wait(2)
        return {"reachable": True, "ollama_reachable": True}

    grant = ReadGrant(
        "status-reader", "status-session", frozenset({"get_nexus_status"}),
        expires_at=NOW + timedelta(hours=1),
    )
    config = ReadonlyStatusConfig(
        root=root, grants={}, health_probe=probe, now=lambda: NOW,
        source_timeout_s=2, overall_timeout_s=5,
    )
    started = time.monotonic()
    receipt = project_status(config, grant, "a" * 32, deadline=started + 0.4)
    elapsed = time.monotonic() - started
    release.set()
    assert receipt["outcome"] == "TIMEOUT"
    assert elapsed < 0.4 + TOLERANCE_S
    assert elapsed < 2.0
    assert len(calls) <= 1
