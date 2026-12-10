"""The screen records only runs that happened."""
from __future__ import annotations

from jarvis_v1.openjarvis_screen import CAPABILITIES, FIXTURES, NEED_GB, STATES, run_screen


def test_fixtures_and_capabilities_stay_inside_the_declared_states():
    assert len(FIXTURES) == 9
    assert [item["id"] for item in FIXTURES] == list(range(1, 10))
    assert NEED_GB == 6.95
    names = [item["name"] for item in CAPABILITIES]
    assert "Global Intelligence" in names
    assert "Context Engine" in names
    for item in CAPABILITIES:
        assert item["state"] in STATES
    assert next(item for item in CAPABILITIES if item["name"] == "Global Intelligence")["state"] == "UNKNOWN"


def test_screen_does_not_invent_scores_below_the_memory_floor():
    report = run_screen(6.58)
    assert report["decision"] == "INSUFFICIENT_EVIDENCE"
    assert report["paired_runs"] == 0
    assert len(report["rows"]) == 18
    assert all(row["success"] is None for row in report["rows"] if row["status"] == "NOT_RUN")
    nexus = {row["id"]: row for row in report["rows"] if row["system"] == "nexus"}
    assert nexus[1]["status"] == "RUN" and nexus[1]["success"] is True
    assert nexus[1]["historical_index_used"] is False
    assert nexus[9]["status"] == "RUN" and nexus[9]["success"] is True
    assert nexus[9]["cycle_blocked"] is True
    assert nexus[9]["model_calls"] == 0
    assert nexus[2]["success"] is True
    assert "Piano di Continuazione" in nexus[2]["source"]
    assert nexus[3]["success"] is True
    assert "squalificato" in nexus[3]["excerpt"].lower()
    assert "Bake-Off" in nexus[3]["source"]
    for item_id in (4, 5, 6, 7, 8):
        assert nexus[item_id]["status"] == "NOT_RUN"
        assert "6.95" in nexus[item_id]["reason"]
    assert all(row["status"] == "NOT_RUN" for row in report["rows"] if row["system"] == "openjarvis")
    try:
        run_screen(6.58, openjarvis_runnable=True)
    except RuntimeError as exc:
        assert "not authorized" in str(exc)
    else:
        assert False
