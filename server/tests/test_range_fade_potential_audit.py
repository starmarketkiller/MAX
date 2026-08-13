"""Protocollo staged e challenger del vero RANGE_FADE."""
import sys

sys.path.insert(0, "server")
from research_scripts import range_fade_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "live_persistent_range", "relaxed_adx60_drift50",
        "strict_adx80_drift25_touches3", "chop61_8_instead_of_adx",
        "live_with_rsi_extreme", "live_with_clv_rejection",
    }
    assert "canonical_structural" in audit.MANAGEMENT_PROFILES
    assert "live_full_overlay" in audit.MANAGEMENT_PROFILES


def test_choppiness_is_high_for_repeated_sideways_travel():
    candles = []
    for i in range(30):
        close = 99.0 if i % 2 else 101.0
        candles.append({
            "time": str(i), "open": 100.0, "high": 102.0,
            "low": 98.0, "close": close,
        })
    values = audit._choppiness_series(candles, 14)
    assert values[-1] > 61.8


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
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
    monkeypatch.setattr(audit.bt, "_prep", lambda c: {
        "range_fade_rejection": ["ADX_PERSISTENCE"] * len(c),
    })
    monkeypatch.setattr(audit, "_post_train_gate_diagnostic",
                        lambda candles, ind: {"rows": []})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_VARIANTS)
