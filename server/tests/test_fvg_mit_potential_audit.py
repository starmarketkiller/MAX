"""Universo congelato e holdout sealing di FVG_MIT."""
import sys

sys.path.insert(0, "server")
from research_scripts import fvg_mit_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert tuple(audit.SIGNAL_CANDIDATES) == (
        "production_fixed_age_open_snapshot",
        "legacy_same_bar_touch_proxy",
        "stateful_first_touch_body_015",
        "stateful_rejection_close_025",
        "stateful_ce_rejection_025",
        "stateful_displacement_pin_015",
    )
    assert set(audit.MANAGEMENT_PROFILES) == {
        "canonical_static", "corrected_live_overlay", "no_ema_static_control",
        "nearer_target_2atr", "wider_target_3atr", "structural_2r",
        "breakeven_1r",
    }


def test_stateful_zone_cannot_retest_on_its_formation_bar():
    candles = [
        {"time": "0", "open": 99.5, "high": 100.0, "low": 99.0, "close": 99.8},
        {"time": "1", "open": 100.0, "high": 104.0, "low": 99.5, "close": 103.5},
        {"time": "2", "open": 102.5, "high": 105.0, "low": 102.0, "close": 104.0},
        {"time": "3", "open": 102.8, "high": 104.0, "low": 101.0, "close": 103.8},
    ]
    ind = {"atr": [1.0] * len(candles)}
    model = audit.StatefulFVG(
        gap_atr=0.15, rejection="body", depth="touch", max_touches=1)

    assert model.signal(candles, ind, 2) == 0
    assert model.signal(candles, ind, 3) == 1
    assert model.sltp(candles, ind, 3, 1, 104.0, 1.0)[0] < 100.0


def test_failed_train_keeps_validation_and_test_sealed(monkeypatch):
    candles = [{"time": str(i), "open": 100.0, "high": 101.0,
                "low": 99.0, "close": 100.0} for i in range(240)]
    prepared = {"atr": [1.0] * len(candles), "ema200": [100.0] * len(candles)}
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(audit.bt, "_prep", lambda c: prepared)
    monkeypatch.setattr(
        audit, "_run", lambda candidate, profile, bar_range, costs=audit.COSTS,
        entry_mode="next_open": calls.append(bar_range) or {
            "data_source": "fixture", "trades": 10, "profit_factor": 0.8,
            "expectancy_r": -0.1, "return_pct": -1.0, "max_dd_pct": 2.0,
            "win_rate": 40.0, "trade_list": [],
        })
    monkeypatch.setattr(audit, "_base_funnel", lambda *a: {})
    for candidate in audit.SIGNAL_CANDIDATES.values():
        if candidate.stateful is not None:
            monkeypatch.setattr(candidate.stateful, "census", lambda *a: {})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert "validation" not in result
    assert "test" not in result
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_CANDIDATES)
