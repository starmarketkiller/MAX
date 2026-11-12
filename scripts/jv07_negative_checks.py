#!/usr/bin/env python3
"""JV-07 negative checks. Records codes and timings only."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from jarvis_v1.local_chat_cli import load_local_gateway_env, run_turn  # noqa: E402

DIAG = ROOT / ".pytest_tmp" / "jv07_neg_diag.jsonl"
PROMPT = "Rispondi solo: locale."
OUT = ROOT / "NEXUS_JV07_LOCAL_CHAT" / "evidence_negative.json"


def listener(port: int) -> list[int]:
    script = (
        f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty OwningProcess"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, timeout=20, check=False)
    raw = completed.stdout or b""
    if raw.startswith(b"\xff\xfe") or b"\x00" in raw[:8]:
        text = raw.decode("utf-16", "replace")
    else:
        text = raw.decode("utf-8", "replace")
    return [int(line) for line in text.split() if line.strip().isdigit()]


def kill(pids: list[int]) -> None:
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=20, check=False)


def health_body():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8765/v1/jarvis/health", timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": type(exc).__name__}


def chat(timeout: float) -> dict:
    started = time.perf_counter()
    result = run_turn(PROMPT, timeout=timeout, diag_path=DIAG)
    reply = result.get("reply") if isinstance(result.get("reply"), str) else ""
    return {
        "ok": bool(result.get("ok")),
        "latency_ms": result.get("latency_ms"),
        "wall_ms": round((time.perf_counter() - started) * 1000, 2),
        "error": result.get("error"),
        "gateway_error": result.get("gateway_error"),
        "reply_chars": len(reply),
    }


def status(path: str, method: str = "GET", body=None, token=None) -> int:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request("http://127.0.0.1:8765" + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:  # noqa: BLE001
        return 0


def start_ollama_30m() -> None:
    script = (
        "$exe = Join-Path $env:LOCALAPPDATA 'Programs\\Ollama\\ollama.exe'; "
        "$psi = New-Object System.Diagnostics.ProcessStartInfo; "
        "$psi.FileName = $exe; $psi.Arguments = 'serve'; "
        "$psi.UseShellExecute = $false; $psi.CreateNoWindow = $true; "
        "$psi.EnvironmentVariables['OLLAMA_KEEP_ALIVE'] = '30m'; "
        "[void][Diagnostics.Process]::Start($psi)"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], timeout=20, check=False)
    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=2).read()
            return
        except Exception:  # noqa: BLE001
            time.sleep(1)


def start_gateway() -> bool:
    script = (
        "Start-Process powershell -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','LocalBridge\\start_gateway.ps1') "
        "-WindowStyle Hidden -RedirectStandardOutput 'LocalBridge\\gateway.log' "
        "-RedirectStandardError 'LocalBridge\\gateway.log.err'"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], timeout=20, check=False)
    deadline = time.time() + 30
    while time.time() < deadline:
        code, _body = health_body()
        if code == 200:
            return True
        time.sleep(1)
    return False


def main() -> None:
    load_local_gateway_env()
    DIAG.parent.mkdir(parents=True, exist_ok=True)
    out = {}
    out["auth_no_token"] = status("/v1/jarvis/chat", "POST", {"text": "x", "history": []})
    out["auth_wrong_token"] = status(
        "/v1/jarvis/chat", "POST", {"text": "x", "history": []}, token="not-the-gateway-token")
    kill(listener(11434))
    subprocess.run(["taskkill", "/IM", "llama-server.exe", "/F"], capture_output=True, timeout=20, check=False)
    time.sleep(1)
    code, body = health_body()
    out["health_while_ollama_down"] = {"http": code, "ollama_reachable": body.get("ollama_reachable"), "ok": body.get("ok")}
    out["chat_while_ollama_down"] = chat(20)
    start_ollama_30m()
    out["chat_after_ollama_restart"] = chat(110)
    try:
        ps = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5))
        out["expires_after_restart"] = [item.get("expires_at") for item in ps.get("models") or []]
    except Exception as exc:  # noqa: BLE001
        out["expires_after_restart"] = [type(exc).__name__]
    kill(listener(8765))
    time.sleep(1)
    out["chat_while_gateway_down"] = chat(15)
    out["gateway_restored"] = start_gateway()
    codes = []
    token = os.environ.get("JARVIS_MINISTRAL_GATEWAY_TOKEN", "")
    for _ in range(40):
        current = status("/v1/jarvis/chat", "POST", {"text": " ", "history": []}, token=token)
        codes.append(current)
        if current == 429:
            break
    out["rate_until_429"] = len(codes)
    out["rate_saw_429"] = 429 in codes
    time.sleep(65)
    out["rate_recovered"] = status("/v1/jarvis/chat", "POST", {"text": " ", "history": []}, token=token)
    diag = DIAG.read_text(encoding="utf-8") if DIAG.exists() else ""
    out["diag_contains_prompt"] = PROMPT in diag
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    printable = dict(out)
    print(json.dumps(printable))


if __name__ == "__main__":
    main()
