"""Claimed local processes repair a real attempt-binding defect."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from jarvis_v1.multi_agent_workflow import MultiAgentWorkflow

ATTEMPT = "a" * 32
BROKEN = '''class Gate:
    def recover(self) -> str:
        fence = {"state": "ACCEPTED", "attempt_id": "%s"}
        state = fence.get("state")
        if state != "ACCEPTED":
            return "AMBIGUOUS"
        return "HISTORICAL_ACCEPTED"
''' % ATTEMPT


def test_unclaimed_coder_does_not_start():
    proc = subprocess.run(
        [sys.executable, "-m", "jarvis_v1.deterministic_coding_executor"],
        cwd=str(Path(__file__).resolve().parents[1]),
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        capture_output=True, text=True, check=False)
    assert proc.returncode == 2


def test_two_processes_bind_the_attempt_and_release_the_next_step(tmp_path):
    source = tmp_path / "broken_gate.py"
    source.write_text(BROKEN, encoding="utf-8")
    workflow = MultiAgentWorkflow(tmp_path)
    first = workflow.run(mission_id="NEXUS-ATTEMPT-01", attempt_id=ATTEMPT, broken_source=source)
    assert first["verdict"] == "APPROVE"
    assert first["delivery_state"] == "HISTORICAL_ACCEPTED"
    assert first["follow_approved"] is True
    assert first["f2_closed"] is False
    assert first["model"].get("coding_author") is not True
    assert len(set(first["pids"])) >= 2
    assert os.getpid() not in first["pids"]
    assert "ATTEMPT_MISMATCH" in (tmp_path / "bound_gate.py").read_text(encoding="utf-8")
    assert "TASK_NEXT_ATTEMPT" in (tmp_path / "follow_up.py").read_text(encoding="utf-8")
    second = workflow.run(mission_id="NEXUS-ATTEMPT-01", attempt_id=ATTEMPT, broken_source=source)
    assert second["process_starts"] == 0
    assert second["executed_now"] is False
    out = Path(r"C:\Users\User\ClaudeWork\NEXUS_AI_DEV_ENGINE_V1\workflow_metrics.json")
    out.write_text(json.dumps({"first": first, "second": second}, indent=2), encoding="utf-8")
