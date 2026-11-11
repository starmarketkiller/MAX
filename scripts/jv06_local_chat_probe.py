#!/usr/bin/env python3
"""JV-06 live measurements. Writes timings and status codes only.

Does not print the gateway token, the tunnel hostname, the prompt, or the
model reply. Requires the local gateway and Ollama already running.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from jarvis_v1.local_chat_cli import load_local_gateway_env, run_turn  # noqa: E402

MODEL = "ministral-3:3b"
PROMPT = "Rispondi solo: locale."
OLLAMA = "http://127.0.0.1:11434"
GATEWAY = "http://127.0.0.1:8765"
OUT = ROOT / "NEXUS_JV06_LOCAL_CHAT" / "evidence_metrics.json"
DIAG = ROOT / ".pytest_tmp" / "jv06_diag.jsonl"


def _request(url, method="GET", body=None, headers=None, timeout=10):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:  # noqa: BLE001 - probe records the class, not the payload
        return 0, type(exc).__name__.encode("ascii", "replace")


def ollama_up():
    status, _ = _request(OLLAMA + "/api/version", timeout=3)
    return status == 200


def ollama_version():
    status, raw = _request(OLLAMA + "/api/version", timeout=3)
    if status != 200:
        return None
    try:
        return json.loads(raw).get("version")
    except (TypeError, ValueError):
        return None


def ollama_ps():
    status, raw = _request(OLLAMA + "/api/ps", timeout=5)
    if status != 200:
        return []
    try:
        models = json.loads(raw).get("models") or []
    except (TypeError, ValueError):
        return []
    cleaned = []
    for model in models:
        if not isinstance(model, dict):
            continue
        cleaned.append({
            "name": model.get("name"),
            "size": model.get("size"),
            "size_vram": model.get("size_vram"),
        })
    return cleaned


def unload_model():
    _request(OLLAMA + "/api/generate", "POST",
             {"model": MODEL, "keep_alive": 0, "prompt": ""}, timeout=30)
    deadline = time.time() + 20
    while time.time() < deadline:
        if not any(item.get("name") == MODEL for item in ollama_ps()):
            return True
        time.sleep(1)
    return False


def process_sample():
    script = (
        "Get-Process | Where-Object { $_.ProcessName -match 'ollama|llama' } | "
        "Select-Object ProcessName,Id,WorkingSet64,CPU | ConvertTo-Json -Compress"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    text = (completed.stdout or "").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except ValueError:
        return []
    rows = payload if isinstance(payload, list) else [payload]
    return [{
        "name": row.get("ProcessName"),
        "ws": row.get("WorkingSet64"),
        "cpu": row.get("CPU"),
    } for row in rows if isinstance(row, dict)]


class Sampler:
    def __init__(self):
        self.samples = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            self.samples.append(process_sample())
            self._stop.wait(1)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_args):
        self._stop.set()
        self._thread.join(timeout=5)

    def summary(self):
        flat = [item for sample in self.samples for item in sample]
        ws = [item["ws"] for item in flat if isinstance(item.get("ws"), int)]
        return {
            "samples": len(self.samples),
            "max_working_set_bytes": max(ws) if ws else None,
            "process_names": sorted({item["name"] for item in flat if item.get("name")}),
        }


def chat(timeout, diag):
    started = time.perf_counter()
    result = run_turn(PROMPT, timeout=timeout, diag_path=diag)
    reply = result.get("reply") if isinstance(result.get("reply"), str) else ""
    return {
        "ok": bool(result.get("ok")),
        "latency_ms": result.get("latency_ms"),
        "wall_ms": round((time.perf_counter() - started) * 1000, 2),
        "error": result.get("error"),
        "gateway_error": result.get("gateway_error"),
        "reply_chars": len(reply),
        "mentions_locale": "locale" in reply.lower() or "local" in reply.lower(),
    }


def stream_once(num_ctx, num_predict=8):
    body = json.dumps({
        "model": MODEL,
        "prompt": PROMPT,
        "stream": True,
        "options": {"num_ctx": num_ctx, "num_predict": num_predict},
    }).encode("utf-8")
    req = urllib.request.Request(OLLAMA + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    started = time.perf_counter()
    first = None
    eval_count = None
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            for raw in resp:
                line = raw.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                if first is None and payload.get("response"):
                    first = round((time.perf_counter() - started) * 1000, 2)
                if payload.get("done"):
                    eval_count = payload.get("eval_count")
                    break
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__, "num_ctx": num_ctx}
    return {
        "ok": first is not None,
        "num_ctx": num_ctx,
        "ttft_ms": first,
        "total_ms": round((time.perf_counter() - started) * 1000, 2),
        "eval_count": eval_count,
    }


def gpu_names():
    script = "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]


def _powershell_text(completed):
    raw = completed.stdout or b""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff") or b"\x00" in raw[:80]:
        return raw.decode("utf-16", "replace")
    return raw.decode("utf-8", "replace")


def listener_pids(port):
    script = (
        f"Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty OwningProcess"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    pids = []
    for line in _powershell_text(completed).splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    return pids


def restart_ollama():
    pids = listener_pids(11434)
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       capture_output=True, text=True, timeout=20, check=False)
    deadline = time.time() + 15
    while time.time() < deadline and ollama_up():
        time.sleep(0.5)
    down = not ollama_up()
    exe = Path.home() / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe"
    subprocess.Popen([str(exe), "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 30
    while time.time() < deadline and not ollama_up():
        time.sleep(1)
    return {"stopped": down, "pids_stopped": len(pids), "up_after": ollama_up()}


def status_only(url, method="GET", body=None, token=None, timeout=10):
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    code, _raw = _request(url, method, body, headers, timeout)
    return code


def tunnel_audit():
    url_file = ROOT / "LocalBridge" / "current_gateway_url.txt"
    present = url_file.is_file()
    cloudflared = False
    try:
        listed = subprocess.run(["tasklist", "/FI", "IMAGENAME eq cloudflared.exe", "/NH"],
                                capture_output=True, text=True, timeout=15, check=False)
        cloudflared = "cloudflared.exe" in (listed.stdout or "").lower()
    except (OSError, subprocess.TimeoutExpired):
        cloudflared = False
    result = {"process_present": bool(cloudflared), "url_file_present": present}
    if not present:
        return result
    public = url_file.read_text(encoding="utf-8-sig").strip()
    if not public.startswith("https://"):
        result["url_usable"] = False
        return result
    result["url_usable"] = True
    result["health"] = status_only(public + "/v1/jarvis/health")
    result["chat_no_token"] = status_only(public + "/v1/jarvis/chat", "POST", {"text": "x", "history": []})
    result["interpret_no_token"] = status_only(
        public + "/v1/jarvis/interpret", "POST", {"text": "x", "context_packet": {}})
    result["wrong_token"] = status_only(
        public + "/v1/jarvis/chat", "POST", {"text": "x", "history": []}, token="not-the-gateway-token")
    result["ollama_tags"] = status_only(public + "/api/tags")
    result["admin"] = status_only(public + "/admin")
    return result


def rate_limit():
    codes = []
    for _ in range(40):
        code = status_only(GATEWAY + "/v1/jarvis/chat", "POST", {"text": " ", "history": []},
                           token=_token(), timeout=10)
        codes.append(code)
        if code == 429:
            break
    time.sleep(65)
    recovered = status_only(GATEWAY + "/v1/jarvis/chat", "POST", {"text": " ", "history": []},
                            token=_token(), timeout=10)
    return {"requests_until_429": len(codes), "saw_429": 429 in codes, "recovered_status": recovered}


def _token():
    import os
    return os.environ.get("JARVIS_MINISTRAL_GATEWAY_TOKEN", "")


def local_auth():
    return {
        "health": status_only(GATEWAY + "/v1/jarvis/health"),
        "chat_no_token": status_only(GATEWAY + "/v1/jarvis/chat", "POST", {"text": "x", "history": []}),
        "interpret_no_token": status_only(
            GATEWAY + "/v1/jarvis/interpret", "POST", {"text": "x", "context_packet": {}}),
        "wrong_token": status_only(
            GATEWAY + "/v1/jarvis/chat", "POST", {"text": "x", "history": []}, token="not-the-gateway-token"),
        "unknown_post": status_only(GATEWAY + "/admin", "POST", {"text": "x"}),
        "ollama_version_direct": status_only(OLLAMA + "/api/version"),
    }


def main():
    DIAG.parent.mkdir(parents=True, exist_ok=True)
    if DIAG.exists():
        DIAG.unlink()
    load_local_gateway_env()
    evidence = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ollama_version": ollama_version(),
        "gpu": gpu_names(),
        "gateway_health_before": status_only(GATEWAY + "/v1/jarvis/health"),
        "resident_before": ollama_ps(),
    }
    evidence["unloaded"] = unload_model()
    evidence["resident_after_unload"] = ollama_ps()
    evidence["cold"] = chat(90, DIAG)
    evidence["resident_after_cold"] = ollama_ps()
    warm = []
    memory = None
    for index in range(3):
        if index == 1:
            with Sampler() as sampler:
                warm.append(chat(90, DIAG))
            memory = sampler.summary()
        else:
            warm.append(chat(90, DIAG))
    evidence["warm"] = warm
    evidence["memory_during_warm"] = memory
    evidence["ttft_ctx_8192"] = stream_once(8192)
    evidence["ttft_ctx_2048"] = stream_once(2048)
    evidence["client_timeout"] = chat(1, DIAG)
    evidence["auth_local"] = local_auth()
    evidence["tunnel"] = tunnel_audit()
    evidence["restart"] = restart_ollama()
    evidence["health_after_restart"] = status_only(GATEWAY + "/v1/jarvis/health")
    evidence["chat_after_restart"] = chat(90, DIAG)
    evidence["rate_limit"] = rate_limit()
    diag_text = DIAG.read_text(encoding="utf-8") if DIAG.exists() else ""
    evidence["diag_lines"] = len(diag_text.splitlines()) if diag_text else 0
    evidence["diag_contains_prompt"] = PROMPT in diag_text
    evidence["diag_contains_token_env_name"] = "NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN" in diag_text
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps({
        "wrote": str(OUT),
        "cold_ok": evidence["cold"]["ok"],
        "warm_ok": [item["ok"] for item in warm],
        "restart_up": evidence["restart"]["up_after"],
        "diag_contains_prompt": evidence["diag_contains_prompt"],
    }))


if __name__ == "__main__":
    try:
        main()
    finally:
        if not ollama_up():
            exe = Path.home() / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe"
            subprocess.Popen([str(exe), "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
