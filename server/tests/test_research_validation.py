"""Regression test per i difetti trovati nella revisione del 05/08."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "server", "research_scripts"))

import backtest as bt  # noqa: E402
import execution_audit as ea  # noqa: E402
import find_all_configs as fac  # noqa: E402


def test_execution_audit_subcategories_do_not_double_count_signals():
    counts = {
        "TRADE_OPENED": 70,
        "ALREADY_IN_POSITION": 30,
        "ALREADY_IN_POSITION_SAME_DIR": 20,
        "ALREADY_IN_POSITION_OPPOSITE_DIR": 10,
    }
    total, opened, loss = ea._opportunity_loss(counts)
    assert total == 100
    assert opened == 70
    assert loss == 30.0


def test_execution_audit_primary_filters_each_count_once():
    counts = {
        "TRADE_OPENED": 50,
        "ALREADY_IN_POSITION": 10,
        "ALREADY_IN_POSITION_SAME_DIR": 6,
        "ALREADY_IN_POSITION_OPPOSITE_DIR": 4,
        "COOLDOWN": 5,
        "HTF_FILTER": 5,
    }
    assert ea._unique_signal_total(counts) == 70


def test_parameter_selection_never_reads_validation_or_test(monkeypatch):
    calls = []

    def fake_run_backtest(**kwargs):
        calls.append(dict(kwargs))
        # Crea un solo vincitore sul train, poi lascia passare i due holdout.
        pf = 1.30 if kwargs.get("allow_flip") else 1.20
        return {"profit_factor": pf, "trades": 30}

    monkeypatch.setattr(fac.bt, "run_backtest", fake_run_backtest)
    result = fac.process("ADX_RSI", "1d")

    assert result["verdict"] == "PASS"
    validation_indexes = [i for i, call in enumerate(calls)
                          if call.get("bar_range") == fac.VALIDATION_RANGE]
    test_indexes = [i for i, call in enumerate(calls)
                    if call.get("bar_range") == fac.TEST_RANGE]
    assert len(validation_indexes) == 1
    assert len(test_indexes) == 2  # costi standard + stress, dopo validation
    assert max(i for i, call in enumerate(calls)
               if call.get("bar_range") == fac.TRAIN_RANGE) < validation_indexes[0]
    assert validation_indexes[0] < min(test_indexes)
    assert all(call.get("bar_range") in {
        fac.TRAIN_RANGE, fac.VALIDATION_RANGE, fac.TEST_RANGE
    } for call in calls)


def test_failed_validation_never_opens_test_holdout(monkeypatch):
    calls = []

    def fake_run_backtest(**kwargs):
        calls.append(dict(kwargs))
        if kwargs.get("bar_range") == fac.VALIDATION_RANGE:
            return {"profit_factor": 0.8, "trades": 30}
        pf = 1.30 if kwargs.get("allow_flip") else 1.20
        return {"profit_factor": pf, "trades": 30}

    monkeypatch.setattr(fac.bt, "run_backtest", fake_run_backtest)
    result = fac.process("ADX_RSI", "1d")
    assert result["verdict"] == "FAIL"
    assert not any(call.get("bar_range") == fac.TEST_RANGE for call in calls)


def test_unprofitable_train_never_opens_holdouts(monkeypatch):
    calls = []

    def fake_run_backtest(**kwargs):
        calls.append(dict(kwargs))
        # La leva vince rispetto alla baseline, ma resta sotto PF 1.
        pf = 0.95 if kwargs.get("allow_flip") else 0.80
        return {"profit_factor": pf, "trades": 30}

    monkeypatch.setattr(fac.bt, "run_backtest", fake_run_backtest)
    result = fac.process("ADX_RSI", "1d")
    assert result["verdict"] == "FAIL"
    assert "PF train sotto 1.0" in result["reason"]
    assert not any(call.get("bar_range") in {
        fac.VALIDATION_RANGE, fac.TEST_RANGE
    } for call in calls)


def _candles(n=12):
    return [{
        "time": f"2026-01-{i + 1:02d} 00:00",
        "open": 100.0,
        "high": 100.2,
        "low": 99.8,
        "close": 100.0,
    } for i in range(n)]


# MASTER-UNIFICATION-01: dal candidato `_prep(candles, intraday_ref=None, snr_ref=None, timeframe=None)` riceve
# argomenti nominali (sessione intraday e livelli MALAYSIAN_SNR). Gli stub dei test che passano da run_backtest
# accettano quindi **_kw: adeguamento al contratto esteso, non una riduzione della verifica.

def test_flip_closes_and_reopens_on_opposite_signal(monkeypatch):
    candles = _candles()
    signals = {2: 1, 3: -1}

    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c, **_kw: {
        "atr": [1.0] * len(c),
        "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI",
                        lambda c, ind, i: signals.get(i, 0))

    result = bt.run_backtest(strategy="ADX_RSI", allow_flip=True,
                             atr_sl=10.0, atr_tp=10.0, max_hold=50)
    assert result["trades"] == 1
    assert result["trade_list"][0]["reason"] == "FLIP"
    assert result["trade_list"][0]["side"] == "BUY"


def test_fresh_same_direction_signal_adds_one_reduced_risk_leg(monkeypatch):
    candles = _candles()
    signals = {2: 1, 4: 1}
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI", lambda c, ind, i: signals.get(i, 0))

    result = bt.run_backtest(
        strategy="ADX_RSI", signal_pyramid_max_legs=1,
        signal_pyramid_risk_mult=0.5, atr_sl=10.0, atr_tp=10.0, max_hold=4)
    assert result["trade_list"][0]["legs"] == 2


def test_persistent_same_direction_condition_does_not_stack_each_bar(monkeypatch):
    candles = _candles()
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI", lambda c, ind, i: 1 if 2 <= i <= 6 else 0)

    result = bt.run_backtest(
        strategy="ADX_RSI", signal_pyramid_max_legs=1,
        atr_sl=10.0, atr_tp=10.0, max_hold=4)
    assert result["trade_list"][0]["legs"] == 1


def test_trailing_activation_gate_matches_live_overlay_semantics(monkeypatch):
    candles = _candles()
    candles[2].update({"high": 100.1, "low": 99.9, "close": 100.0})
    candles[3].update({"high": 100.6, "low": 99.4, "close": 100.5})
    candles[4].update({"high": 100.6, "low": 100.4, "close": 100.5})
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c, **_kw: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI",
                        lambda c, ind, i: 1 if i == 2 else 0)

    immediate = bt.run_backtest(
        strategy="ADX_RSI", atr_sl=5.0, atr_tp=10.0,
        trailing_atr=1.0, max_hold=2)
    gated = bt.run_backtest(
        strategy="ADX_RSI", atr_sl=5.0, atr_tp=10.0,
        trailing_atr=1.0, trailing_activate_atr=1.0, max_hold=2)

    assert immediate["trade_list"][0]["reason"] == "SL"
    assert gated["trade_list"][0]["reason"] == "TIME"


def test_next_open_entry_uses_executable_price_and_manages_entry_bar(monkeypatch):
    candles = _candles()
    candles[2].update({"open": 100.0, "high": 100.2,
                       "low": 99.8, "close": 100.0})
    candles[3].update({"open": 105.0, "high": 105.5,
                       "low": 103.5, "close": 104.5})
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c, **_kw: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI",
                        lambda c, ind, i: 1 if i == 2 else 0)

    legacy = bt.run_backtest(
        strategy="ADX_RSI", atr_sl=1.0, atr_tp=10.0, max_hold=5)
    executable = bt.run_backtest(
        strategy="ADX_RSI", atr_sl=1.0, atr_tp=10.0, max_hold=5,
        entry_mode="next_open")

    assert legacy["trade_list"][0]["openPrice"] == 100.0
    assert executable["trade_list"][0]["openPrice"] == 105.0
    assert executable["trade_list"][0]["openTime"] == candles[3]["time"]
    assert executable["trade_list"][0]["reason"] == "SL"


def test_unknown_entry_mode_is_rejected_before_simulation():
    with pytest.raises(ValueError, match="entry_mode"):
        bt.run_backtest(entry_mode="impossible")


def test_research_sltp_override_controls_strategy_exit(monkeypatch):
    candles = _candles()
    candles[2].update({"open": 100.0, "high": 100.1, "low": 99.9, "close": 100.0})
    candles[3].update({"open": 100.0, "high": 101.2, "low": 99.9, "close": 101.0})
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI", lambda c, ind, i: 1 if i == 2 else 0)

    result = bt.run_backtest(
        strategy="ADX_RSI", atr_sl=5.0, atr_tp=10.0, max_hold=5,
        sltp_overrides={"ADX_RSI": lambda c, ind, i, d, entry, atr:
                        (entry - 5.0, entry + 1.0)})

    assert result["trade_list"][0]["reason"] == "TP"


def test_sltp_override_rejects_strategy_outside_active_set(monkeypatch):
    candles = _candles()
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    try:
        bt.run_backtest(
            strategy="ADX_RSI",
            sltp_overrides={"MACD": lambda *args: None})
    except ValueError as exc:
        assert "SL/TP override fuori dallo strategy set" in str(exc)
    else:
        raise AssertionError("override estraneo non rifiutato")


def test_position_exit_override_closes_at_declared_level(monkeypatch):
    candles = _candles()
    candles[2].update({"high": 100.1, "low": 99.9, "close": 100.0})
    candles[3].update({"high": 101.0, "low": 98.5, "close": 99.0})
    monkeypatch.setattr(bt, "_fetch_real", lambda *args, **kwargs: (candles, "fixture"))
    monkeypatch.setattr(bt, "_prep", lambda c: {
        "atr": [1.0] * len(c), "sess": {"session": ["NY"] * len(c)},
    })
    monkeypatch.setitem(bt.STRATEGIES, "ADX_RSI", lambda c, ind, i: 1 if i == 2 else 0)

    result = bt.run_backtest(
        strategy="ADX_RSI", atr_sl=10.0, atr_tp=10.0, max_hold=5,
        position_exit_overrides={
            "ADX_RSI": lambda c, ind, i, pos:
            ("CHANNEL_EXIT", 99.0) if i == 3 else None})

    trade = result["trade_list"][0]
    assert trade["reason"] == "CHANNEL_EXIT"
    assert trade["closePrice"] == 99.0


def test_content_addressed_indicator_prep_is_reused(monkeypatch):
    candles = _candles(20)
    calls = []
    bt._PREP_CACHE.clear()
    monkeypatch.setattr(bt, "_prep", lambda c: calls.append(c) or {"close": []})

    first = bt._prep_for_run(candles, "snapshot:abc123", "4h", (0.0, 0.6))
    second = bt._prep_for_run(list(candles), "snapshot:abc123", "4h", (0.0, 0.6))

    assert first is second
    assert len(calls) == 1


def test_unidentified_fixture_indicator_prep_is_never_cached(monkeypatch):
    candles = _candles(20)
    calls = []
    bt._PREP_CACHE.clear()
    monkeypatch.setattr(bt, "_prep", lambda c: calls.append(c) or {"close": []})

    bt._prep_for_run(candles, "fixture", "4h", None)
    bt._prep_for_run(candles, "fixture", "4h", None)

    assert len(calls) == 2


def test_ema_pullback_impulse_window_matches_mql5_shifts_2_through_12():
    candles = _candles(24)
    ema20 = [100.0 + 0.1 * i for i in range(len(candles))]
    ema50 = [90.0] * len(candles)
    atr = [1.0] * len(candles)
    signal_i = 18

    for i, bar in enumerate(candles):
        bar.update({
            "open": ema20[i] + 0.05,
            "close": ema20[i] + 0.10,
            "low": ema20[i] - 0.05,
            "high": ema20[i] + 0.50,
        })
    candles[signal_i].update({
        "open": ema20[signal_i] - 0.05,
        "close": ema20[signal_i] + 0.10,
        "low": ema20[signal_i] - 0.05,
        "high": ema20[signal_i] + 0.20,
    })
    ind = {"ema20": ema20, "ema50": ema50, "atr": atr}

    # Shift 1 e' escluso dal contratto live: e' la barra immediatamente
    # precedente alla rejection, non la finestra impulso MQL5 2..12.
    candles[signal_i - 1]["high"] = ema20[signal_i - 1] + 2.0
    assert bt.sig_ema_pullback(candles, ind, signal_i) == 0

    # L'estremo inclusivo shift 12 deve invece essere accettato.
    candles[signal_i - 12]["high"] = ema20[signal_i - 12] + 2.0
    assert bt.sig_ema_pullback(candles, ind, signal_i) == 1


def test_wilder_adx_seed_is_on_2p_minus_1_and_does_not_skip_dx():
    candles = []
    for i in range(50):
        candles.append({
            "time": str(i), "open": 100.0 + i,
            "high": 101.0 + i, "low": 99.0 + i, "close": 100.0 + i,
        })
    adx, plus_di, minus_di = bt.dmi_series(candles, 14)

    assert adx[26] is None
    assert adx[27] == pytest.approx(100.0)
    assert adx[28] == pytest.approx(100.0)
    assert plus_di[28] > 0
    assert minus_di[28] == 0.0


def test_bb_squeeze_state_is_one_shot_inside_the_same_episode():
    closes = [100.0] * 10
    bandwidth = [1.0] * 10
    bandwidth[6] = 1.1
    bandwidth[7] = 1.2
    upper = [105.0] * 10
    lower = [95.0] * 10
    closes[6] = 106.0
    closes[7] = 107.0

    signals = bt._bb_squeeze_from_bands(
        closes, bandwidth, upper, lower, lookback=3,
        percentile_max=100.0, min_squeeze_bars=3)

    assert signals[6] == 1
    assert signals[7] == 0


def test_research_data_snapshot_is_frozen_and_hash_identified(monkeypatch, tmp_path):
    monkeypatch.setattr(bt, "_SNAPSHOT_DIR", str(tmp_path))
    candles = _candles(60)
    source = bt._save_snapshot("XAUUSD", "4h", candles)
    loaded, loaded_source = bt._load_snapshot("XAUUSD", "4h")
    assert loaded == candles
    assert loaded_source == source
    assert source.startswith("snapshot:")


def test_require_real_data_rejects_synthetic_fallback(monkeypatch, tmp_path):
    import sweep
    monkeypatch.setattr(bt, "_SNAPSHOT_DIR", str(tmp_path))
    bt._REAL_CACHE.clear()
    raw = [{"t": i, "o": 1.0, "h": 1.1, "l": 0.9, "c": 1.0}
           for i in range(100)]
    monkeypatch.setattr(sweep, "fetch_yahoo", lambda *args: (raw, "synthetic"))
    try:
        bt._fetch_real("XAUUSD", "4h", require_real=True)
        assert False, "il fallback sintetico doveva essere rifiutato"
    except RuntimeError as exc:
        assert "dataset reale congelato non disponibile" in str(exc)
