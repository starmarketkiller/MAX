"""F02: header bytes must not renew the five-second deadline.

Platform tolerance on this Windows host: 0.75 seconds. Measurements are
taken with time.monotonic() around the caller of fetch_status.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path

from jarvis_v1.performance.readonly_status_loopback import FIX_VERSION, fetch_status

TOKEN = "synthetic-fix-token"
TOLERANCE_S = 0.75
PORT = 23456
DURATIONS = Path(r"C:\Users\User\ClaudeWork\NEXUS_VEGETA_JARVIS_RO_01\runtime\f02_durations.json")
_MEASURED: dict = {}


def _save(name: str, elapsed: float, **extra) -> None:
    _MEASURED[name] = {"elapsed_s": round(elapsed, 4), "tolerance_s": TOLERANCE_S, **extra}
    DURATIONS.parent.mkdir(parents=True, exist_ok=True)
    DURATIONS.write_text(json.dumps(_MEASURED, indent=2), encoding="utf-8")


def _read_request(connection: socket.socket) -> None:
    connection.settimeout(2)
    data = b""
    while b"\r\n\r\n" not in data:
        piece = connection.recv(1024)
        if not piece:
            break
        data += piece


def _serve(script):
    accepted = []
    port_holder = []
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def run():
        port_holder.append(server.getsockname()[1])
        server.settimeout(8)
        try:
            connection, _ = server.accept()
        except socket.timeout:
            server.close()
            return
        accepted.append(1)
        try:
            script(connection)
        finally:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
            server.settimeout(0.25)
            try:
                extra, _ = server.accept()
                accepted.append(1)
                extra.close()
            except socket.timeout:
                pass
            server.close()

    thread = threading.Thread(target=run)
    thread.start()
    while not port_holder:
        time.sleep(0.01)
    return port_holder[0], thread, accepted


def _call(port: int, timeout: float):
    before = threading.active_count()
    started = time.monotonic()
    result = fetch_status(
        f"http://127.0.0.1:{port}/v1/jarvis/status",
        TOKEN, authorized_port=port, timeout=timeout,
    )
    elapsed = time.monotonic() - started
    return result, elapsed, before


def test_normal_response_finishes_inside_the_deadline():
    body = b'{"ok":true}'
    raw = (
        b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode("ascii")
        + b"\r\nConnection: close\r\n\r\n" + body
    )

    def script(connection):
        _read_request(connection)
        connection.sendall(raw)

    port, thread, accepted = _serve(script)
    result, elapsed, before = _call(port, 5)
    thread.join(2)
    _save("normal", elapsed, transport=result["transport"])
    assert result["transport"] == "OK"
    assert result["http_status"] == 200
    assert result["receipt"] == {"ok": True}
    assert result["retries"] == 0
    assert elapsed < 1.0
    assert accepted == [1]
    assert not thread.is_alive()
    assert threading.active_count() < before


def test_no_headers_stop_at_the_deadline():
    def script(connection):
        _read_request(connection)
        time.sleep(3)

    port, thread, accepted = _serve(script)
    result, elapsed, before = _call(port, 0.4)
    thread.join(4)
    _save("no_headers", elapsed, transport=result["transport"])
    assert result["transport"] == "TIMEOUT"
    assert result["retries"] == 0
    assert result["token_transmitted"] is True
    assert elapsed < 0.4 + TOLERANCE_S
    assert elapsed < 1.5
    assert accepted == [1]
    assert not thread.is_alive()
    assert threading.active_count() < before


def test_progressive_headers_cannot_pass_five_seconds():
    payload = b"HTTP/1.1 200 OK\r\nX-Drip: " + (b"a" * 30) + b"\r\n\r\n"

    def script(connection):
        _read_request(connection)
        try:
            for byte in payload:
                time.sleep(0.25)
                connection.sendall(bytes([byte]))
        except OSError:
            return

    port, thread, accepted = _serve(script)
    result, elapsed, before = _call(port, 5)
    thread.join(2)
    _save("progressive_headers", elapsed, transport=result["transport"], intended_s=round(len(payload) * 0.25, 3))
    assert result["transport"] == "TIMEOUT"
    assert result["retries"] == 0
    assert result["fix_version"] == FIX_VERSION
    assert elapsed >= 4.5
    assert elapsed < 5 + TOLERANCE_S
    assert elapsed < len(payload) * 0.25
    assert accepted == [1]
    assert not thread.is_alive()
    assert threading.active_count() < before


def test_partial_headers_then_silence_do_not_renew_the_budget():
    def script(connection):
        _read_request(connection)
        connection.sendall(b"HTTP/1.1 200")
        time.sleep(3)

    port, thread, accepted = _serve(script)
    result, elapsed, before = _call(port, 0.45)
    thread.join(4)
    _save("partial_headers_then_block", elapsed, transport=result["transport"])
    assert result["transport"] == "TIMEOUT"
    assert result["retries"] == 0
    assert elapsed < 0.45 + TOLERANCE_S
    assert elapsed < 1.5
    assert accepted == [1]
    assert not thread.is_alive()
    assert threading.active_count() < before


def test_slow_headers_plus_slow_body_share_one_budget():
    header = b"HTTP/1.1 200 OK\r\nContent-Length: 20\r\n\r\n"
    body_started = threading.Event()

    def script(connection):
        _read_request(connection)
        try:
            for byte in header:
                time.sleep(0.02)
                connection.sendall(bytes([byte]))
            body_started.set()
            for _ in range(20):
                time.sleep(0.15)
                connection.sendall(b"x")
        except OSError:
            return

    port, thread, accepted = _serve(script)
    result, elapsed, before = _call(port, 1.2)
    thread.join(2)
    _save("headers_then_body", elapsed, transport=result["transport"], body_started=body_started.is_set())
    assert body_started.is_set()
    assert result["transport"] == "TIMEOUT"
    assert result["retries"] == 0
    assert elapsed < 1.2 + TOLERANCE_S
    assert elapsed < 2.5
    assert accepted == [1]
    assert not thread.is_alive()
    assert threading.active_count() < before


def test_progressive_body_closes_at_the_deadline_without_retry():
    def script(connection):
        _read_request(connection)
        connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 40\r\nConnection: close\r\n\r\n")
        try:
            for _ in range(40):
                time.sleep(0.2)
                connection.sendall(b"x")
        except OSError:
            return

    port, thread, accepted = _serve(script)
    result, elapsed, before = _call(port, 0.5)
    thread.join(2)
    _save("progressive_body", elapsed, transport=result["transport"])
    assert result["transport"] == "TIMEOUT"
    assert result["retries"] == 0
    assert elapsed < 0.5 + TOLERANCE_S
    assert elapsed < 2.0
    assert accepted == [1]
    assert not thread.is_alive()
    assert threading.active_count() < before


def test_authorized_destination_is_unchanged():
    result = fetch_status(
        "http://example.invalid/v1/jarvis/status", TOKEN,
        authorized_port=PORT, timeout=5,
    )
    assert result["transport"] == "DESTINATION_REJECTED"
    assert result["token_transmitted"] is False
    assert result["retries"] == 0
    assert TOKEN not in json.dumps(result)
