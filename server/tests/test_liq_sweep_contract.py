"""Causalita' D1 e parita' Pine del contratto LIQ_SWEEP."""
from pathlib import Path
import sys

sys.path.insert(0, "server")
import backtest as bt


ROOT = Path(__file__).resolve().parents[2]


def _bar(i, open_, high, low, close):
    return {"time": f"2026-01-{i + 1:02d} 00:00", "open": open_,
            "high": high, "low": low, "close": close}


def test_python_daily_sweep_uses_previous_bar_level():
    candles = [
        _bar(0, 100.0, 105.0, 95.0, 100.0),
        _bar(1, 94.0, 99.0, 90.0, 98.0),
    ]
    sess = {
        "asian_hi": [None, None], "asian_lo": [None, None],
        "pdh": [None, 105.0], "pdl": [None, 95.0],
    }
    sw = bt._sweep_ext_at_raw(
        candles, sess, 1, [1.0, 1.0], [None, None], [None, None],
        [None, None], [None, None])

    assert sw["confirmed"] is True
    assert sw["sweptPDL"] is True
    assert sw["dir"] == 1


def test_mql_steps_daily_reference_back_on_d1_profile():
    source = (ROOT / "MQL5/Include/NEXUS_v1/NXS_MarketAnalysis.mqh").read_text(
        encoding="utf-8")
    assert "int dailyShift   = (tf == PERIOD_D1  ? 2 : 1);" in source
    assert "iHigh(g_sym, PERIOD_D1, dailyShift)" in source
    assert "iLow (g_sym, PERIOD_D1, dailyShift)" in source
    assert "iHigh(g_sym, PERIOD_D1, 1)" not in source


def test_pine_uses_current_signal_bar_and_previous_daily_level():
    pine = (ROOT / "pinescript/NEXUS_LIQ_SWEEP.pine").read_text(
        encoding="utf-8")
    assert "h1v = high\n" in pine
    assert "l1v = low\n" in pine
    assert "c1v = close\n" in pine
    assert "o1v = open\n" in pine
    assert "h1v = high[1]" not in pine
    assert '"D", high[1]' in pine
    assert "useLiveTrail = input.bool(true" in pine
    assert "trailActivateAtr = input.float(1.0" in pine
