"""Contratto staged e challenger BOLLINGER."""
import sys

sys.path.insert(0, "server")
from research_scripts import bollinger_potential_audit as audit


def _bars(closes):
    return [{"open": value, "high": value, "low": value, "close": value,
             "time": str(i)} for i, value in enumerate(closes)]


def test_signal_and_management_candidates_are_frozen():
    assert set(audit.SIGNAL_VARIANTS) == {
        "live_reentry_20_2",
        "short_reentry_10_1_9",
        "long_reentry_50_2_1",
        "trend_aligned_reentry_20_2_ema200",
        "outside_continuation_20_2",
        "train_discovered_live_long_only",
    }
    assert set(audit.MANAGEMENT_PROFILES) == {
        "canonical_static", "live_overlay_trail", "middle_band_target_sl1",
        "opposite_band_target_sl1", "historical_generic",
    }


def test_live_signal_matches_true_reentry_with_shift_specific_bands():
    closes = [100.0] * 19 + [80.0, 100.0]
    candles = _bars(closes)
    indicators = {"close": closes}
    challenger = audit._reentry_signal(20, 2.0)
    assert audit.bt.sig_bollinger(candles, indicators, 20) == 1
    assert challenger(candles, indicators, 20) == 1


def test_continuation_variant_is_first_outside_event_not_persistent_state():
    closes = [99.0, 101.0] * 10 + [120.0, 121.0]
    candles = _bars(closes)
    indicators = {"close": closes}
    signal = audit.SIGNAL_VARIANTS["outside_continuation_20_2"]
    assert signal(candles, indicators, 20) == 1
    assert signal(candles, indicators, 21) == 0


def test_middle_band_exit_is_directional_and_uses_reachable_level():
    closes = [99.0, 101.0] * 10
    candles = _bars(closes)
    candles[-1]["high"] = 101.0
    indicators = {"close": closes}
    pos = {"dir": 1, "entry": 95.0}
    assert audit._band_exit("middle")(candles, indicators, 19, pos) == (
        "MIDDLE_BAND", 100.0)


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
    } for i in range(100)]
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
    monkeypatch.setattr(audit, "_signal_census",
                        lambda c: {"classified_bars": 99, "counts": {}})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    expected = [audit.RANGES["train"]] * len(audit.SIGNAL_VARIANTS)
    expected.append(audit.RANGES["train"])
    assert calls == expected
