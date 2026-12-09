import pytest
"""Contratto temporale e protocollo staged di LONDON_BO."""
import sys
from pathlib import Path

sys.path.insert(0, "server")
from research_scripts import london_bo_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "corrected_live_h1", "confirmed_close_first_cross",
        "quality_first_cross", "early_london_quality_first_cross",
        "contracted_asia_quality_first_cross",
        "confirmed_breakout_retest_rejection",
    }
    assert audit.TIMEFRAME == "1h"
    assert "asian_range_structural_2r" in audit.MANAGEMENT_PROFILES


def _fixture():
    candles = [
        {"time": "2026-01-01 06:00", "open": 99.0, "high": 100.0,
         "low": 98.0, "close": 99.5},
        {"time": "2026-01-01 07:00", "open": 100.0, "high": 104.0,
         "low": 99.5, "close": 103.5},
        {"time": "2026-01-01 08:00", "open": 103.0, "high": 105.0,
         "low": 102.5, "close": 104.5},
    ]
    ind = {"atr": [2.0] * 3, "sess": {
        "session": ["ASIAN", "LONDON", "LONDON"],
        "asian_hi": [100.0] * 3, "asian_lo": [98.0] * 3,
        "hour": [6, 7, 8], "date": ["2026-01-01"] * 3,
    }}
    return candles, ind


def test_first_cross_is_one_shot_while_live_state_can_persist():
    candles, ind = _fixture()
    signal = audit._breakout_signal(
        body_atr=0.0, buffer_atr=0.0, min_clv=0.5,
        require_first_cross=True)
    assert signal(candles, ind, 1) == 1
    assert signal(candles, ind, 2) == 0


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_mql_contract_is_h1_half_open_and_disabled_pending_fresh_data():
    root = Path(__file__).resolve().parents[2]
    profiles = (root / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    amd = (root / "MQL5/Include/NEXUS_v1/NXS_AMDModel.mqh").read_text(
        encoding="utf-8")
    assert 'if(name == "LONDON_BO")         return PERIOD_H1;' in profiles
    assert 'if(name == "LONDON_BO")    return false;' in profiles
    assert "if(t < asianStart || t >= asianEnd) continue;" in amd


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": f"2026-01-{1 + i // 24:02d} {i % 24:02d}:00",
        "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
    } for i in range(240)]
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(
        audit, "_run", lambda fn, profile, bar_range, costs=audit.COSTS,
        entry_mode="next_open": calls.append(bar_range) or {
            "data_source": "fixture", "trades": 10, "profit_factor": 0.8,
            "expectancy_r": -0.1, "return_pct": -1.0, "max_dd_pct": 2.0,
            "win_rate": 40.0, "trade_list": [],
        })
    monkeypatch.setattr(audit.ea, "execution_audit", lambda *a, **k: {
        "fresh_theoretical_signals": 10, "fresh_trades_opened": 5,
        "fresh_opportunity_loss_pct": 50.0, "fresh_reasons": {},
    })
    monkeypatch.setattr(audit, "_timeframe_contract_diagnostics", lambda: {})
    monkeypatch.setattr(audit, "_filter_funnel",
                        lambda c: {"classified_bars": 239, "counts": {}})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert calls == [audit.RANGES["train"]] * (len(audit.SIGNAL_VARIANTS) + 1)
