import sys

sys.path.insert(0, "server")
from research_scripts import ema_pullback_potential_audit as audit


def test_audit_has_frozen_signal_and_management_candidates():
    assert set(audit.SIGNAL_VARIANTS) == {
        "current_raw_20_50", "current_live_20_50_ema200_gate",
        "longer_40_100_ema200_gate", "source_50_200_rejection",
    }
    assert "canonical_no_overlay" in audit.MANAGEMENT_PROFILES
    assert "live_trailing_overlay" in audit.MANAGEMENT_PROFILES
    assert "ema50_close_exit" in audit.MANAGEMENT_PROFILES


def test_no_train_winner_keeps_both_holdouts_sealed(monkeypatch):
    candles = [{
        "time": f"2026-01-{i + 1:02d}", "open": 100.0,
        "high": 101.0, "low": 99.0, "close": 100.0,
    } for i in range(24)]
    calls = []

    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(audit, "_run", lambda fn, profile, bar_range, costs=audit.COSTS:
                        calls.append(bar_range) or {
                            "data_source": "fixture", "trades": 10,
                            "profit_factor": 0.8, "expectancy_r": -0.1,
                            "return_pct": -1.0, "max_dd_pct": 2.0,
                            "win_rate": 40.0, "trade_list": [],
                        })
    monkeypatch.setattr(audit.ea, "execution_audit", lambda *a, **k: {
        "fresh_theoretical_signals": 10, "fresh_trades_opened": 5,
        "fresh_opportunity_loss_pct": 50.0, "fresh_reasons": {},
    })

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_VARIANTS)


def test_gold_sources_are_primary_research_links():
    assert audit.SOURCES["gold_intraday_ma_study"].startswith("https://doi.org/")
    assert "6650958" in audit.SOURCES["gold_vwap_ema_preprint"]
