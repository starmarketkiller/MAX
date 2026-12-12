"""Confined local coding tools. A model is not called below the RAM floor."""
from __future__ import annotations

from pathlib import Path

from jarvis_v1.execution_route import MIN_FREE_RAM_GB

AIDER_PYTHON = Path(
    r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\aider-venv\Scripts\python.exe")
OPENCODE = Path(
    r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\opencode"
    r"\node_modules\opencode-ai\bin\opencode.exe")
MODEL = "ministral-3:3b"
MODEL_GB = 2.95
# AirLLM 4.0.1 utils.py: default_device returns cpu when CUDA and MPS are absent.
# The NF4 helpers in the same file still call tensor.cuda(). No model was downloaded.
AIRLLM = "cpu-selector-present; quantized path still calls cuda"


def need_gb() -> float:
    return MIN_FREE_RAM_GB + MODEL_GB


def aider_command(message: str, map_tokens: str = "0", source_file: str | None = None) -> list[str]:
    if not message.strip():
        raise ValueError("message")
    if not str(map_tokens).isdigit():
        raise ValueError("map_tokens")
    command = [
        str(AIDER_PYTHON), "-m", "aider",
        "--model", f"ollama_chat/{MODEL}",
        "--no-analytics", "--no-auto-commits", "--no-dirty-commits",
        "--no-auto-lint", "--no-auto-test", "--no-gitignore",
        "--map-tokens", str(map_tokens), "--no-stream",
        "--message", message,
    ]
    if source_file is not None:
        name = str(source_file).replace("\\", "/")
        if not name or name.startswith("/") or ":" in name or any(part == ".." for part in name.split("/")):
            raise ValueError("source_file")
        command.extend(["--file", name])
    return command


def attempt(free_ram_gb: float, message: str) -> dict:
    from jarvis_v1.one_request import _allowed
    from orchestrator_v1.core import resource_lease
    if not _allowed(message):
        return {"status": "AUTHORIZATION_REQUIRED", "calls": 0, "model": MODEL}
    allowed, why = resource_lease.model_load_allowed()
    if not allowed:
        return {"status": "QUEUED_RESOURCE", "calls": 0, "model": MODEL, "reason": why}
    command = aider_command(message)
    if any(flag in command for flag in ("--yes-always", "--auto-commits")):
        raise ValueError("confinement")
    if free_ram_gb < need_gb():
        return {
            "status": "QUEUED_RESOURCE", "calls": 0, "model": MODEL,
            "free_ram_gb": free_ram_gb, "need_gb": round(need_gb(), 2),
            "aider": "0.86.2", "opencode": "1.19.6", "airllm": AIRLLM,
        }
    return {"status": "READY", "calls": 0, "command": command, "model": MODEL}
