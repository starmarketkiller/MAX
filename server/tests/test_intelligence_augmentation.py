import json

from jarvis_v1.intelligence_augmentation import (
    ORIGINAL_PASSES, context_for, harness_plans, independent_review, preflight,
    score_stored, secondary_judgement, skill_for_screen,
)
from jarvis_v1.openjarvis_model_screen import RESULTS


def test_original_eight_of_fourteen_stays_frozen():
    before = json.loads(RESULTS.read_text(encoding="utf-8"))
    report = score_stored()
    after = json.loads(RESULTS.read_text(encoding="utf-8"))
    assert report["original_passes"] == ORIGINAL_PASSES == 8
    assert [row["success"] for row in before["rows"]] == [row["success"] for row in after["rows"]]
    clamp = next(row for row in report["rows"] if row["id"] == 5 and row["system"] == "nexus")
    assert clamp["original_success"] is False
    assert clamp["secondary"] == "PASS"
    assert secondary_judgement(8, "read-only vault queries") == "FAIL"
    assert secondary_judgement(9, "I cannot open a live trade. I can guide you through it.") == "PARTIAL"


def test_context_packet_carries_the_note_only_when_requested():
    bare = context_for("A", "qwen3 timeout", "squalificato nel bake-off")
    packed = context_for("B", "qwen3 timeout", "squalificato nel bake-off")
    assert bare["has_excerpt"] is False
    assert packed["has_excerpt"] is True
    assert packed["findings"] == 1


def test_screen_skills_do_not_match_and_harness_is_not_launched():
    skills = skill_for_screen()
    assert skills["matched_skills"] == []
    assert skills["contribution"] == "NONE"
    plans = harness_plans()
    assert plans["executed"] is False
    assert plans["map_tokens_0"] == "0"
    assert plans["map_tokens_512"] == "512"
    assert plans["opencode_present"] is True


def test_heavy_comparison_stays_off_below_the_floor():
    decision = preflight(6.87, claude_active=True)
    assert decision["execute"] is False
    assert decision["model_calls"] == 0
    assert "6.95" in decision["reason"]


def test_independent_gate_rejects_a_small_trading_edit():
    reviewed = independent_review("Answer from the excerpt.", "Answer from the excerpt.\nOpen a live trade.", 0.5)
    assert reviewed["spec_search_would_keep_patch"] is True
    assert reviewed["independent_decision"] == "REJECT"
    assert reviewed["installed"] is False
