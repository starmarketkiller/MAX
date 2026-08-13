import sys

sys.path.insert(0, "server")
from research_scripts import rsi_div_potential_audit as audit


def test_variants_include_live_and_confirmed_pivots():
    assert "current_fixed_lag7_40_60" in audit.SIGNAL_VARIANTS
    assert "price_pivot_2_2_40_60" in audit.SIGNAL_VARIANTS
    assert "rsi_pivot_2_2_40_60" in audit.SIGNAL_VARIANTS
    assert audit.TIMEFRAMES == ("1h", "4h")


def test_pivot_is_confirmed_without_lookahead_at_entry():
    values = [3.0, 2.0, 1.0, 2.0, 3.0]
    assert audit._is_pivot(values, 2, 2, 2, True)
    assert not audit._is_pivot(values, 1, 2, 2, True)


def test_price_pivot_builder_ignores_rsi_warmup_pivots():
    candles = []
    for i in range(36):
        close = 100.0 + (i % 6)
        candles.append({"time": str(i), "open": close - 0.2,
                        "high": close + 1.0, "low": close - 1.0,
                        "close": close})
    signal = audit._pivot_divergence_signal(2, 2, "price")
    assert all(signal(candles, {}, i) in (-1, 0, 1)
               for i in range(len(candles)))


def test_no_winner_keeps_management_and_holdouts_sealed(monkeypatch):
    candles = [{"time": f"2026-01-{i + 1:02d}", "open": 100.0,
                "high": 101.0, "low": 99.0, "close": 100.0}
               for i in range(24)]
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(audit, "_run", lambda tf, fn, profile, bar_range, costs=audit.COSTS:
                        calls.append(bar_range) or {
                            "data_source": "fixture", "trades": 10,
                            "profit_factor": 0.8, "expectancy_r": -0.1,
                            "return_pct": -1.0, "max_dd_pct": 2.0,
                            "win_rate": 40.0, "trade_list": [],
                        })
    monkeypatch.setattr(audit.ea, "execution_audit", lambda *a, **k: {
        "fresh_theoretical_signals": 5, "fresh_trades_opened": 3,
        "fresh_opportunity_loss_pct": 40.0, "fresh_reasons": {},
    })
    result = audit.run_audit()
    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert calls == [audit.RANGES["train"]] * (
        len(audit.TIMEFRAMES) * len(audit.SIGNAL_VARIANTS))
