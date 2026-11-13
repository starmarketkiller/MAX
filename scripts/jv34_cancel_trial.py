"""Isolated JV-34 trial on 127.0.0.1:8766. Port 8765 is only observed."""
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
LOG = Path(r"C:\Users\User\ClaudeWork\jv23-pytest\jv34.log")
OUT = ROOT / "NEXUS_JARVIS_WAVE03" / "jv34_trial.json"
PY = sys.executable


def listener(port: int):
    out = subprocess.check_output(["netstat", "-ano"], text=True, errors="replace")
    for line in out.splitlines():
        if f"127.0.0.1:{port}" in line and "LISTENING" in line:
            return int(line.split()[-1])
    return None


def command_line(pid: int) -> str:
    raw = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"],
        text=True, errors="replace")
    return " ".join(raw.split())


def health(port: int):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/jarvis/health", timeout=5) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def post(body, *, auth=True, timeout=100):
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Bearer " + TOKEN
    request = urllib.request.Request("http://127.0.0.1:8766/v1/jarvis/chat", data=data, headers=headers)
    started = time.perf_counter()
    first = None
    raw = []
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            while True:
                piece = response.read(1)
                if not piece:
                    break
                if first is None:
                    first = time.perf_counter()
                raw.append(piece)
            status = response.status
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "body": exc.read().decode("utf-8", "replace")[:500],
                "total_ms": round((time.perf_counter() - started) * 1000, 1), "first_token_ms": None}
    text = b"".join(raw).decode("utf-8", "replace")
    return {"status": status, "text": text[:800],
            "first_token_ms": None if first is None else round((first - started) * 1000, 1),
            "total_ms": round((time.perf_counter() - started) * 1000, 1)}


def abort_after_first_token():
    payload = json.dumps({
        "text": "Elenca venti frasi diverse sul mare, una per riga.",
        "stream": True, "channel": "desktop", "deadline_s": 90,
    }).encode("utf-8")
    header = (
        "POST /v1/jarvis/chat HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        "Authorization: Bearer " + TOKEN + "\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")
    started = time.perf_counter()
    sock = socket.create_connection(("127.0.0.1", 8766), timeout=90)
    sock.sendall(header + payload)
    sock.settimeout(90)
    buffer = b""
    first = None
    while True:
        piece = sock.recv(1)
        if not piece:
            break
        buffer += piece
        if b"\r\n\r\n" not in buffer:
            continue
        body = buffer.split(b"\r\n\r\n", 1)[1]
        if body and first is None:
            first = time.perf_counter()
        if b"\n" in body or len(buffer) > 20000:
            break
    sock.close()
    closed = time.perf_counter()
    return {
        "first_token_ms": None if first is None else round((first - started) * 1000, 1),
        "client_close_ms": round((closed - started) * 1000, 1),
        "saw_done": b'"done": true' in buffer or b'"done":true' in buffer,
        "bytes": len(buffer),
    }


def main():
    before_pid = listener(8765)
    before_cmd = command_line(before_pid) if before_pid else ""
    ollama = listener(11434)
    if listener(8766) is not None:
        print(json.dumps({"blocked": "8766_in_use", "pid_8765": before_pid}))
        return 2
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if LOG.exists():
        LOG.unlink()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SERVER)
    env["NEXUS_TEMP_STREAM_PORT"] = "8766"
    env["JV25S_SYNTHETIC_TOKEN"] = TOKEN
    env["JV25S_LOG"] = str(LOG)
    proc = subprocess.Popen(
        [PY, "-m", "jarvis_v1.performance.temp_stream_gateway"],
        cwd=str(SERVER), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ready = False
        for _ in range(50):
            time.sleep(0.1)
            if listener(8766) == proc.pid:
                ready = True
                break
        if not ready:
            print(json.dumps({"blocked": "8766_did_not_listen", "pid": proc.pid}))
            return 2
        error = None
        unauth = plain = stream = plain_desktop = aborted = follow = short_deadline = {}
        try:
            unauth = post({"text": "ciao", "stream": False}, auth=False, timeout=5)
            plain = post({"text": "Di' solo: ok", "stream": False, "deadline_s": 90}, timeout=90)
            stream = post({"text": "Di' solo: pronto", "stream": True, "channel": "desktop", "deadline_s": 90}, timeout=90)
            plain_desktop = post({"text": "Di' solo: pronto", "stream": False, "channel": "desktop", "deadline_s": 90}, timeout=90)
            aborted = abort_after_first_token()
            follow = post({"text": "Di' solo: ok", "stream": False, "deadline_s": 25}, timeout=30)
            short_deadline = post({
                "text": "Elenca venti frasi diverse sul bosco, una per riga.",
                "stream": True, "deadline_s": 0.05,
            }, timeout=30)
        except Exception as exc:  # noqa: BLE001
            error = type(exc).__name__
    finally:
        cmd = ""
        if proc.poll() is None:
            cmd = command_line(proc.pid)
            if "temp_stream_gateway" in cmd and proc.pid != before_pid:
                proc.kill()
            proc.wait(timeout=10)
    log = LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""
    token_absent = TOKEN not in log and "Authorization" not in log and "Bearer" not in log
    after_pid = listener(8765)
    after_cmd = command_line(after_pid) if after_pid else ""
    follow_ms = follow.get("total_ms")
    if follow_ms is not None and follow_ms < 5000 and follow.get("status") == 200:
        ollama_observation = "follow_up_accepted_promptly"
    elif follow_ms is None:
        ollama_observation = "follow_up_missing"
    else:
        ollama_observation = "follow_up_waited"
    report = {
        "pid_8765_before": before_pid,
        "pid_8765_after": after_pid,
        "command_8765_unchanged": before_cmd == after_cmd and before_pid == after_pid,
        "ollama_listener_pid": ollama,
        "temporary_pid": proc.pid,
        "temporary_command_checked": "temp_stream_gateway" in cmd,
        "temporary_exit": proc.returncode,
        "unauth_status": unauth.get("status"),
        "non_stream": {k: plain.get(k) for k in ("status", "first_token_ms", "total_ms", "text")},
        "stream_desktop": {k: stream.get(k) for k in ("status", "first_token_ms", "total_ms", "text")},
        "non_stream_desktop": {k: plain_desktop.get(k) for k in ("status", "first_token_ms", "total_ms", "text")},
        "abort": aborted,
        "follow_up": {k: follow.get(k) for k in ("status", "total_ms", "text")},
        "short_deadline": {k: short_deadline.get(k) for k in ("status", "total_ms", "body", "text")},
        "log_has_upstream_close": "upstream_close_requested" in log,
        "log_token_absent": token_absent,
        "ollama_observation": ollama_observation,
        "activated_8765": False,
        "error": error,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in (
        "pid_8765_before", "pid_8765_after", "command_8765_unchanged", "temporary_pid",
        "unauth_status", "ollama_observation", "log_has_upstream_close", "log_token_absent",
        "activated_8765")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
