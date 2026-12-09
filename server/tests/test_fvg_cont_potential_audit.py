"""Protocollo staged e universo congelato di FVG_CONT."""
import sys

sys.path.insert(0, "server")
from research_scripts import fvg_cont_potential_audit as audit


def test_signal_and_management_candidates_are_frozen():
    assert audit.SIGNAL_VARIANT_NAMES == (
        "reproducible_core_reaction",
        "legacy_ema50_reaction",
        "same_h4_structure_reaction",
        "fixed_d1_structure_reaction",
        "min_gap_0_10atr_reaction",
        "middle_displacement_0_50atr_reaction",
    )
    assert set(audit.MANAGEMENT_PROFILES) == {
        "canonical_profile_static", "naked_static_control",
        "corrected_live_overlay", "balanced_static",
        "nearer_target_static", "breakeven_1r",
    }


def test_fixed_context_alignment_never_uses_current_external_bar():
    context = [
        {"time": f"2026-01-{i + 1:02d} 00:00", "open": 100.0,
         "high": 101.0 + i, "low": 99.0 + i, "close": 100.5 + i}
        for i in range(10)
    ]
    signal = audit._fixed_context_signal(context)
    assert callable(signal)
    assert "availability" in signal.__dict__
    times = [audit._dt(bar["time"]) for bar in context]
    # All'apertura del 3 gennaio e tra il 3 e il 4, l'ultima D1 chiusa e'
    # sempre quella del 2 gennaio (indice 1), mai la D1 del 3 in formazione.
    assert audit._last_closed_context_index(
        times, audit._dt("2026-01-03 00:00")) == 1
    assert audit._last_closed_context_index(
        times, audit._dt("2026-01-03 12:00")) == 1


def test_no_train_winner_keeps_holdouts_sealed(monkeypatch):
    candles = [{
        "time": f"2026-01-{1 + i // 24:02d} {i % 24:02d}:00",
        "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
    } for i in range(240)]
    prepared = {
        "atr": [1.0] * len(candles),
        "ema50": [100.0] * len(candles),
        "ema200": [100.0] * len(candles),
        "choch_int": ([0] * len(candles), [False] * len(candles),
                      [False] * len(candles)),
        "choch_ext": ([0] * len(candles), [False] * len(candles),
                      [False] * len(candles)),
    }
    calls = []
    monkeypatch.setattr(audit.bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    monkeypatch.setattr(audit.bt, "_prep", lambda c: prepared)
    monkeypatch.setattr(
        audit, "_run", lambda fn, profile, bar_range, costs=audit.COSTS,
        entry_mode="next_open": calls.append((bar_range, entry_mode)) or {
            "data_source": "fixture", "trades": 10, "profit_factor": 0.8,
            "expectancy_r": -0.1, "return_pct": -1.0, "max_dd_pct": 2.0,
            "win_rate": 40.0, "trade_list": [],
        })
    monkeypatch.setattr(audit.ea, "execution_audit", lambda *a, **k: {
        "fresh_theoretical_signals": 10, "fresh_trades_opened": 5,
        "fresh_opportunity_loss_pct": 50.0, "fresh_reasons": {},
    })
    monkeypatch.setattr(audit, "_filter_funnel", lambda *a, **k: {})

    result = audit.run_audit()

    assert result["verdict"] == "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
    assert result["selected_signal_on_train_only"] is None
    assert "validation" not in result
    assert "test" not in result
    assert calls[:len(audit.SIGNAL_VARIANT_NAMES)] == [
        (audit.RANGES["train"], "next_open")
    ] * len(audit.SIGNAL_VARIANT_NAMES)
