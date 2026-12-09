import pytest
"""Parita' della macchina a stati RANGE_FADE con il contratto MQL."""
import sys
from pathlib import Path

sys.path.insert(0, "server")
import backtest as bt


def _range_fixture():
    candles = []
    for i in range(41):
        high = 102.0 if i % 4 == 0 else 101.5
        low = 98.0 if i % 4 == 2 else 98.5
        close = 101.0 if i % 2 == 0 else 99.0
        candles.append({
            "time": f"2026-01-{1 + i:02d} 00:00", "open": 100.0,
            "high": high, "low": low, "close": close,
        })
    candles.append({
        "time": "2026-02-11 00:00", "open": 98.5,
        "high": 99.5, "low": 98.0, "close": 99.2,
    })
    return candles


def test_range_fade_is_not_bollinger_alias_and_emits_edge_rejection():
    candles = _range_fixture()
    adx = [10.0] * len(candles)
    atr = [1.0] * len(candles)
    signal, hi, lo, mid, reason = bt.range_fade_series(candles, adx, atr)

    assert bt.STRATEGIES["RANGE_FADE"] is bt.sig_range_fade
    assert bt.STRATEGIES["RANGE_FADE"] is not bt.sig_bollinger
    assert signal[-1] == 1
    assert (hi[-1], lo[-1], mid[-1], reason[-1]) == (
        102.0, 98.0, 100.0, "RAW_BUY")


def test_range_fade_structural_stop_and_midpoint_target():
    candles = _range_fixture()
    adx = [10.0] * len(candles)
    atr = [1.0] * len(candles)
    signal, hi, lo, mid, reason = bt.range_fade_series(candles, adx, atr)
    ind = {"range_fade_hi": hi, "range_fade_lo": lo, "range_fade_mid": mid}

    sl, tp = bt._range_fade_sl_tp(
        candles, ind, len(candles) - 1, signal[-1], entry=99.3, atr=1.0)

    assert sl == 97.6
    assert tp == 100.0


def test_accepted_breakout_invalidates_range_before_entry():
    candles = _range_fixture()
    candles[-1].update({"open": 102.5, "high": 103.5, "low": 102.4, "close": 103.2})
    signal, _, _, _, reason = bt.range_fade_series(
        candles, [10.0] * len(candles), [1.0] * len(candles))

    assert signal[-1] == 0
    assert reason[-1] == "ACCEPTED_BREAKOUT"


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_range_fade_is_disabled_pending_a_new_preregistered_form():
    root = Path(__file__).resolve().parents[2]
    profiles = (root / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    assert 'if(name == "RANGE_FADE")   return false;' in profiles
