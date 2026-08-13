"""Contratto staged e challenger ADX_RSI."""
import sys

sys.path.insert(0, "server")
from research_scripts import adx_rsi_potential_audit as audit


def _indicator_fixture(n=6):
    return {
        "ema50": [99.0, 99.2, 99.4, 99.6, 99.8, 100.0][:n],
        "adx": [30.0] * n,
        "rsi": [55.0] * n,
        "plus_di": [20.0, 20.0, 20.0, 20.0, 30.0, 30.0][:n],
        "minus_di": [30.0, 30.0, 30.0, 30.0, 20.0, 20.0][:n],
        "close": [100.0] * n,
    }


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "current_adx20_ema50_rsi_ranges",
        "wilder_adx25_ema50_rsi_ranges",
        "dmi_state20_ema50_rsi_ranges",
        "dmi_cross25_ema50_rsi_ranges",
        "adx20_ema50_no_rsi",
        "train_discovered_current_long_only",
    }
    assert "live_profile_full" in audit.MANAGEMENT_PROFILES
    assert "historical_generic" in audit.MANAGEMENT_PROFILES


def test_di_cross_challenger_is_an_event_not_persistent_state():
    ind = _indicator_fixture()
    candles = [{"close": 100.0}] * 6
    signal = audit.SIGNAL_VARIANTS["dmi_cross25_ema50_rsi_ranges"]
    assert signal(candles, ind, 4) == 1
    assert signal(candles, ind, 5) == 0


def test_rsi_ablation_only_removes_the_rsi_gate():
    ind = _indicator_fixture()
    ind["close"][5] = 101.0
    ind["rsi"][5] = 90.0
    candles = [{"close": 100.0}] * 6
    current = audit.SIGNAL_VARIANTS["current_adx20_ema50_rsi_ranges"]
    ablated = audit.SIGNAL_VARIANTS["adx20_ema50_no_rsi"]
    assert current(candles, ind, 5) == 0
    assert ablated(candles, ind, 5) == 1


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
    } for i in range(100)]
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(
        audit, "_run", lambda fn, profile, bar_range, costs=audit.COSTS:
        calls.append(bar_range) or {
            "data_source": "fixture", "trades": 10, "profit_factor": 0.8,
            "expectancy_r": -0.1, "return_pct": -1.0, "max_dd_pct": 2.0,
            "win_rate": 40.0, "trade_list": [],
        })
    monkeypatch.setattr(audit.ea, "execution_audit", lambda *a, **k: {
        "fresh_theoretical_signals": 10, "fresh_trades_opened": 5,
        "fresh_opportunity_loss_pct": 50.0, "fresh_reasons": {},
    })
    monkeypatch.setattr(audit, "_internal_filter_funnel",
                        lambda c: {"mature_bars": 50, "counts": {}})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_VARIANTS)
