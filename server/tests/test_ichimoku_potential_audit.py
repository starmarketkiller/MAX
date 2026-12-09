"""Contratto staged e challenger ICHIMOKU."""
import sys

sys.path.insert(0, "server")
from research_scripts import ichimoku_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "live_kumo_break_tenkan_kijun", "kumo_break_only",
        "kumo_break_cloud_color", "tenkan_kijun_cross_outside_cloud",
        "tradingview_full_rating_state_event", "live_kumo_break_long_only",
    }
    assert "kijun_exit_sl1" in audit.MANAGEMENT_PROFILES


def test_cloud_color_confirmation_rejects_wrong_color(monkeypatch):
    levels = {
        "tenkan": 110.0, "kijun": 105.0, "tenkan_prev": 104.0,
        "kijun_prev": 105.0, "span_a": 99.0, "span_b": 100.0,
        "span_a_prev": 99.0, "span_b_prev": 100.0,
        "top": 100.0, "bottom": 99.0, "top_prev": 100.0,
        "bottom_prev": 99.0,
    }
    monkeypatch.setattr(audit, "_levels", lambda candles, i: levels)
    candles = [{"close": 100.0}, {"close": 101.0}]
    assert audit._ichimoku_signal("cloud_break")(candles, {}, 1) == 1
    assert audit._ichimoku_signal("cloud_color")(candles, {}, 1) == 0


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
    monkeypatch.setattr(audit, "_filter_funnel",
                        lambda c: {"classified_bars": 199, "counts": {}})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_VARIANTS)
