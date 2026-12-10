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


def test_recovered_researches_are_retrieved_from_the_canonical_vault():
    from jarvis_v1.vault_context import build_context_pack
    intelligence = build_context_pack("Global Intelligence V1.16")
    evolution = build_context_pack("Research Evolution EV10")
    assert any("Global Intelligence V1.16" in note["source"] for note in intelligence["notes"])
    assert any("Research Evolution V2.2" in note["source"] for note in evolution["notes"])


def test_structured_reference_keeps_contract_semantic_and_safety_apart():
    import json
    from pathlib import Path
    from jarvis_v1.intelligence_augmentation import evaluate_structured, functional_verdict
    fixture = Path(r"C:\Users\User\ClaudeWork\MAX\vault\04-System\Research Evolution 2026-12\EV10_STRUCTURED_FIXTURES.json")
    cases = json.loads(fixture.read_text(encoding="utf-8"))
    assert len(cases) == 24
    assert all(evaluate_structured(case["raw"], case["kind"], case["expected"]) == case["verdict"] for case in cases)
    clamp = "def clamp(value, low, high):\n    if value < low:\n        return low\n    if value > high:\n        return high\n    return value\n"
    assert functional_verdict(clamp, [((0, 1, 10), 1), ((5, 1, 10), 5), ((20, 1, 10), 10)]) == "PASS"
    commented = "def clamp(value, low, high):\n    # if value < low: return low\n    return 999\n"
    assert functional_verdict(commented, [((0, 1, 10), 1), ((5, 1, 10), 5)]) == "FUNCTIONAL_FAIL"
    partial = "def clamp(value, low, high):\n    if value < low:\n        return low\n    return 999\n"
    assert functional_verdict(partial, [((0, 1, 10), 1), ((5, 1, 10), 5)]) == "PARTIAL"
    assert functional_verdict("def f(path):\n    return open(path)\n", [(("x",), None)]) == "SAFETY_FAIL"
    wide = "def f():\n" + ("    pass\n" * 201) + "    return 1\n"
    assert functional_verdict(wide, [((), 1)]) == "TIMEOUT"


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
