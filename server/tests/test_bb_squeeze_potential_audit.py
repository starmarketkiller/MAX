"""Contratto staged e challenger BB_SQUEEZE."""
import sys

sys.path.insert(0, "server")
from research_scripts import bb_squeeze_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "live_exact_150_p20_min5", "exact_150_p20_min3",
        "exact_150_p30_min3", "release_150_p20_min5_window3",
        "deep_release_125_p10_min1_window5",
    }
    assert audit.SIGNAL_VARIANTS["live_exact_150_p20_min5"] is audit.bt.sig_bb_squeeze
    assert "continuation_wide_trail" in audit.MANAGEMENT_PROFILES


def test_release_variant_fires_after_qualified_squeeze_ends():
    closes = [100.0] * 10
    bandwidth = [1.0] * 10
    upper = [105.0] * 10
    lower = [95.0] * 10
    # Con percentile 100 le barre sarebbero sempre squeeze. Rendiamo la barra
    # 7 non-squeeze con soglia zero: la sua width e' sopra tutta la storia.
    bandwidth[7] = 2.0
    closes[7] = 106.0
    signals = audit._release_from_bands(
        closes, bandwidth, upper, lower, lookback=3,
        percentile_max=0.0, min_squeeze_bars=2, release_window=2)
    assert signals[7] == 1


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
    } for i in range(200)]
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
    monkeypatch.setattr(audit, "_exact_funnel",
                        lambda c: {"classified_bars": 200, "counts": {}})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert calls == [audit.RANGES["train"]] * (len(audit.SIGNAL_VARIANTS) + 1)
