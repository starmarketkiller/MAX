"""Universo congelato e sealing degli holdout LIQ_SWEEP."""
import sys

sys.path.insert(0, "server")
from research_scripts import liq_sweep_potential_audit as audit


def _bar(i):
    return {"time": str(i), "open": 100.0, "high": 101.0,
            "low": 99.0, "close": 100.0}


def test_signal_and_management_candidates_are_frozen():
    assert tuple(audit.SIGNAL_CANDIDATES) == (
        "production_cascade_body070",
        "cascade_body040",
        "cascade_color_reclaim",
        "cascade_wick_quality040",
        "cascade_follow_through_5",
        "pivot_pool_color_reclaim",
        "pivot_pool_follow_through_5",
        "cascade_post_fvg_mid_retrace",
    )
    assert tuple(audit.MANAGEMENT_PROFILES) == (
        "canonical_static", "corrected_live_overlay", "no_ema_static_control",
        "nearer_atr_2r", "wide_atr_2r", "sweep_extreme_2r",
        "sweep_extreme_3r", "canonical_breakeven_1r",
    )


def test_failed_train_keeps_validation_and_test_sealed(monkeypatch):
    candles = [_bar(i) for i in range(240)]
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(audit.bt, "_prep", lambda c: {})
    monkeypatch.setattr(
        audit, "_run", lambda candidate, profile, bar_range, costs=audit.COSTS:
        calls.append(bar_range) or {
            "data_source": "fixture", "trades": 10, "profit_factor": 0.8,
            "expectancy_r": -0.1, "return_pct": -1.0, "max_dd_pct": 2.0,
            "win_rate": 40.0, "trade_list": [],
        })
    monkeypatch.setattr(audit, "_base_funnel", lambda *a: {})
    monkeypatch.setattr(audit, "_profile_gate_funnel", lambda *a: {})
    for candidate in audit.SIGNAL_CANDIDATES.values():
        if candidate.stateful is None:
            continue
        if isinstance(candidate.stateful, audit.PivotSweep):
            monkeypatch.setattr(candidate.stateful, "census", lambda *a: {})
        else:
            monkeypatch.setattr(candidate.stateful, "census", lambda *a: {})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert result["selected_signal_on_train_only"] is None
    assert "validation" not in result
    assert "test" not in result
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_CANDIDATES)
