"""Measure the desktop chat path without sending a generation to port 8765."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
OUT = ROOT / "NEXUS_JARVIS_WAVE01" / "jv25_benchmark.json"
import sys
sys.path.insert(0, str(SERVER))

from jarvis_v1.performance.stream_candidate import consume_stream, wait_text


def load_gateway():
    spec = importlib.util.spec_from_file_location(
        "jv25_gateway", ROOT / "LocalBridge" / "nexus_local_inference_gateway.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def timed(func):
    start = time.perf_counter()
    value = func()
    return value, round((time.perf_counter() - start) * 1000, 3)


def read_only_json(url):
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            body = json.loads(response.read().decode("utf-8"))
            status = response.status
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__,
                "latency_ms": round((time.perf_counter() - started) * 1000, 3)}
    return {"ok": True, "status": status, "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "body": body if url.endswith("/health") else {"models": [
                item.get("name") for item in (body.get("models") or []) if isinstance(item, dict)]}}


def process_sample():
    script = (
        "Get-Process python,ollama -ErrorAction SilentlyContinue | "
        "Select-Object Id,ProcessName,@{n='wsMB';e={[math]::Round($_.WorkingSet64/1MB,1)}},"
        "@{n='cpu_s';e={[math]::Round($_.CPU,1)}} | ConvertTo-Json -Compress"
    )
    completed = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                               capture_output=True, text=True, timeout=20, check=False)
    if completed.returncode != 0 or not completed.stdout.strip():
        return []
    parsed = json.loads(completed.stdout)
    return parsed if isinstance(parsed, list) else [parsed]


def main():
    gateway = load_gateway()
    history = [{"role": "user" if index % 2 == 0 else "assistant", "text": "turno " + ("x" * 40)}
               for index in range(12)]
    empty_prompt, empty_ms = timed(lambda: gateway.build_chat_prompt("Come ti chiami?", [], "desktop"))
    full_prompt, full_ms = timed(lambda: gateway.build_chat_prompt("Come ti chiami?", history, "desktop"))
    request_bytes = json.dumps({"text": "Come ti chiami?", "history": [], "channel": "desktop"}).encode()
    _request, request_ms = timed(lambda: urllib.request.Request(
        "http://127.0.0.1:8765/v1/jarvis/chat", data=request_bytes,
        headers={"Content-Type": "application/json"}, method="POST"))
    clock = iter([0.01, 0.02])
    streamed = consume_stream(iter(["Sono ", "Jarvis."]), authorized=True,
                              clock=lambda: next(clock), on_token=lambda _chunk: None)
    report = {
        "sent_generation_to_8765": False,
        "http_request_build_ms": request_ms,
        "prompt_empty_history_ms": empty_ms,
        "prompt_empty_history_chars": len(empty_prompt),
        "prompt_twelve_turns_ms": full_ms,
        "prompt_twelve_turns_chars": len(full_prompt),
        "history_overhead_chars": len(full_prompt) - len(empty_prompt),
        "wait_text": wait_text(3),
        "synthetic_first_token_s": streamed["first_token_s"],
        "health": read_only_json("http://127.0.0.1:8765/v1/jarvis/health"),
        "ollama_ps": read_only_json("http://127.0.0.1:11434/api/ps"),
        "processes": process_sample(),
        "prior_live_observations": {
            "source": "JV-24T on port 8765, model already resident",
            "telegram_reply_ms": 9032,
            "desktop_reply_ms": 17625,
            "warmup_s": 3.79,
            "older_cold_pong_ms": 56359,
            "first_token_available_on_live_route": False,
        },
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WROTE", OUT.name)


if __name__ == "__main__":
    main()
