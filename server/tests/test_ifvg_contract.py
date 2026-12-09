import pytest
"""Parità temporale del base IFVG e separazione dal percorso NXR."""
from pathlib import Path
import sys

sys.path.insert(0, "server")
import backtest as bt


ROOT = Path(__file__).resolve().parents[2]


def _bar(open_, high, low, close):
    return {"time": "2026-01-01 00:00", "open": open_, "high": high,
            "low": low, "close": close}


def test_python_maps_mql_shifts_to_closed_signal_bar():
    candles = [
        _bar(99.0, 100.0, 98.0, 99.0),
        _bar(99.0, 100.0, 98.0, 99.0),       # MQL shift4
        _bar(100.0, 104.0, 99.0, 103.0),
        _bar(102.0, 104.0, 102.0, 103.0),    # MQL shift2
        _bar(101.0, 103.0, 98.0, 99.0),      # MQL shift1
    ]
    n = len(candles)
    ind = {
        "atr": [1.0] * n,
        "choch_int": ([0] * n, [False] * n,
                      [False, False, False, False, True]),
    }

    assert bt.sig_ifvg(candles, ind, 4) == -1
    assert bt._ifvg_sl_tp(candles, ind, 4, -1, 99.0, 1.0) == (102.5, 96.6)


def test_pine_uses_current_one_three_and_next_open_relative_target():
    pine = (ROOT / "pinescript/NEXUS_IFVG.pine").read_text(encoding="utf-8")
    assert "\nc1 = close\n" in pine
    assert "\nh2 = high[1]\n" in pine
    assert "\nh4 = high[3]\n" in pine
    assert "\nc1 = close[1]\n" not in pine
    assert "profit=tpAtrMult * pendingAtr / syminfo.mintick" in pine
    assert "useLiveTrail = input.bool(true" in pine


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_nxr_path_is_distinct_and_failed_base_is_disabled():
    pack = (ROOT / "MQL5/Include/NEXUS_v1/NXS_ReusePerformancePack.mqh").read_text(
        encoding="utf-8")
    profiles = (ROOT / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    inputs = (ROOT / "MQL5/Include/NEXUS_v1/NXS_Inputs.mqh").read_text(
        encoding="utf-8")
    assert "if(!InpNXR_Enable) return NXS_Strat_IFVG_Reversal();" in pack
    assert "InpNXR_TriggerTF              = PERIOD_M15" in pack
    assert 'if(name == "IFVG")         return false;' in profiles
    assert "InpStrat_IFVG           = false;" in inputs
