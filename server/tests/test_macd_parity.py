"""Parita' del MACD research con il buffer iMACD usato dall'EA MQL5."""

import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backtest


def test_macd_signal_is_nine_period_sma_not_ema():
    """MT5 iMACD espone SIGNAL = SMA(MACD, 9), non una EMA."""
    macd_values = [float(i) for i in range(1, 11)]
    ema26 = [100.0] * len(macd_values)
    ema12 = [base + macd for base, macd in zip(ema26, macd_values)]

    line, signal = backtest._macd_signal_series(ema12, ema26, period=9)

    assert line == macd_values
    assert signal[:8] == [None] * 8
    assert signal[8] == 5.0       # media 1..9
    assert signal[9] == 6.0       # media mobile 2..10


def test_macd_signal_waits_for_nine_valid_values():
    ema12 = [None, None] + [101.0] * 9
    ema26 = [None, None] + [100.0] * 9

    _, signal = backtest._macd_signal_series(ema12, ema26, period=9)

    assert signal[:10] == [None] * 10
    assert signal[10] == 1.0
