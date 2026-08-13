#!/usr/bin/env python3
"""Audit staged D1 del vero RANGE_FADE persistente, non del vecchio alias BB."""
from collections import Counter
import json
import math
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/range_fade_potential_audit_v1.json"
STRATEGY = "RANGE_FADE"
TIMEFRAME = "1d"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 15

SOURCES = {
    "fidelity_dmi": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/DMI"),
    "tradingview_chop": (
        "https://www.tradingview.com/support/solutions/43000501980-"
        "choppiness-index-chop/"),
    "fidelity_rsi": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/RSI"),
    "john_bollinger_rules": "https://www.bollingerbands.com/bollinger-band-rules",
    "oanda_breakout_failure": (
        "https://www.oanda.com/eu-cz/blog/breakout-trading-strategy"),
}


def _choppiness_series(candles, period=14):
    out = [None] * len(candles)
    tr = [0.0] * len(candles)
    for i in range(1, len(candles)):
        prev = candles[i - 1]["close"]
        tr[i] = max(candles[i]["high"] - candles[i]["low"],
                    abs(candles[i]["high"] - prev),
                    abs(candles[i]["low"] - prev))
    for i in range(period, len(candles)):
        high = max(c["high"] for c in candles[i - period + 1:i + 1])
        low = min(c["low"] for c in candles[i - period + 1:i + 1])
        width = high - low
        total_tr = sum(tr[i - period + 1:i + 1])
        if width > 0 and total_tr > 0:
            out[i] = 100.0 * math.log10(total_tr / width) / math.log10(period)
    return out


def _cached_range_signal(cache_key, *, extra_filter=None, **series_kwargs):
    def signal(candles, ind, i):
        if cache_key not in ind:
            ind[cache_key] = bt.range_fade_series(
                candles, ind["adx"], ind["atr"], **series_kwargs)
        values = ind[cache_key]
        value = values[0][i]
        if value and extra_filter is not None and not extra_filter(candles, ind, i, value):
            return 0
        return value
    signal._range_levels_key = cache_key
    return signal


def _live_signal(candles, ind, i):
    return bt.sig_range_fade(candles, ind, i)


_live_signal._range_levels_key = None


def _rsi_filter(candles, ind, i, direction):
    value = ind["rsi"][i]
    return value is not None and ((direction == 1 and value < 40.0)
                                  or (direction == -1 and value > 60.0))


def _clv_filter(candles, ind, i, direction):
    cur = candles[i]
    width = cur["high"] - cur["low"]
    if width <= 0:
        return False
    return ((cur["close"] - cur["low"]) / width >= 0.65
            if direction == 1
            else (cur["high"] - cur["close"]) / width >= 0.65)


def _chop_filter(candles, ind, i, direction):
    if "_range_fade_chop14" not in ind:
        ind["_range_fade_chop14"] = _choppiness_series(candles, 14)
    value = ind["_range_fade_chop14"][i]
    return value is not None and value >= 61.8


SIGNAL_VARIANTS = {
    "live_persistent_range": _live_signal,
    "relaxed_adx60_drift50": _cached_range_signal(
        "_range_fade_relaxed", adx_persist_pct=60.0, max_width_drift=0.50),
    "strict_adx80_drift25_touches3": _cached_range_signal(
        "_range_fade_strict", adx_persist_pct=80.0,
        max_width_drift=0.25, min_touches=3),
    "chop61_8_instead_of_adx": _cached_range_signal(
        "_range_fade_chop", adx_persist_pct=None, extra_filter=_chop_filter),
    "live_with_rsi_extreme": _cached_range_signal(
        "_range_fade_rsi", extra_filter=_rsi_filter),
    "live_with_clv_rejection": _cached_range_signal(
        "_range_fade_clv", extra_filter=_clv_filter),
}

VARIANT_META = {
    "live_persistent_range": "exact current MQL state machine",
    "relaxed_adx60_drift50": "predeclared sensitivity around the current range gates",
    "strict_adx80_drift25_touches3": "predeclared stricter persistence/stability/touch sensitivity",
    "chop61_8_instead_of_adx": SOURCES["tradingview_chop"],
    "live_with_rsi_extreme": SOURCES["fidelity_rsi"],
    "live_with_clv_rejection": SOURCES["oanda_breakout_failure"],
}


MANAGEMENT_PROFILES = {
    "canonical_structural": {
        "management": {"max_hold": 40},
        "stop_buffer_atr": 0.4, "reward_cap_r": 2.0, "midpoint_cap": True,
    },
    "live_full_overlay": {
        "management": {
            "max_hold": 40, "trailing_atr": 1.5,
            "trailing_activate_atr": 0.5,
        },
        "stop_buffer_atr": 0.4, "reward_cap_r": 2.0, "midpoint_cap": True,
    },
    "canonical_plus_breakeven_1r": {
        "management": {"max_hold": 40, "breakeven_r": 1.0},
        "stop_buffer_atr": 0.4, "reward_cap_r": 2.0, "midpoint_cap": True,
    },
    "wider_stop_0_6_atr": {
        "management": {"max_hold": 40},
        "stop_buffer_atr": 0.6, "reward_cap_r": 2.0, "midpoint_cap": True,
    },
    "one_r_midpoint_cap": {
        "management": {"max_hold": 40},
        "stop_buffer_atr": 0.4, "reward_cap_r": 1.0, "midpoint_cap": True,
    },
    "midpoint_no_reward_cap": {
        "management": {"max_hold": 40},
        "stop_buffer_atr": 0.4, "reward_cap_r": 10.0, "midpoint_cap": True,
    },
}


def _levels(ind, signal_fn, i):
    key = getattr(signal_fn, "_range_levels_key", None)
    if key is None:
        return (ind["range_fade_hi"][i], ind["range_fade_lo"][i],
                ind["range_fade_mid"][i])
    values = ind.get(key)
    if values is None:
        return None, None, None
    return values[1][i], values[2][i], values[3][i]


def _sltp_for(signal_fn, profile):
    buffer_atr = profile["stop_buffer_atr"]
    reward_r = profile["reward_cap_r"]
    midpoint_cap = profile["midpoint_cap"]

    def sltp(candles, ind, i, direction, entry, atr):
        rng_hi, rng_lo, midpoint = _levels(ind, signal_fn, i)
        if None in (rng_hi, rng_lo, midpoint) or not atr or atr <= 0:
            return None
        if direction == 1:
            sl = min(candles[i]["low"], rng_lo) - buffer_atr * atr
            reward_target = entry + reward_r * (entry - sl)
            tp = min(midpoint, reward_target) if midpoint_cap else reward_target
        else:
            sl = max(candles[i]["high"], rng_hi) + buffer_atr * atr
            reward_target = entry - reward_r * (sl - entry)
            tp = max(midpoint, reward_target) if midpoint_cap else reward_target
        return sl, tp
    return sltp


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn},
        sltp_overrides={STRATEGY: _sltp_for(signal_fn, profile)},
        **profile["management"], **costs)


def _select(rows):
    return common._select(rows, min_trades=MIN_TRAIN_TRADES)


def _validation_failures(metrics):
    failures = []
    if metrics["trades"] < MIN_VALIDATION_TRADES:
        failures.append("insufficient_validation_sample")
    if (metrics["profit_factor"] or 0.0) < 1.0:
        failures.append("validation_profit_factor")
    if metrics["expectancy_r"] <= 0.0:
        failures.append("validation_expectancy")
    return failures


def _test_failures(test, stress):
    failures = []
    if test["trades"] < MIN_TEST_TRADES:
        failures.append("insufficient_test_sample")
    failures.extend(common._test_failures(test, stress))
    return failures


def _filter_funnel(ind):
    return {
        "classified_bars": len(ind["range_fade_rejection"]),
        "counts": dict(Counter(
            reason for reason in ind["range_fade_rejection"] if reason)),
    }


def _execution_summary(result):
    return {
        "fresh_signals": result["fresh_theoretical_signals"],
        "fresh_trade_opens": result["fresh_trades_opened"],
        "fresh_opportunity_loss_pct": result["fresh_opportunity_loss_pct"],
        "fresh_reasons": result["fresh_reasons"],
    }


def _post_train_gate_diagnostic(candles, ind):
    """Ablation scoperta dal funnel: descrittiva, mai selezionabile."""
    variants = {
        "no_adx_geometry": _cached_range_signal(
            "_range_fade_diag_no_adx", adx_persist_pct=None),
        "no_adx_drift50": _cached_range_signal(
            "_range_fade_diag_no_adx_d50", adx_persist_pct=None,
            max_width_drift=0.50),
        "stripped_no_adx_drift100_touch1": _cached_range_signal(
            "_range_fade_diag_stripped", adx_persist_pct=None,
            max_width_drift=1.0, min_touches=1),
    }
    rows = []
    for name, signal_fn in variants.items():
        metrics = common._metrics(_run(
            signal_fn, MANAGEMENT_PROFILES["canonical_structural"],
            RANGES["train"]))
        for i in range(len(candles)):
            signal_fn(candles, ind, i)
        values = ind[getattr(signal_fn, "_range_levels_key")]
        rows.append({
            "name": name, "metrics": metrics,
            "full_dataset_rejections": dict(Counter(
                reason for reason in values[4] if reason)),
        })
    return {
        "origin": "defined only after the live funnel exposed ADX/touches/width as dominant blockers",
        "selection_policy": "diagnostic only; validation and test remain sealed",
        "rows": rows,
    }


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    baseline = MANAGEMENT_PROFILES["canonical_structural"]
    signal_rows = [{
        "name": name, "definition": VARIANT_META[name],
        "metrics": common._metrics(_run(fn, baseline, RANGES["train"])),
    } for name, fn in SIGNAL_VARIANTS.items()]
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_range_fade,
        atr_sl=1.0, atr_tp=2.0, max_hold=40)
    ind = bt._prep(candles)
    windows = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        windows[name] = {
            "bars": i1 - i0, "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "production_status": "ENABLED_BEFORE_THIS_AUDIT",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": "PYTHON_PROXY_REPLACED_WITH_MQL_STATE_MACHINE",
        "contract_corrections": [
            "RANGE_FADE no longer aliases sig_bollinger",
            "persistent range qualification ported: ADX, width stability, touches, midpoint occupancy, no accepted breakout",
            "structural edge stop and midpoint/2R target added to STRATEGY_SLTP_ALWAYS",
        ],
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "live_filter_funnel_full_dataset": _filter_funnel(ind),
        "execution_audit": _execution_summary(execution),
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "D1 OHLC cannot reproduce intrabar order or tick trailing exactly",
            "the blocker diagnostic uses generic ATR exits; staged performance uses the structural MQL stop/target",
            "router MTF/velocity/reaction scoring is outside the naked-edge simulator",
        ],
    }
    if selected_signal is None:
        positives = [row["name"] for row in signal_rows
                     if (row["metrics"]["profit_factor"] or 0.0) > 1.0
                     and row["metrics"]["expectancy_r"] > 0.0]
        artifact["positive_but_ineligible_train_candidates"] = positives
        artifact["post_train_gate_ablation_not_selectable"] = (
            _post_train_gate_diagnostic(candles, ind))
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TRAIN_SAMPLE_NO_HOLDOUT_OPENED"
            if positives else "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE")
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        management_rows.append({
            "name": name,
            "params": {**profile["management"],
                       "stop_buffer_atr": profile["stop_buffer_atr"],
                       "reward_cap_r": profile["reward_cap_r"],
                       "midpoint_cap": profile["midpoint_cap"]},
            "metrics": common._metrics(_run(
                signal_fn, profile, RANGES["train"])),
        })
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact

    profile = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(_run(signal_fn, profile, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    artifact["test"] = common._metrics(_run(signal_fn, profile, RANGES["test"]))
    artifact["stress"] = common._metrics(
        _run(signal_fn, profile, RANGES["test"], costs=STRESS))
    artifact["test_failures"] = _test_failures(artifact["test"], artifact["stress"])
    if artifact["test_failures"] == ["insufficient_test_sample"]:
        artifact["verdict"] = "PAUSE_INSUFFICIENT_TEST_SAMPLE_RISK_GATE_NOT_OPENED"
    elif artifact["test_failures"]:
        artifact["verdict"] = "FAIL_TEST_EDGE"
    else:
        artifact["verdict"] = "PROVISIONAL_EDGE_PASS_RISK_AND_BROKER_GATES_REQUIRED"
    return artifact


def main():
    artifact = run_audit()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, sort_keys=True)
    os.replace(tmp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
