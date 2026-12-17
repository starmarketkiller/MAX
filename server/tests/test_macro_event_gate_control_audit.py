"""MEG-NFP-CPI-FOMC-001: read-only audit of which events use a given day as control."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[1] / "research_scripts"
sys.path.insert(0, str(RESEARCH))

from macro_event_gate_v1 import prereg as prereg_mod  # noqa: E402
from macro_event_gate_v1.calendar_loader import load_events_csv  # noqa: E402
from macro_event_gate_v1.control_audit import events_using_control_day, main  # noqa: E402

PKG = RESEARCH / "macro_event_gate_v1"
PREREG = PKG / "prereg_MEG-NFP-CPI-FOMC-001.json"
MEG_SOURCED = RESEARCH / "macro_calendar_v1" / "sourced" / "meg_nfp_cpi_fomc_sourced.csv"
TYPES = ("NFP", "CPI", "FOMC_STATEMENT")


@pytest.fixture(scope="module")
def prereg():
    return prereg_mod.load(str(PREREG))


@pytest.fixture(scope="module")
def events(prereg):
    return load_events_csv(str(MEG_SOURCED), allow_synthetic=False, event_types=TYPES)


def test_nfp_june_2024_gap_touches_exactly_one_event(prereg, events):
    """The missing 2024-07-05 NFP row is a control for one event only, as 1 of 4 controls."""
    hits = events_using_control_day(events, prereg, "2024-07-05")
    assert [(h["split"], h["event"], h["release_utc"]) for h in hits] == [
        ("discovery_a", "NFP", "2024-08-02T12:30:00+00:00"),
    ]
    hit = hits[0]
    assert hit["controls_now"] == ["2024-07-26", "2024-07-19", "2024-07-12", "2024-07-05"]
    # Adding the row or excluding the day gives the same replacement control.
    assert hit["controls_without_day"] == ["2024-07-26", "2024-07-19", "2024-07-12", "2024-06-28"]
    assert hit["n_events_in_split"] == 47


def test_event_day_is_never_its_own_control(prereg, events):
    assert events_using_control_day(events, prereg, "2024-08-02") == []


def test_day_outside_every_split_has_no_hits(prereg, events):
    assert events_using_control_day(events, prereg, "2022-06-03") == []


def test_malformed_day_is_rejected(prereg, events):
    with pytest.raises(ValueError):
        events_using_control_day(events, prereg, "2024-7-5x")


def test_cli_prints_json(capsys):
    main(["--calendar-csv", str(MEG_SOURCED), "--day", "2024-07-05"])
    out = capsys.readouterr().out
    assert '"2024-06-28"' in out and '"discovery_a"' in out
