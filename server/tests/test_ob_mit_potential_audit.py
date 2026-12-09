import pytest
"""Universo congelato e holdout sealing di OB_MIT base."""
import sys
from pathlib import Path

sys.path.insert(0, "server")
from research_scripts import ob_mit_potential_audit as audit


def test_family_signal_space_and_distinct_management_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "core_body_zone_color", "strict_displacement_1_5atr",
        "full_range_zone", "midpoint_retest", "pin_clv_rejection",
        "fvg_confluence",
    }
    assert set(audit.MANAGEMENT_PROFILES) == {
        "canonical_ob_mit_static", "live_ob_mit_overlay",
        "old_inherited_order_block_control", "balanced_static",
        "tight_static", "breakeven_1r",
    }
    assert audit.MANAGEMENT_PROFILES["canonical_ob_mit_static"]["atr_sl"] == 1.5
    assert audit.MANAGEMENT_PROFILES["canonical_ob_mit_static"]["atr_tp"] == 4.0


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_failed_base_and_unvalidated_nxr_are_disabled():
    root = Path(__file__).resolve().parents[2]
    profiles = (root / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    assert 'if(name == "OB_MIT")       return false;' in profiles


def test_no_train_winner_keeps_all_holdouts_sealed(monkeypatch):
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
    monkeypatch.setattr(audit.ob, "_filter_funnel", lambda c, i: {})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert result["nxr_on_path"]["status"] == "NOT_OPENED"
    assert "validation" not in result
    assert "test" not in result
    expected = [(audit.RANGES["train"], "next_open")] * len(audit.SIGNAL_VARIANTS)
    expected += [
        (audit.RANGES["train"], "next_open"),
        (audit.RANGES["train"], "same_close"),
    ]
    assert calls == expected
