"""Universo congelato, causalità e sealing degli holdout IFVG."""
import sys

sys.path.insert(0, "server")
from research_scripts import ifvg_potential_audit as audit


def _bar(i, open_, high, low, close):
    return {"time": str(i), "open": open_, "high": high,
            "low": low, "close": close}


def test_signal_and_management_candidates_are_frozen():
    assert tuple(audit.SIGNAL_CANDIDATES) == (
        "production_fixed_age_reaction_choch",
        "fixed_age_reaction_no_choch",
        "fixed_age_close_only",
        "stateful_close_inversion_020",
        "stateful_close_inversion_all_gaps",
        "stateful_fresh_only_close_inversion",
        "stateful_first_retest_close_reclaim",
        "stateful_first_retest_wick_touch",
    )
    assert set(audit.MANAGEMENT_PROFILES) == {
        "canonical_static", "corrected_live_overlay", "no_ema_static_control",
        "nearer_target_2atr", "wider_target_3atr", "structural_2r",
        "structural_3r", "breakeven_1r",
    }


def test_invalidation_bar_cannot_also_be_the_retest():
    candles = [
        _bar(0, 99.0, 100.0, 98.0, 99.0),
        _bar(1, 99.0, 104.0, 98.5, 103.5),
        _bar(2, 102.0, 104.0, 102.0, 103.0),  # bullish FVG [100,102]
        _bar(3, 101.0, 101.5, 98.0, 99.0),   # close-through -> bearish IFVG
        _bar(4, 100.8, 101.2, 99.0, 99.5),   # later close-reclaim retest
    ]
    ind = {"atr": [1.0] * len(candles)}
    model = audit.StatefulIFVG(
        gap_atr=0.2, entry="retest", confirmation="close_reclaim",
        max_retests=2)

    assert model.signal(candles, ind, 3) == 0
    assert model.signal(candles, ind, 4) == -1
    assert model.sltp(candles, ind, 4, -1, 99.5, 1.0)[0] > 102.0


def test_fresh_only_rejects_a_gap_touched_before_inversion():
    candles = [
        _bar(0, 99.0, 100.0, 98.0, 99.0),
        _bar(1, 99.0, 104.0, 98.5, 103.5),
        _bar(2, 102.0, 104.0, 102.0, 103.0),
        _bar(3, 103.0, 103.5, 101.0, 102.5),  # touches, no close-through
        _bar(4, 101.0, 102.0, 98.0, 99.0),   # later invalidation
    ]
    ind = {"atr": [1.0] * len(candles)}
    model = audit.StatefulIFVG(
        gap_atr=0.2, require_untouched=True, entry="immediate")

    assert model.signal(candles, ind, 4) == 0
    assert model.census(candles, ind)["FRESHNESS_BLOCK"] == 1


def test_failed_train_keeps_validation_and_test_sealed(monkeypatch):
    candles = [_bar(i, 100.0, 101.0, 99.0, 100.0) for i in range(240)]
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
        if candidate.stateful is not None:
            monkeypatch.setattr(candidate.stateful, "census", lambda *a: {})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert result["selected_signal_on_train_only"] is None
    assert "validation" not in result
    assert "test" not in result
    assert calls == [audit.RANGES["train"]] * len(audit.SIGNAL_CANDIDATES)
