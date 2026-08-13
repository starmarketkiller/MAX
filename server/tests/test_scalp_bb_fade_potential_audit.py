"""Contratto e gate dell'audit SCALP_BB_FADE."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import scalp_bb_fade_potential_audit as sba  # noqa: E402


def test_official_period_deviation_pairs_are_frozen():
    assert sba.VARIANT_META["true_reentry_10_1_9"]["deviations"] == 1.9
    assert sba.VARIANT_META["true_reentry_50_2_1"]["deviations"] == 2.1
    assert len(sba.SIGNAL_VARIANTS) == 5


def test_true_reentry_uses_previous_and_current_bands():
    closes = [100.0] * 20 + [90.0, 96.0]
    candles = [{
        "time": f"2026-01-{i + 1:02d} 00:00", "open": value,
        "high": value + 0.1, "low": value - 0.1, "close": value,
    } for i, value in enumerate(closes)]
    signal = sba._true_reentry_signal(20, 2.0)
    assert signal(candles, {}, 21) == 1


def test_middle_band_target_is_on_profitable_side():
    closes = [100.0] * 19 + [90.0]
    candles = [{"close": value} for value in closes]
    sl, tp = sba._mean_target_sltp(1.0)(candles, {}, 19, 1, 90.0, 2.0)
    assert sl == 88.0
    assert tp > 90.0


def test_selection_and_holdout_gates_are_strict():
    rows = [
        {"name": "small", "metrics": {"trades": 29, "profit_factor": 4.0,
                                           "expectancy_r": 1.0, "max_dd_pct": 1.0}},
        {"name": "valid", "metrics": {"trades": 30, "profit_factor": 1.2,
                                           "expectancy_r": 0.1, "max_dd_pct": 3.0}},
    ]
    assert sba._select(rows) == "valid"
    assert sba._validation_failures({
        "trades": 14, "profit_factor": 0.9, "expectancy_r": -0.1}) == [
            "insufficient_validation_sample", "validation_profit_factor",
            "validation_expectancy"]
