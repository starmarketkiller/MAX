import pytest
"""Protocollo staged e universo congelato di ORDER_BLOCK."""
import sys
from pathlib import Path

sys.path.insert(0, "server")
from research_scripts import order_block_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "core_body_zone_color", "strict_displacement_1_5atr",
        "full_range_zone", "midpoint_retest", "pin_clv_rejection",
        "fvg_confluence",
    }
    assert set(audit.MANAGEMENT_PROFILES) == {
        "canonical_core_static", "profile_local_ema200",
        "live_overlay_proxy", "balanced_static", "tight_static",
        "breakeven_1r",
    }


def test_diagnostics_expose_zone_lifecycle_blockers():
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.1,
    } for i in range(40)]
    candles[26] = {
        "time": "26", "open": 100.5, "high": 100.7,
        "low": 99.8, "close": 100.0,
    }
    candles[27] = {
        "time": "27", "open": 100.0, "high": 103.2,
        "low": 99.8, "close": 103.0,
    }
    candles[30] = {
        "time": "30", "open": 100.2, "high": 101.0,
        "low": 99.9, "close": 100.7,
    }
    candles[31] = {
        "time": "31", "open": 100.6, "high": 100.6,
        "low": 99.9, "close": 100.1,
    }

    signals, diagnostics = audit.bt._ob_series(
        candles, [1.0] * len(candles), return_diagnostics=True)

    assert signals[31] == 1
    assert diagnostics["zone_activations"] >= 1
    assert diagnostics["zone_touches"] >= 1
    assert diagnostics["signals"] >= 1


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_failed_live_core_is_disabled_before_any_risk_sweep():
    root = Path(__file__).resolve().parents[2]
    profiles = (root / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    assert 'if(name == "ORDER_BLOCK")  return false;' in profiles


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
    } for i in range(240)]
    prepared = {"atr": [1.0] * len(candles)}
    calls = []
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
    monkeypatch.setattr(audit, "_filter_funnel", lambda c, i: {})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert result["selected_signal_on_train_only"] is None
    assert "validation" not in result
    assert "test" not in result
    expected = [(audit.RANGES["train"], "next_open")] * len(audit.SIGNAL_VARIANTS)
    expected += [
        (audit.RANGES["train"], "next_open"),
        (audit.RANGES["train"], "same_close"),
    ]
    assert calls == expected
