import pytest
"""Protocollo staged e challenger SAR."""
from pathlib import Path
import sys

sys.path.insert(0, "server")
from research_scripts import sar_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "live_state_ema_002_020", "official_flip_002_020",
        "flip_with_live_ema", "state_ema_adx25",
        "slow_state_ema_001_010", "fast_state_ema_004_040",
    }
    assert "stop_and_reverse" in audit.MANAGEMENT_PROFILES
    assert "live_full_overlay" in audit.MANAGEMENT_PROFILES


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_negative_live_form_is_disabled_pending_longer_validation():
    root = Path(__file__).resolve().parents[2]
    profiles = (root / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    assert 'if(name == "SAR")          return false;' in profiles


def test_flip_emits_only_when_sar_changes_side(monkeypatch):
    candles = [
        {"close": 100.0}, {"close": 100.0}, {"close": 101.0},
    ] + [{"close": 101.0}] * 19
    candles = candles[:22]
    ind = {
        "ema9": [100.0] * 22, "ema21": [99.0] * 22,
        "adx": [30.0] * 22,
    }
    values = [101.0] * 21 + [99.0]
    monkeypatch.setattr(
        audit.bt, "psar_series", lambda *a, **k: (values, [0] * 22))
    signal = audit._sar_signal(mode="flip", ema_alignment=False)

    assert signal(candles, ind, 21) == 1
    ind.clear()
    values[20] = 99.0
    assert signal(candles, ind, 21) == 0


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
    } for i in range(240)]
    calls = []
    prepared = {
        "psar": [99.0] * len(candles),
        "ema9": [100.0] * len(candles),
        "ema21": [99.0] * len(candles),
    }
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
        lambda c, i: {"classified_bars": len(c) - 1, "counts": {}})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    expected = [(audit.RANGES["train"], "next_open")] * len(audit.SIGNAL_VARIANTS)
    expected += [
        (audit.RANGES["train"], "next_open"),
        (audit.RANGES["train"], "same_close"),
    ]
    assert calls == expected
