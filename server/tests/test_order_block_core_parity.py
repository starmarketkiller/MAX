"""Contratto causale del core ORDER_BLOCK condiviso con OB_MIT."""
from pathlib import Path
import sys

sys.path.insert(0, "server")
import backtest as bt


def _fixture(with_opposite_origin=True):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.1,
    } for i in range(40)]
    if with_opposite_origin:
        candles[26] = {
            "time": "26", "open": 100.5, "high": 100.7,
            "low": 99.8, "close": 100.0,
        }
    candles[27] = {
        "time": "27", "open": 100.0, "high": 103.2,
        "low": 99.8, "close": 103.0,
    }
    # La barra chiusa precedente conferma il rigetto.
    candles[30] = {
        "time": "30", "open": 100.2, "high": 101.0,
        "low": 99.9, "close": 100.7,
    }
    # La barra corrente tocca la zona, ma e' bearish: non deve sostituire
    # la rejection della barra precedente richiesta dal MQL5.
    candles[31] = {
        "time": "31", "open": 100.6, "high": 100.6,
        "low": 99.9, "close": 100.1,
    }
    return candles


def test_displacement_shift_and_previous_closed_rejection_match_mql():
    candles = _fixture()
    signals = bt._ob_series(candles, [1.0] * len(candles))

    assert signals[29] == 0  # shift 3 non e' ancora visibile
    assert signals[30] == 0  # crea la zona; non entra sulla stessa barra
    assert signals[31] == 1  # touch corrente + rejection chiusa precedente


def test_missing_opposite_origin_does_not_fall_back_to_displacement():
    candles = _fixture(with_opposite_origin=False)
    signals = bt._ob_series(candles, [1.0] * len(candles))

    assert all(signal == 0 for signal in signals)


def test_registry_does_not_mislabel_synthetic_higher_tf_as_fixed_h1():
    assert bt.STRATEGIES["ORDER_BLOCK"] is bt.sig_order_block
    assert bt.STRATEGIES["OB_MIT"] is bt.sig_ob_mit


def test_pine_uses_previous_bar_for_rejection_and_current_range_for_touch():
    root = Path(__file__).resolve().parents[2]
    pine = (root / "pinescript/NEXUS_ORDER_BLOCK.pine").read_text(
        encoding="utf-8")
    assert "invalidatedBuy = close[1] < obBuyLo" in pine
    assert "rejectionBuy = close[1] > open[1]" in pine
    assert "invalidatedSell = close[1] > obSellHi" in pine
    assert "rejectionSell = close[1] < open[1]" in pine
    assert "touchedBuy   = low <= obBuyHi and high >= obBuyLo" in pine
    assert "touchedSell   = high >= obSellLo and low <= obSellHi" in pine
