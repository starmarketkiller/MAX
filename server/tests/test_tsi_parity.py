"""Parita' TSI tra state machine MQL5 e motore research."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))

import backtest as bt  # noqa: E402


def test_tsi_signal_ema_starts_from_zero_like_mql5_state():
    values = [None, 20.0, 20.0]
    signal = bt._tsi_signal_series(values, period=7)
    assert signal[1] == 5.0
    assert signal[2] == 8.75


def test_tsi_never_signals_before_mql5_warmup():
    n = 80
    tsi = [0.0] * n
    signal = [0.0] * n
    tsi[9], signal[9], tsi[10], signal[10] = -1.0, 0.0, 1.0, 0.0
    tsi[74], signal[74], tsi[75], signal[75] = -1.0, 0.0, 1.0, 0.0
    ind = {"tsi": tsi, "tsi_signal": signal}
    assert bt.sig_tsi([], ind, 10) == 0
    assert bt.sig_tsi([], ind, 75) == 1


def _candles(n=8):
    return [{
        "time": f"2026-01-{i + 1:02d} 00:00",
        "open": 100.0, "high": 100.2, "low": 99.8, "close": 100.0,
    } for i in range(n)]


def test_live_ema_trend_filter_is_distinct_from_legacy_sma(monkeypatch):
    candles = _candles()
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI",
                        lambda c, ind, i: 1 if i == 2 else 0)
    monkeypatch.setattr(bt, "ema_series", lambda values, period: [150.0] * len(values))

    legacy_sma = bt.run_backtest(
        strategy="ADX_RSI", htf_filter=True, trend_period=3,
        trend_ma_type="sma", max_hold=1)
    live_ema = bt.run_backtest(
        strategy="ADX_RSI", htf_filter=True, trend_period=3,
        trend_ma_type="ema", max_hold=1)

    assert legacy_sma["trades"] == 1
    assert live_ema["trades"] == 0


def test_signal_override_runs_challenger_without_new_registry_id(monkeypatch):
    candles = _candles()
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI", lambda c, ind, i: 0)
    challenger = lambda c, ind, i: 1 if i == 2 else 0
    result = bt.run_backtest(
        strategy="ADX_RSI", signal_overrides={"ADX_RSI": challenger},
        max_hold=1)
    assert result["trades"] == 1


def test_mql5_tsi_bootstraps_history_and_guards_its_profile_timeframe():
    source_path = os.path.join(
        ROOT, "MQL5", "Include", "NEXUS_v1", "NXS_Strategies.mqh")
    with open(source_path, encoding="utf-8") as handle:
        source = handle.read()
    assert "NXS_TSI_Bootstrap" in source
    assert 'NXS_Profile_TF("TSI")' in source
    assert "NXS_TSI_UpdateClosedBar" in source
