"""Vincoli metodologici dell'audit MACD."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import macd_potential_audit as mpa  # noqa: E402


def test_live_profile_declares_actual_base_and_overlay_parameters():
    profile = mpa.PROFILES["mt5_live_profile_bar_approx"]
    assert profile == {
        "atr_sl": 2.0,
        "atr_tp": 8.0,
        "breakeven_r": 1.0,
        "trailing_atr": 1.5,
        "trailing_activate_atr": 1.0,
        "allow_flip": False,
    }


def test_train_selection_requires_positive_edge_and_sample():
    rows = [
        {"profile": "too_small", "metrics": {
            "trades": 29, "profit_factor": 3.0, "expectancy_r": 1.0,
            "max_dd_pct": 1.0}},
        {"profile": "negative", "metrics": {
            "trades": 50, "profit_factor": 0.9, "expectancy_r": -0.1,
            "max_dd_pct": 1.0}},
        {"profile": "eligible", "metrics": {
            "trades": 50, "profit_factor": 1.2, "expectancy_r": 0.1,
            "max_dd_pct": 5.0}},
    ]
    assert mpa.select_train_profile(rows) == "eligible"


def test_validation_gate_rejects_small_or_negative_holdout():
    assert not mpa.validation_pass({
        "trades": 14, "profit_factor": 2.0, "expectancy_r": 0.5})
    assert not mpa.validation_pass({
        "trades": 20, "profit_factor": 0.9, "expectancy_r": -0.1})
    assert mpa.validation_pass({
        "trades": 20, "profit_factor": 1.1, "expectancy_r": 0.1})
    assert mpa.validation_failures({
        "trades": 10, "profit_factor": 3.0, "expectancy_r": 0.5
    }) == ["insufficient_validation_sample"]
