"""Re-check streaming on 127.0.0.1:8766. Port 8765 is only observed."""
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
LOG = Path(r"C:\Users\User\ClaudeWork\jv23-pytest\jv38.log")
OUT = ROOT / "NEXUS_JARVIS_WAVE04" / "jv38_recheck.json"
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
        return {"status": exc.code, "body": exc.read().decode("utf-8", "replace")[:400],
                "total_ms": round((time.perf_counter() - started) * 1000, 1), "first_token_ms": None}
    text = b"".join(raw).decode("utf-8", "replace")
    return {"status": status, "text": text[:900],
            "first_token_ms": None if first is None else round((first - started) * 1000, 1),
            "total_ms": round((time.perf_counter() - started) * 1000, 1)}


def abort_after_first_token():
    payload = json.dumps({
        "text": "Elenca venti frasi diverse sul mare, una per riga.",
        "stream": True, "channel": "desktop", "deadline_s": 90,
    }).encode("utf-8")
    header = (
        "POST /v1/jarvis/chat HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\nAuthorization: Bearer " + TOKEN + "\r\nConnection: close\r\n\r\n"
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
    return {
        "first_token_ms": None if first is None else round((first - started) * 1000, 1),
        "client_close_ms": round((time.perf_counter() - started) * 1000, 1),
        "saw_done": b'"done": true' in buffer or b'"done":true' in buffer,
    }


def main():
    before = listener(8765)
    before_cmd = command_line(before) if before else ""
    live_health = health(8765)
    if listener(8766) is not None:
        print(json.dumps({"blocked": "8766_in_use", "pid_8765": before}))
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
    error = None
    unauth = desktop = telegram = follow = deadline = {}
    aborted = {}
    try:
        ready = False
        for _ in range(50):
            time.sleep(0.1)
            if listener(8766) == proc.pid:
                ready = True
                break
        if not ready:
            print(json.dumps({"blocked": "8766_did_not_listen"}))
            return 2
        unauth = post({"text": "ciao", "stream": False}, auth=False, timeout=5)
        desktop = post({
            "text": "Come ti chiami? Rispondi con una sola frase.",
            "stream": True, "channel": "desktop", "deadline_s": 90,
        }, timeout=90)
        telegram = post({
            "text": "Come ti chiami? Rispondi con una sola frase.",
            "stream": False, "deadline_s": 90,
        }, timeout=90)
        aborted = abort_after_first_token()
        follow = post({"text": "Di' solo: ok", "stream": False, "deadline_s": 25}, timeout=30)
        deadline = post({
            "text": "Elenca venti frasi diverse sul bosco, una per riga.",
            "stream": True, "deadline_s": 0.05,
        }, timeout=30)
    except Exception as exc:  # noqa: BLE001
        error = type(exc).__name__
    finally:
        cmd = ""
        if proc.poll() is None:
            cmd = command_line(proc.pid)
            if "temp_stream_gateway" in cmd and proc.pid != before:
                proc.kill()
            proc.wait(timeout=10)
    log = LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""
    after = listener(8765)
    after_cmd = command_line(after) if after else ""
    follow_ms = follow.get("total_ms")
    if follow_ms is not None and follow_ms < 5000 and follow.get("status") == 200:
        observation = "follow_up_accepted_promptly"
    elif follow_ms is None:
        observation = "follow_up_missing"
    else:
        observation = "follow_up_waited"
    desktop_text = desktop.get("text") or ""
    telegram_text = telegram.get("text") or ""
    report = {
        "pid_8765_before": before,
        "pid_8765_after": after,
        "command_8765_unchanged": before == after and before_cmd == after_cmd,
        "health_8765": live_health[0],
        "temporary_pid": proc.pid,
        "temporary_exit": proc.returncode,
        "unauth_status": unauth.get("status"),
        "desktop_stream": {k: desktop.get(k) for k in ("status", "first_token_ms", "total_ms", "text")},
        "desktop_reply_contains_jarvis": "jarvis" in desktop_text.casefold(),
        "telegram_full": {k: telegram.get(k) for k in ("status", "total_ms", "text")},
        "telegram_channel_field": "telegram" in telegram_text,
        "abort": aborted,
        "follow_up_ms": follow_ms,
        "short_deadline": deadline.get("body") or deadline.get("text"),
        "log_has_upstream_close": "upstream_close_requested" in log,
        "log_token_absent": TOKEN not in log and "Authorization" not in log and "Bearer" not in log,
        "ollama_observation": observation,
        "activated_8765": False,
        "error": error,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "pid_8765": after, "unchanged": report["command_8765_unchanged"],
        "unauth": report["unauth_status"], "jarvis": report["desktop_reply_contains_jarvis"],
        "telegram_field": report["telegram_channel_field"], "observation": observation,
        "token_absent": report["log_token_absent"], "activated": False,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
