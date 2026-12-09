"""Contratto staged e parita' BREAKOUT_ACC."""
import sys

sys.path.insert(0, "server")
from research_scripts import breakout_acc_potential_audit as audit


def _candles(n=80):
    return [{
        "time": str(i), "open": 100.0, "high": 101.0,
        "low": 99.0, "close": 100.0,
    } for i in range(n)]


def test_signal_challengers_are_frozen_before_holdouts():
    assert set(audit.SIGNAL_VARIANTS) == {
        "current_acceptance20_two_closes", "donchian20_one_close",
        "donchian55_one_close", "acceptance55_two_closes",
    }
    assert "live_ema200_trailing" in audit.MANAGEMENT_PROFILES
    assert "turtle_system2_exit20" in audit.MANAGEMENT_PROFILES


def test_one_close_challenger_does_not_silently_change_live_acceptance():
    candles = _candles(24)
    candles[22]["close"] = 100.5
    candles[23].update({"open": 101.0, "high": 103.0,
                        "low": 100.5, "close": 102.0})
    one_close = audit.SIGNAL_VARIANTS["donchian20_one_close"]
    assert one_close(candles, {}, 23) == 1
    assert audit.bt.sig_breakout_acc(candles, {}, 23) == 0


def test_two_close_range_matches_mql5_shifts_3_through_22():
    candles = _candles(24)
    # Python i=23: c1/c2 sono 23/22; il range MQL5 3..22 e' Python 21..2.
    candles[1]["high"] = 1000.0  # shift 23: deve essere escluso
    candles[2]["high"] = 101.0   # shift 22: deve essere incluso
    candles[22]["close"] = 102.0
    candles[23]["close"] = 102.5
    assert audit.bt.sig_breakout_acc(candles, {}, 23) == 1

    candles[2]["high"] = 103.0
    assert audit.bt.sig_breakout_acc(candles, {}, 23) == 0


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = _candles(100)
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(
        audit, "_run",
        lambda fn, profile, bar_range, costs=audit.COSTS, entry_mode="next_open":
        calls.append((bar_range, entry_mode)) or {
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
    assert all(bar_range == audit.RANGES["train"] for bar_range, _ in calls)
    assert len(calls) == len(audit.SIGNAL_VARIANTS) + 1  # timing sensitivity


def test_positive_but_small_test_sample_is_not_promoted():
    test = {"trades": 14, "profit_factor": 4.0, "expectancy_r": 1.0}
    stress = {"profit_factor": 3.0}
    assert audit._test_failures(test, stress) == ["insufficient_test_sample"]
