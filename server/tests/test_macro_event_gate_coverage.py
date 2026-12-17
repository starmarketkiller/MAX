"""MEG-NFP-CPI-FOMC-001: the runner refuses a calendar that lacks a preregistered event type."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[1] / "research_scripts"
sys.path.insert(0, str(RESEARCH))

from macro_event_gate_v1 import prereg as prereg_mod  # noqa: E402
from macro_event_gate_v1 import run_experiment  # noqa: E402
from macro_event_gate_v1.calendar_loader import (  # noqa: E402
    CalendarError,
    assert_event_coverage,
    load_events_csv,
)

PKG = RESEARCH / "macro_event_gate_v1"
PREREG = PKG / "prereg_MEG-NFP-CPI-FOMC-001.json"
FIXTURE = PKG / "fixtures" / "sample_events_synthetic.csv"
FOMC_SOURCED = RESEARCH / "macro_calendar_v1" / "sourced" / "fomc_statements_sourced.csv"
TYPES = ("NFP", "CPI", "FOMC_STATEMENT")


def _windows(prereg, *names):
    return {n: prereg_mod.split_window(prereg, n) for n in names}


def test_fixture_covers_both_discoveries():
    prereg = prereg_mod.load(str(PREREG))
    events = load_events_csv(str(FIXTURE), allow_synthetic=True)
    assert_event_coverage(events, TYPES, _windows(prereg, "discovery_a", "discovery_b"))


def test_missing_type_in_one_split_is_named():
    prereg = prereg_mod.load(str(PREREG))
    events = [
        e for e in load_events_csv(str(FIXTURE), allow_synthetic=True)
        if not (e["event"] == "CPI" and e["release_date_local"].startswith("2025"))
    ]
    with pytest.raises(CalendarError) as err:
        assert_event_coverage(events, TYPES, _windows(prereg, "discovery_a", "discovery_b"))
    text = str(err.value)
    assert "discovery_b: no rows for ['CPI']" in text
    assert "discovery_a" not in text


def test_fomc_only_sourced_calendar_is_refused_by_runner(tmp_path, monkeypatch):
    """The committed FOMC-only CSV is real data, but running the three-event
    hypothesis on it would be a silent scope change."""
    monkeypatch.setattr(run_experiment, "DATA_DIR", str(tmp_path / "data"))
    bars = tmp_path / "bars.csv"
    bars.write_text("start,open,high,low,close,ask_open,ask_close\n", encoding="utf-8")
    with pytest.raises(CalendarError) as err:
        run_experiment.main([
            "--split", "discovery_a",
            "--calendar-csv", str(FOMC_SOURCED),
            "--bars-csv", str(bars),
            "--out", str(tmp_path / "out"),
        ])
    assert "['CPI', 'NFP']" in str(err.value)
    assert not (tmp_path / "out").exists()


def test_combined_checks_each_discovery_separately(tmp_path, monkeypatch):
    monkeypatch.setattr(run_experiment, "DATA_DIR", str(tmp_path / "data"))
    cal = tmp_path / "cal.csv"
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    kept = [lines[0]] + [ln for ln in lines[1:] if not ln.startswith("NFP,2025")]
    cal.write_text("\n".join(kept) + "\n", encoding="utf-8")
    bars = tmp_path / "bars.csv"
    bars.write_text("start,open,high,low,close,ask_open,ask_close\n", encoding="utf-8")
    with pytest.raises(CalendarError, match=r"discovery_b: no rows for \['NFP'\]"):
        run_experiment.main([
            "--split", "combined_discoveries",
            "--calendar-csv", str(cal),
            "--bars-csv", str(bars),
            "--allow-synthetic-calendar",
            "--out", str(tmp_path / "out"),
        ])
