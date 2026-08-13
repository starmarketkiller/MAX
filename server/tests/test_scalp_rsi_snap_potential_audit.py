"""Contratto challenger e gate SCALP_RSI_SNAP."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import scalp_rsi_snap_potential_audit as sra  # noqa: E402


def test_rsi_challengers_are_predeclared():
    assert set(sra.SIGNAL_VARIANTS) == {
        "current_rsi7_turn_20_80", "rsi7_threshold_reentry_20_80",
        "wilder_rsi14_threshold_reentry_30_70", "connors_rsi2_10_90_sma200",
        "wilder_rsi14_failure_swing_30_70"}
    assert sra.VARIANT_META["connors_rsi2_10_90_sma200"]["trend"] == 200


def test_threshold_reentry_requires_cross_and_reversal_candle(monkeypatch):
    candles = [
        {"open": 100.0, "close": 100.0},
        {"open": 99.0, "close": 100.0},
    ]
    monkeypatch.setattr(sra.bt, "rsi_series", lambda closes, period: [19.0, 21.0])
    signal = sra._threshold_reentry_signal(7, 20, 80)
    assert signal(candles, {}, 1) == 1


def test_train_selection_rejects_small_sample():
    rows = [
        {"name": "small", "metrics": {"trades": 29, "profit_factor": 4.0,
                                           "expectancy_r": 1.0, "max_dd_pct": 1.0}},
        {"name": "valid", "metrics": {"trades": 30, "profit_factor": 1.1,
                                           "expectancy_r": 0.1, "max_dd_pct": 3.0}},
    ]
    assert sra._select(rows) == "valid"


def test_small_positive_candidate_cannot_be_selected():
    rows = [{"name": "promising_but_small", "metrics": {
        "trades": 26, "profit_factor": 1.57, "expectancy_r": 0.303,
        "max_dd_pct": 5.12}}]
    assert sra._select(rows) is None
