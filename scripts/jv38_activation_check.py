"""Checks for the authorized 8765 streaming activation. The token is not printed."""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
OUT = ROOT / "NEXUS_JARVIS_WAVE04" / "jv38_activation.json"
LOG = Path(r"C:\Users\User\ClaudeWork\jv23-pytest\jv38_live.log")
ENV_FILE = Path(r"C:\Users\User\ClaudeWork\MAX\LocalBridge\.env")

import sys
sys.path.insert(0, str(SERVER))
from jarvis_v1.local_chat_cli import load_local_gateway_env


def listener(port: int):
    out = subprocess.check_output(["netstat", "-ano"], text=True, errors="replace")
    for line in out.splitlines():
        if f"127.0.0.1:{port}" in line and "LISTENING" in line:
            return int(line.split()[-1])
    return None


def command_line(pid: int) -> str:
    if not pid:
        return ""
    raw = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"],
        text=True, errors="replace")
    return " ".join(raw.split())


def post(body, token, *, auth=True, timeout=100):
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request("http://127.0.0.1:8765/v1/jarvis/chat", data=data, headers=headers)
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


def main():
    load_local_gateway_env(ENV_FILE)
    token = os.environ.get("JARVIS_MINISTRAL_GATEWAY_TOKEN", "")
    if len(token) < 32:
        print(json.dumps({"ok": False, "error": "token_missing"}))
        return 1
    with urllib.request.urlopen("http://127.0.0.1:8765/v1/jarvis/health", timeout=5) as response:
        health_status = response.status
        health = json.loads(response.read().decode("utf-8"))
    unauth = post({"text": "ciao", "stream": False}, token, auth=False, timeout=5)
    desktop = post({
        "text": "Come ti chiami? Rispondi con una sola frase.",
        "stream": True, "channel": "desktop", "deadline_s": 90,
    }, token, timeout=90)
    telegram = post({
        "text": "Come ti chiami? Rispondi con una sola frase.",
        "stream": False, "deadline_s": 90,
    }, token, timeout=90)
    deadline = post({
        "text": "Elenca venti frasi diverse sul bosco, una per riga.",
        "stream": True, "deadline_s": 0.05,
    }, token, timeout=30)
    pid = listener(8765)
    ollama = listener(11434)
    cmd = command_line(pid)
    log = LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""
    desktop_text = desktop.get("text") or ""
    telegram_text = telegram.get("text") or ""
    deadline_body = deadline.get("body") or ""
    report = {
        "health_status": health_status,
        "health": health,
        "unauth_status": unauth.get("status"),
        "desktop_stream": {k: desktop.get(k) for k in ("status", "first_token_ms", "total_ms", "text")},
        "desktop_reply_contains_jarvis": "jarvis" in desktop_text.casefold(),
        "telegram_full": {k: telegram.get(k) for k in ("status", "total_ms", "text")},
        "telegram_channel_field": '"channel": "telegram"' in telegram_text,
        "deadline_status": deadline.get("status"),
        "deadline_cancelled": "CANCELLED" in deadline_body and "drained\": false" in deadline_body.replace(" ", ""),
        "pid_8765": pid,
        "command_is_stream_gateway": "temp_stream_gateway" in cmd and "ollama" not in cmd.casefold(),
        "ollama_pid": ollama,
        "log_token_absent": token not in log and "Authorization" not in log and "Bearer" not in log,
        "log_has_upstream_close": "upstream_close_requested" in log,
    }
    # The deadline body uses "drained": false with a space. Check both forms.
    compact = deadline_body.replace(" ", "")
    report["deadline_cancelled"] = "CANCELLED" in deadline_body and '"drained":false' in compact
    passed = (
        health_status == 200 and health.get("ok") is True and health.get("ollama_reachable") is True
        and health.get("port") == 8765 and unauth.get("status") == 401
        and desktop.get("status") == 200 and report["desktop_reply_contains_jarvis"]
        and '"done": true' in desktop_text and '"state": "COMPLETED"' in desktop_text
        and telegram.get("status") == 200 and report["telegram_channel_field"]
        and report["deadline_cancelled"] and report["command_is_stream_gateway"]
        and report["log_token_absent"] and ollama == 8824
    )
    report["passed"] = passed
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "passed": passed, "pid_8765": pid, "ollama_pid": ollama,
        "unauth": unauth.get("status"), "jarvis": report["desktop_reply_contains_jarvis"],
        "telegram": report["telegram_channel_field"], "cancelled": report["deadline_cancelled"],
        "token_absent": report["log_token_absent"],
    }))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
