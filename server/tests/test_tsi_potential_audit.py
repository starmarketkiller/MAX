"""Vincoli dei challenger e della selezione TSI."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import tsi_potential_audit as tpa  # noqa: E402


def test_web_challengers_are_predeclared_and_distinct():
    assert set(tpa.SIGNAL_VARIANTS) == {
        "current_signal_cross_25_13_7", "zero_line_cross_25_13",
        "signal_cross_zero_aligned_25_13_7", "sd_tsi_39_5_5"}
    assert tpa.VARIANT_META["sd_tsi_39_5_5"]["params"]["entry"] == [39, 5, 5]


def test_selection_rejects_small_or_negative_train_rows():
    rows = [
        {"name": "small", "metrics": {"trades": 29, "profit_factor": 4.0,
                                         "expectancy_r": 1.0, "max_dd_pct": 1.0}},
        {"name": "negative", "metrics": {"trades": 50, "profit_factor": 0.8,
                                            "expectancy_r": -0.1, "max_dd_pct": 1.0}},
        {"name": "valid", "metrics": {"trades": 50, "profit_factor": 1.2,
                                         "expectancy_r": 0.1, "max_dd_pct": 5.0}},
    ]
    assert tpa._select(rows) == "valid"


def test_sd_tsi_signal_respects_long_warmup():
    candles = [{"close": 100.0 + i * 0.1} for i in range(120)]
    signal = tpa._sd_tsi_signal()
    ind = {}
    assert all(signal(candles, ind, i) == 0 for i in range(117))
