"""Vincoli anti-overfit dell'audit SCALP_EMA."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import scalp_ema_potential_audit as spa  # noqa: E402


def test_variants_are_predeclared_and_include_ablation_and_longer_hypotheses():
    assert set(spa.SIGNAL_VARIANTS) == {
        "current_ema_5_9_trend_20_rsi7",
        "ema_5_9_trend_20_without_rsi",
        "longer_ema_10_30_trend_100",
        "longer_ema_20_50_trend_200",
    }
    assert spa.VARIANT_META["longer_ema_20_50_trend_200"]["trend"] == 200


def test_current_signal_builder_matches_engine_baseline():
    closes = [100.0] * 30 + [99.0, 98.0, 97.0, 99.0, 102.0, 104.0]
    candles = [{"close": value} for value in closes]
    ind = {
        "close": closes,
        "ema5": spa.bt.ema_series(closes, 5),
        "ema9": spa.bt.ema_series(closes, 9),
        "ema20": spa.bt.ema_series(closes, 20),
        "rsi7": spa.bt.rsi_series(closes, 7),
    }
    challenger = spa.SIGNAL_VARIANTS["current_ema_5_9_trend_20_rsi7"]
    assert [challenger(candles, ind, i) for i in range(1, len(candles))] == [
        spa.bt.sig_scalp_ema(candles, ind, i) for i in range(1, len(candles))]


def test_train_selection_rejects_small_and_negative_rows():
    rows = [
        {"name": "small", "metrics": {"trades": 29, "profit_factor": 3.0,
                                           "expectancy_r": 1.0, "max_dd_pct": 1.0}},
        {"name": "negative", "metrics": {"trades": 40, "profit_factor": 0.8,
                                              "expectancy_r": -0.1, "max_dd_pct": 2.0}},
        {"name": "valid", "metrics": {"trades": 40, "profit_factor": 1.2,
                                           "expectancy_r": 0.1, "max_dd_pct": 5.0}},
    ]
    assert spa._select(rows) == "valid"


def test_validation_gate_requires_sample_edge_and_profit_factor():
    assert spa._validation_failures({
        "trades": 14, "profit_factor": 0.9, "expectancy_r": -0.1}) == [
            "insufficient_validation_sample", "validation_profit_factor",
            "validation_expectancy"]


def test_test_gate_rejects_edge_that_collapses_out_of_sample():
    test = {"profit_factor": 0.9, "expectancy_r": -0.1}
    stress = {"profit_factor": 0.8}
    assert spa._test_failures(test, stress) == [
        "test_profit_factor", "test_expectancy", "stress_profit_factor"]
