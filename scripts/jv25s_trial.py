"""Run the temporary streaming gateway on 127.0.0.1:8766 and stop only that process."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
TOKEN = os.environ.get("JV25S_SYNTHETIC_TOKEN", "jv25s-synthetic-token-not-real-0001")
LOG = Path(os.environ.get("JV25S_LOG", r"C:\Users\User\ClaudeWork\jv23-pytest\jv25s.log"))
OUT = ROOT / "NEXUS_JARVIS_WAVE02" / "streaming_trial.json"
PY = sys.executable


def health(port):
    started = time.perf_counter()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/jarvis/health", timeout=5) as response:
        body = json.loads(response.read().decode("utf-8"))
        return response.status, body, round((time.perf_counter() - started) * 1000, 1)


def post(body, *, auth=True, timeout=100):
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Bearer " + TOKEN
    request = urllib.request.Request("http://127.0.0.1:8766/v1/jarvis/chat", data=data, headers=headers)
    started = time.perf_counter()
    first = None
    chunks = []
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            while True:
                piece = response.read(1)
                if not piece:
                    break
                if first is None:
                    first = time.perf_counter()
                chunks.append(piece)
            status = response.status
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "body": exc.read().decode("utf-8", "replace"),
                "total_ms": round((time.perf_counter() - started) * 1000, 1), "first_token_ms": None}
    total = time.perf_counter()
    return {"status": status, "text": b"".join(chunks).decode("utf-8", "replace"),
            "first_token_ms": None if first is None else round((first - started) * 1000, 1),
            "total_ms": round((total - started) * 1000, 1)}


def abort_after_first_byte():
    payload = json.dumps({"text": "Conta da uno a venti, una cifra per riga.", "stream": True, "deadline_s": 90}).encode()
    header = (
        "POST /v1/jarvis/chat HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        "Authorization: Bearer " + TOKEN + "\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")
    sock = socket.create_connection(("127.0.0.1", 8766), timeout=30)
    sock.sendall(header + payload)
    sock.settimeout(30)
    buffer = b""
    while b"\r\n\r\n" not in buffer:
        buffer += sock.recv(1)
    sock.recv(1)
    sock.close()
    return True


def main():
    before = health(8765)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SERVER)
    env["NEXUS_TEMP_STREAM_PORT"] = "8766"
    env["JV25S_SYNTHETIC_TOKEN"] = TOKEN
    env["JV25S_LOG"] = str(LOG)
    proc = subprocess.Popen([PY, "-m", "jarvis_v1.performance.temp_stream_gateway"], cwd=str(SERVER), env=env)
    try:
        ready = False
        for _ in range(30):
            if proc.poll() is not None:
                break
            try:
                status, _body, _ms = health(8766)
                if status == 200:
                    ready = True
                    break
            except Exception:
                time.sleep(0.2)
        if not ready:
            raise RuntimeError("temporary gateway did not become ready")
        unauth = post({"text": "ping", "stream": True}, auth=False, timeout=10)
        streamed = post({"text": "Rispondi con una sola parola: pronto", "stream": True, "deadline_s": 90})
        plain = post({"text": "Rispondi con una sola parola: pronto", "stream": False, "deadline_s": 90})
        warm_stream = post({"text": "Rispondi con una sola parola: pronto", "stream": True, "deadline_s": 90})
        full = os.environ.get("JV25S_FULL", "1") != "0"
        if full:
            timed = post({"text": "Rispondi con una sola parola: pronto", "stream": True, "deadline_s": 0.05}, timeout=90)
            abort_after_first_byte()
            drained = False
            for _ in range(80):
                if LOG.exists() and "client_closed_generation_drained" in LOG.read_text(encoding="utf-8"):
                    drained = True
                    break
                time.sleep(0.25)
        else:
            timed = {"status": None, "body": None}
            drained = None
        log_text = LOG.read_text(encoding="utf-8") if LOG.exists() else ""
        report = {
            "temporary_pid": proc.pid,
            "ready": ready,
            "unauth_status": unauth["status"],
            "stream_status": streamed["status"],
            "stream_first_token_ms": streamed["first_token_ms"],
            "stream_total_ms": streamed["total_ms"],
            "stream_chars": len(streamed.get("text") or ""),
            "plain_status": plain["status"],
            "plain_first_byte_ms": plain["first_token_ms"],
            "plain_total_ms": plain["total_ms"],
            "plain_chars": len(plain.get("text") or ""),
            "warm_stream_status": warm_stream["status"],
            "warm_stream_first_token_ms": warm_stream["first_token_ms"],
            "warm_stream_total_ms": warm_stream["total_ms"],
            "warm_stream_chars": len(warm_stream.get("text") or ""),
            "timeout_status": timed["status"],
            "timeout_body": timed.get("body"),
            "client_abort_drained": drained,
            "token_present_in_log": TOKEN in log_text,
            "authorization_header_in_log": "Authorization" in log_text or "Bearer" in log_text,
            "health_8765_before": before[0],
        }
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    after = health(8765)
    report["health_8765_after"] = after[0]
    report["temporary_exit"] = proc.poll()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WROTE", OUT.name)


if __name__ == "__main__":
    main()
