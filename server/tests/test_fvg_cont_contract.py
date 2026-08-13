"""Parita' causale del core FVG_CONT e del trailing multi-timeframe."""
import sys
from pathlib import Path

sys.path.insert(0, "server")
import backtest as bt


def _bar(open_, high, low, close):
    return {"time": "2026-01-01 00:00", "open": open_, "high": high,
            "low": low, "close": close}


def test_fvg_core_uses_closed_shift1_vs_shift3_and_directional_reaction():
    candles = [
        _bar(100.0, 101.0, 99.0, 100.0),
        _bar(100.5, 103.0, 100.0, 102.5),
        _bar(102.0, 104.0, 101.5, 103.5),
    ]
    assert bt.sig_fvg_cont_core(candles, {}, 2) == 1

    # Il gap esiste ancora, ma la terza candela ribassista senza pin bullish
    # fallisce la prima parte obbligatoria di NXS_SMCReactionOK.
    candles[2] = _bar(103.5, 104.0, 101.5, 102.0)
    assert bt.sig_fvg_cont_core(candles, {}, 2) == 0


def test_fvg_core_accepts_directional_pin_even_with_opposite_candle_color():
    candles = [
        _bar(100.0, 101.0, 99.0, 100.0),
        _bar(101.0, 104.0, 100.5, 103.0),
        # lower wick 2.0, body 0.2, range 2.5 -> pin bullish
        _bar(103.8, 104.0, 101.5, 103.6),
    ]
    assert bt.sig_fvg_cont_core(candles, {}, 2) == 1


def test_registry_does_not_call_synthetic_x4_fixed_h1():
    assert bt.STRATEGIES["FVG_CONT"] is bt.sig_fvg_cont_core
    assert bt.STRATEGIES["FVG_CONT"] is not bt.sig_fvg_cont_ext


def test_pine_and_mql_contract_corrections_are_present():
    root = Path(__file__).resolve().parents[2]
    pine = (root / "pinescript/NEXUS_FVG_CONT.pine").read_text(encoding="utf-8")
    trail = (root / "MQL5/Include/NEXUS_v1/NXS_TrailingATR.mqh").read_text(
        encoding="utf-8")

    assert "h3 = high[2]" in pine
    assert "h1v = high" in pine
    assert "f_directional_reaction" in pine
    assert "trailActivate = input.float(1.0" in pine
    assert "NXS_TrailATRForTF" in trail
    assert "NXS_Profile_TF(stratName)" in trail
    assert "actK * atrNow" in trail
    assert "k * atrNow" in trail
