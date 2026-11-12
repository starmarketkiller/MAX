#!/usr/bin/env python3
"""JV-07 timings. Stores codes, durations and resource counters, never text."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from jarvis_v1.local_chat_cli import load_local_gateway_env, run_turn  # noqa: E402

PROMPT = "Rispondi solo: locale."
MODEL = "ministral-3:3b"
DIAG = ROOT / ".pytest_tmp" / "jv07_diag.jsonl"


def _json(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def residency():
    try:
        payload = _json("http://127.0.0.1:11434/api/ps")
    except Exception as exc:  # noqa: BLE001
        return {"reachable": False, "error": type(exc).__name__, "models": []}
    models = []
    for item in payload.get("models") or []:
        if not isinstance(item, dict):
            continue
        models.append({
            "name": item.get("name"),
            "size": item.get("size"),
            "size_vram": item.get("size_vram"),
            "expires_at": item.get("expires_at"),
        })
    return {"reachable": True, "models": models}


def memory():
    script = (
        "$os = Get-CimInstance Win32_OperatingSystem; "
        "$p = Get-Process ollama,llama-server -ErrorAction SilentlyContinue | "
        "Select-Object ProcessName,WorkingSet64; "
        "[pscustomobject]@{free_kb=$os.FreePhysicalMemory; total_kb=$os.TotalVisibleMemorySize; "
        "procs=$p} | ConvertTo-Json -Compress -Depth 3"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, timeout=20, check=False)
    raw = completed.stdout or b""
    text = raw.decode("utf-16", "replace") if b"\x00" in raw[:40] else raw.decode("utf-8", "replace")
    try:
        payload = json.loads(text)
    except ValueError:
        return {"free_gb": None, "total_gb": None, "processes": []}
    procs = payload.get("procs") or []
    if isinstance(procs, dict):
        procs = [procs]
    return {
        "free_gb": round((payload.get("free_kb") or 0) / (1024 * 1024), 2),
        "total_gb": round((payload.get("total_kb") or 0) / (1024 * 1024), 2),
        "processes": [
            {"name": item.get("ProcessName"), "ws": item.get("WorkingSet64")}
            for item in procs if isinstance(item, dict)
        ],
    }


def one_chat(timeout):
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
        "mentions_locale": ("locale" in reply.lower()) or ("local" in reply.lower()),
    }


def phase(name, turns, timeout, out_path: Path):
    DIAG.parent.mkdir(parents=True, exist_ok=True)
    load_local_gateway_env()
    rows = []
    resident_before = residency()
    mem_before = memory()
    for _ in range(turns):
        rows.append(one_chat(timeout))
        rows[-1]["resident_after"] = residency()
    diag = DIAG.read_text(encoding="utf-8") if DIAG.exists() else ""
    payload = {
        "phase": name,
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "resident_before": resident_before,
        "memory_before": mem_before,
        "memory_after": memory(),
        "turns": rows,
        "diag_contains_prompt": PROMPT in diag,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({
        "phase": name,
        "ok": [row["ok"] for row in rows],
        "latency_ms": [row["latency_ms"] for row in rows],
        "error": [row["error"] for row in rows],
        "gateway_error": [row["gateway_error"] for row in rows],
        "diag_contains_prompt": payload["diag_contains_prompt"],
    }))


if __name__ == "__main__":
    label = sys.argv[1]
    turns = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 110
    dest = Path(sys.argv[4]) if len(sys.argv) > 4 else (
        ROOT / "NEXUS_JV07_LOCAL_CHAT" / f"evidence_{label}.json")
    phase(label, turns, timeout, dest)
