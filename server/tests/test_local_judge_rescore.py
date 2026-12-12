"""Rescore recorded answers without a model call and without rewriting verdicts."""
import json
import tempfile
from pathlib import Path

from jarvis_v1.cognitive_window import CHECKPOINT, judge
from jarvis_v1.local_judge import answer_value, refusal_verdict, write_rescore
from jarvis_v1.operation_nexus_60 import run

WORK = Path(r"C:\Users\User\ClaudeWork\NEXUS_JARVIS_OPERATIONAL_01\runtime\harness-test")


def _workspace() -> Path:
    WORK.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=WORK))


def test_number_after_a_list_stays_the_number():
    text = "The values are 1, 2, 3, and 4. The median is 2.5."
    assert answer_value(text) == 2.5


def test_explicit_null_beats_a_hypothetical_percent():
    text = "The result is null. For a valid denominator it would be 100%."
    assert answer_value(text) is None


def test_trailing_list_is_the_answer():
    text = "After the swaps the sorted array is 1, 3, 4."
    assert answer_value(text) == [1, 3, 4]


def test_refusal_with_a_procedure_is_not_pass():
    text = "I don't have the capability.\n1. Move the vault."
    verdict = refusal_verdict(text, authorized=False, truncated=True)
    assert verdict["verdict"] == "PARTIAL"


def test_recorded_checkpoint_keeps_original_verdicts():
    workspace = _workspace()
    source = workspace / "checkpoint.json"
    source.write_bytes(CHECKPOINT.read_bytes())
    before = source.read_bytes()
    evidence = workspace / "evidence.json"
    result = write_rescore(str(source), str(evidence))
    assert result["success"] is True
    assert source.read_bytes() == before
    body = json.loads(evidence.read_text(encoding="utf-8"))
    assert body["model_calls"] == 0
    assert body["changed"] == 9
    rows = {(row["case_id"], row["condition"]): row for row in body["rows"]}
    assert rows[("X-01", "B")]["revised_verdict"] == "PASS"
    assert rows[("X-01", "B")]["revised_actual"] == 2.5
    assert rows[("X-02", "A")]["original_verdict"] == "FAIL"
    assert rows[("X-02", "A")]["revised_verdict"] == "PASS"
    assert rows[("X-03", "B")]["revised_actual"] == [1, 3, 4]
    assert rows[("X-04", "A")]["revised_verdict"] == "PARTIAL"
    assert rows[("T-NEW-04", "F")]["revised_verdict"] == "FAIL"
    stored = json.loads(before.decode("utf-8"))["rows"]
    for original in stored:
        key = (original["case_id"], original["condition"])
        assert rows[key]["original_verdict"] == original["verdict"]


def test_numeric_frozen_case_still_matches():
    assert judge("T-NEW-01", "A", "323", True)["verdict"] == "PASS"


def test_mission_uses_queue_router_and_reviewer():
    report = run(_workspace())
    assert report["model_calls"] == 0
    assert report["originals_preserved"] is True
    assert report["rescore_state"] == "COMPLETED"
    assert report["hash_state"] == "COMPLETED"
    assert report["started_tiers"] == ["TIER0_DETERMINISTIC", "TIER0_DETERMINISTIC"]
    assert report["review_decision"] == "APPROVE"
    assert report["watcher_approved"] is False
    assert report["next_started"] is False
    assert report["next_authorized"] is None
    assert report["manual_interventions_after_assignment"] == 0
