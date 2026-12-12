"""Resume, interruption, skip and completion for the cognitive harness.

These tests do not call Ollama. A stored complete flag must not hide executed:false.
"""
import tempfile
from pathlib import Path

from jarvis_v1.cognitive_window import harness_progress, harness_row_status, run_harness

WORK = Path(r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\harness-test")


def _workspace() -> Path:
    WORK.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=WORK))


def _fail_row(budget: str) -> dict:
    return {
        "harness": "nexus-aider", "map_tokens": budget, "executed": True, "exit": 0,
        "source_changed": False, "functional": "PARTIAL",
    }


def _pass_row(harness: str, budget=None) -> dict:
    row = {
        "harness": harness, "executed": True, "exit": 0,
        "source_changed": True, "functional": "PASS",
    }
    if budget is not None:
        row["map_tokens"] = budget
    return row


def test_executed_false_is_not_a_completed_section():
    progress = harness_progress([{"harness": "opencode", "present": True, "executed": False}])
    assert progress["complete"] is False
    assert progress["slots"]["opencode"] == "NOT_EXECUTED"
    assert ("opencode", None) in progress["pending"]


def test_exit_zero_without_a_source_change_is_fail_and_is_skipped():
    row = _fail_row("0")
    assert harness_row_status(row) == "FAIL"
    progress = harness_progress([row, _fail_row("512"), _pass_row("opencode")])
    assert progress["complete"] is True
    assert ("nexus-aider", "0") not in progress["pending"]
    assert progress["slots"]["nexus-aider:0"] == "FAIL"


def test_a_resource_block_stays_pending():
    runs = [
        _pass_row("nexus-aider", "0"),
        {"harness": "nexus-aider", "map_tokens": "512", "executed": False,
         "reason": "available 4.655 GB is below 6.95 GB"},
    ]
    progress = harness_progress(runs)
    assert progress["complete"] is False
    assert progress["slots"]["nexus-aider:512"] == "BLOCKED"
    assert ("nexus-aider", "512") in progress["pending"]
    assert ("nexus-aider", "0") not in progress["pending"]


def test_a_later_terminal_row_replaces_an_earlier_block():
    runs = [
        {"harness": "nexus-aider", "map_tokens": "512", "executed": False,
         "reason": "available 4.655 GB is below 6.95 GB"},
        _fail_row("512"),
    ]
    progress = harness_progress(runs)
    assert progress["slots"]["nexus-aider:512"] == "FAIL"
    assert ("nexus-aider", "512") not in progress["pending"]


def test_missing_slot_is_not_executed_rather_than_skipped():
    progress = harness_progress([_fail_row("0"), _fail_row("512")])
    assert progress["slots"]["opencode"] == "NOT_EXECUTED"
    assert progress["complete"] is False


def test_stored_complete_flag_does_not_skip_an_unexecuted_opencode(monkeypatch):
    tmp_path = _workspace()
    binary = tmp_path / "opencode.exe"
    binary.write_text("", encoding="utf-8")
    monkeypatch.setattr("jarvis_v1.local_harness.OPENCODE", binary)
    calls = []

    def launch(command, cwd):
        calls.append(command)
        Path(cwd, "clamp.py").write_text(
            "def clamp(value, low, high):\n"
            "    if value < low:\n        return low\n"
            "    if value > high:\n        return high\n"
            "    return value\n",
            encoding="utf-8",
        )
        return type("Done", (), {"returncode": 0, "stdout": "edited", "stderr": ""})()

    report = {"harness": {"complete": True, "runs": [_fail_row("0"), _fail_row("512"), {
        "harness": "opencode", "present": True, "executed": False,
    }]}}
    result = run_harness(
        report, root=tmp_path / "repo", launch=launch,
        free_gb=lambda: 9.0, heavy=lambda: None, save=lambda _report: None,
    )
    assert calls and "opencode.exe" in calls[0][0]
    assert all("aider" not in part for command in calls for part in command)
    assert result["slots"]["opencode"] == "PASS"
    assert result["complete"] is True


def test_low_ram_interrupts_before_any_launch():
    calls = []
    report = {"harness": {"complete": False, "runs": []}}
    result = run_harness(
        report, root=_workspace() / "repo", launch=lambda command, cwd: calls.append(command),
        free_gb=lambda: 1.0, heavy=lambda: None, save=lambda _report: None,
    )
    assert calls == []
    assert result["complete"] is False
    assert result["slots"]["nexus-aider:0"] == "BLOCKED"
    assert result["slots"]["opencode"] == "BLOCKED"


def test_a_terminal_section_is_not_launched_again(monkeypatch):
    tmp_path = _workspace()
    binary = tmp_path / "opencode.exe"
    binary.write_text("", encoding="utf-8")
    monkeypatch.setattr("jarvis_v1.local_harness.OPENCODE", binary)
    calls = []

    def launch(command, cwd):
        calls.append(list(command))
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    report = {"harness": {"runs": [_fail_row("0"), _fail_row("512")]}}
    result = run_harness(
        report, root=tmp_path / "repo", launch=launch,
        free_gb=lambda: 9.0, heavy=lambda: None, save=lambda _report: None,
    )
    assert len(calls) == 1
    assert calls[0][0].endswith("opencode.exe")
    assert result["slots"]["nexus-aider:0"] == "FAIL"
    assert result["slots"]["opencode"] == "FAIL"
