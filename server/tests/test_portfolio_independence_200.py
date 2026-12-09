import importlib.util
from pathlib import Path


PATH = Path(__file__).parents[1] / "research_scripts" / "portfolio_independence_200.py"
SPEC = importlib.util.spec_from_file_location("portfolio_independence_200", PATH)
pi = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pi)


def trade(open_time, close_time, pnl=1.0):
    return {"openTime": open_time, "closeTime": close_time, "pnl": pnl}


def test_perfect_weekly_correlation_is_detected():
    a = [trade("2026-01-01 00:00", "2026-01-02 00:00", 1.0),
         trade("2026-01-08 00:00", "2026-01-09 00:00", -1.0)]
    b = [trade("2026-01-03 00:00", "2026-01-04 00:00", 2.0),
         trade("2026-01-10 00:00", "2026-01-11 00:00", -2.0)]
    result = pi.independence(a, b)
    assert result["weekly_return_correlation"] == 1.0
    assert result["verdict"] == "INSUFFICIENT_SAMPLE"


def test_overlapping_positions_are_measured_symmetrically():
    a = [trade("2026-01-01 00:00", "2026-01-03 00:00")]
    b = [trade("2026-01-02 00:00", "2026-01-04 00:00")]
    assert pi._interval_overlap(a, b) == 1.0


def test_small_samples_can_never_be_promoted_as_independent():
    a = [trade("2026-01-01 00:00", "2026-01-02 00:00")]
    b = [trade("2026-02-01 00:00", "2026-02-02 00:00")]
    assert pi.independence(a, b)["verdict"] == "INSUFFICIENT_SAMPLE"
