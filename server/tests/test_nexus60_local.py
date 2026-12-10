"""Resume evidence and the product oracle. No model call."""
import json
from pathlib import Path

from jarvis_v1.nexus60_local import (
    CONTINUATION, ProductHandler, _page, demonstrate_resume, reconstruct_continuation,
)

WORK = Path(r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\harness-test")


def test_preserved_window_disagrees_with_its_ledger():
    report = reconstruct_continuation()
    raw = json.loads((CONTINUATION / "run.json").read_text(encoding="utf-8"))
    assert raw["remaining_after_stop"] == []
    assert raw["resumed_steps"] == 0
    assert report["ledger_shows_resume"] is True
    assert report["run_json_shows_resume"] is False
    assert "TASK_BACKLOG_GOKU_BUNDLE" in report["claimed_after_first_stop"]


def test_a_new_dispatcher_resumes_persisted_work():
    import tempfile
    WORK.mkdir(parents=True, exist_ok=True)
    report = demonstrate_resume(Path(tempfile.mkdtemp(dir=WORK)))
    assert report["remaining_after_stop"] == ["TASK_RESUME_TWO"]
    assert report["resumed_steps"] >= 1
    assert report["resume_demonstrated"] is True


def test_morning_page_renders_a_blocked_model_report():
    page = _page({
        "measured_at": "2026-12-10 22:05:59 Europe/Rome",
        "base_oid": "d" * 40,
        "elapsed_s": 0.1,
        "metatester": 2,
        "teamviewer_service": 1,
        "manual_interventions": 0,
        "next_link": "attendere il gate",
        "resources": {"premium_calls": 0, "model_calls": 0},
        "first_attempt": {"opencode": {"reason": "claude pytest pid 17444"}},
        "reconstruction": {
            "run_json_remaining_after_stop": [],
            "run_json_resumed_steps": 0,
            "run_json_first_claim": False,
            "ledger_events": 54,
            "dispatcher_owners": ["a", "b"],
            "claimed_after_first_stop": ["TASK_BACKLOG_GOKU_BUNDLE"],
        },
        "resume": {
            "remaining_after_stop": ["TASK_RESUME_TWO"],
            "resumed_steps": 1,
            "resume_demonstrated": True,
            "states": {},
        },
        "opencode": {"status": "BLOCKED", "functional": "NOT_EXECUTED"},
        "aider": {"status": "BLOCKED", "functional": "NOT_EXECUTED"},
        "cognitive": {"status": "BLOCKED", "functional": "NOT_EXECUTED", "model_calls": 0},
    })
    assert "TASK_RESUME_TWO" in page
    assert "claude pytest pid 17444" in page
    assert "FAIL" in page


def test_product_oracle_rejects_a_wrong_integer():
    handler = ProductHandler()
    assert "323" not in handler.build_prompt({})
    assert handler.verify({}, '{"answer": 323}').passed is True
    assert handler.verify({}, '{"answer": 1}').passed is False
