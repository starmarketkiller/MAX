"""Contratto challenger e gestione SCALP_RANGE_BRK."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import scalp_range_brk_potential_audit as srb  # noqa: E402


def test_breakout_challengers_are_predeclared():
    assert set(srb.SIGNAL_VARIANTS) == {
        "current_n12_body_0_4atr", "fast_n8_body_0_4atr",
        "n20_body_0_4atr", "turtle_n20_no_body_filter",
        "turtle_n55_no_body_filter"}


def test_breakout_range_excludes_current_bar(monkeypatch):
    candles = [{"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}
               for _ in range(15)]
    candles[14] = {"open": 100.0, "high": 103.0, "low": 100.0, "close": 102.0}
    monkeypatch.setattr(srb.bt, "atr_series", lambda c, n: [1.0] * len(c))
    signal = srb._range_breakout_signal(12, 0.4)
    assert signal(candles, {}, 14) == 1


def test_channel_exit_uses_prior_opposite_extreme():
    candles = [{"high": 102.0, "low": 99.0} for _ in range(12)]
    candles[11] = {"high": 101.0, "low": 98.5}
    pos = {"dir": 1}
    assert srb._channel_exit(10)(candles, {}, 11, pos) == ("CHANNEL_EXIT", 99.0)


def test_selection_requires_minimum_train_sample():
    rows = [{"name": "small", "metrics": {
        "trades": 29, "profit_factor": 2.0, "expectancy_r": 0.5,
        "max_dd_pct": 2.0}}]
    assert srb._select(rows) is None
