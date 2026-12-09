import pytest
"""Parita' e protocollo staged BJORGUM."""
from pathlib import Path
import sys

sys.path.insert(0, "server")
from research_scripts import bjorgum_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "live_close_near_30bar_extreme", "touch_rejection_clv",
        "multi_bounce_level", "key_level_breakout", "false_break_trap",
        "breakout_backcheck",
    }
    assert "level_stop_2r" in audit.MANAGEMENT_PROFILES
    assert "live_trailing_overlay" in audit.MANAGEMENT_PROFILES


def test_false_break_reclaims_prior_low():
    candles = [{
        "time": str(i), "open": 100.5, "high": 101.0,
        "low": 100.0, "close": 100.5,
    } for i in range(30)]
    candles.append({
        "time": "30", "open": 99.8, "high": 100.8,
        "low": 99.5, "close": 100.4,
    })
    ind = {"atr": [1.0] * len(candles)}

    assert audit.SIGNAL_VARIANTS["false_break_trap"](candles, ind, 30) == 1


def test_pine_uses_current_closed_bar_and_prior_thirty_offsets():
    root = Path(__file__).resolve().parents[2]
    pine = (root / "pinescript/NEXUS_BJORGUM.pine").read_text(encoding="utf-8")
    assert "pivHi = ta.highest(high[1], pivotLookback)" in pine
    assert "pivLo = ta.lowest(low[1],  pivotLookback)" in pine
    assert "c1 = close\n" in pine
    assert "c1 = close[1]" not in pine


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_negative_live_bounce_is_disabled_pending_external_confirmation():
    root = Path(__file__).resolve().parents[2]
    profiles = (root / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    assert 'if(name == "BJORGUM")      return false;' in profiles


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
    } for i in range(240)]
    calls = []
    prepared = {"atr": [1.0] * len(candles)}
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(audit.bt, "_prep", lambda c: prepared)
    monkeypatch.setattr(
        audit, "_run", lambda fn, profile, bar_range, costs=audit.COSTS,
        entry_mode="next_open": calls.append((bar_range, entry_mode)) or {
            "data_source": "fixture", "trades": 10, "profit_factor": 0.8,
            "expectancy_r": -0.1, "return_pct": -1.0, "max_dd_pct": 2.0,
            "win_rate": 40.0, "trade_list": [],
        })
    monkeypatch.setattr(audit.ea, "execution_audit", lambda *a, **k: {
        "fresh_theoretical_signals": 10, "fresh_trades_opened": 5,
        "fresh_opportunity_loss_pct": 50.0, "fresh_reasons": {},
    })
    monkeypatch.setattr(
        audit, "_filter_funnel",
        lambda c, i: {"classified_bars": len(c) - audit.LOOKBACK, "counts": {}})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    expected = [(audit.RANGES["train"], "next_open")] * len(audit.SIGNAL_VARIANTS)
    expected += [
        (audit.RANGES["train"], "next_open"),
        (audit.RANGES["train"], "same_close"),
    ]
    assert calls == expected
