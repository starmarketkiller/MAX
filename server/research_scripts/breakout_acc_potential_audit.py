#!/usr/bin/env python3
"""Audit staged D1 di BREAKOUT_ACC e challenger Donchian/Turtle."""
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/breakout_acc_potential_audit_v1.json"
STRATEGY = "BREAKOUT_ACC"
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
    "original_turtle_rules": (
        "https://www.tradingwithrayner.com/wp-content/uploads/2014/11/"
        "OriginalTurtleRules.pdf"),
    "donchian_definition": (
        "https://www.tradingview.com/support/solutions/43000502253-"
        "donchian-channels-dc/"),
    "gold_channel_breakout_evidence": (
        "https://research.bond.edu.au/en/publications/"
        "profitability-of-trading-rules-in-futures-markets/"),
    "donchian_20_55_replication": "https://open.uct.ac.za/handle/11427/21754",
    "time_series_momentum": (
        "https://w4.stern.nyu.edu/facdir/lpederse/papers/"
        "TimeSeriesMomentum.pdf"),
}


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder(candles)
        return cache["series"][i]
    return signal


def _channel_breakout_signal(lookback, confirmation_closes=1):
    """Close breakout; il range precede tutte le chiusure di conferma."""
    if lookback < 1 or confirmation_closes < 1:
        raise ValueError("lookback e confirmation_closes devono essere positivi")

    def build(candles):
        out = [0] * len(candles)
        warmup = lookback + confirmation_closes - 1
        for i in range(warmup, len(candles)):
            range_end = i - confirmation_closes + 1
            range_start = range_end - lookback
            if range_start < 0:
                continue
            prior = candles[range_start:range_end]
            closes = [bar["close"] for bar in candles[range_end:i + 1]]
            high = max(bar["high"] for bar in prior)
            low = min(bar["low"] for bar in prior)
            if all(close > high for close in closes):
                out[i] = 1
            elif all(close < low for close in closes):
                out[i] = -1
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    "current_acceptance20_two_closes": bt.sig_breakout_acc,
    "donchian20_one_close": _channel_breakout_signal(20, 1),
    "donchian55_one_close": _channel_breakout_signal(55, 1),
    "acceptance55_two_closes": _channel_breakout_signal(55, 2),
}

VARIANT_META = {
    "current_acceptance20_two_closes": {
        "lookback": 20, "confirmation_closes": 2,
        "origin": "current NEXUS live contract",
    },
    "donchian20_one_close": {
        "lookback": 20, "confirmation_closes": 1,
        "origin": SOURCES["original_turtle_rules"],
        "note": "bar-close proxy of an original intraday price breakout",
    },
    "donchian55_one_close": {
        "lookback": 55, "confirmation_closes": 1,
        "origin": SOURCES["original_turtle_rules"],
        "note": "bar-close proxy of Turtle System 2",
    },
    "acceptance55_two_closes": {
        "lookback": 55, "confirmation_closes": 2,
        "origin": "predeclared hybrid: NEXUS acceptance on Turtle System 2 horizon",
    },
}


def _channel_exit(lookback):
    """Stop di uscita sull'estremo opposto delle barre precedenti."""
    def exit_fn(candles, ind, i, pos):
        if i < lookback:
            return None
        if pos["dir"] == 1:
            level = min(bar["low"] for bar in candles[i - lookback:i])
            if candles[i]["low"] <= level:
                return "CHANNEL_EXIT", level
        else:
            level = max(bar["high"] for bar in candles[i - lookback:i])
            if candles[i]["high"] >= level:
                return "CHANNEL_EXIT", level
        return None
    return exit_fn


MANAGEMENT_PROFILES = {
    "canonical_raw": {
        "management": {"atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40},
        "exit_override": None,
    },
    "live_ema200_no_trailing": {
        "management": {
            "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        },
        "exit_override": None,
    },
    "live_ema200_trailing": {
        "management": {
            "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
            "trailing_atr": 2.5, "trailing_activate_atr": 1.0,
        },
        "exit_override": None,
    },
    "balanced_static": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40},
        "exit_override": None,
    },
    "turtle_system1_exit10": {
        "management": {"atr_sl": 2.0, "atr_tp": 1000.0, "max_hold": 10000},
        "exit_override": _channel_exit(10),
    },
    "turtle_system2_exit20": {
        "management": {"atr_sl": 2.0, "atr_tp": 1000.0, "max_hold": 10000},
        "exit_override": _channel_exit(20),
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    kwargs = dict(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn}, **costs,
        **profile["management"])
    if profile["exit_override"] is not None:
        kwargs["position_exit_overrides"] = {STRATEGY: profile["exit_override"]}
    return bt.run_backtest(**kwargs)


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


def _execution_summary(result):
    return {
        "fresh_signals": result["fresh_theoretical_signals"],
        "fresh_trade_opens": result["fresh_trades_opened"],
        "fresh_opportunity_loss_pct": result["fresh_opportunity_loss_pct"],
        "fresh_reasons": result["fresh_reasons"],
    }


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    baseline = MANAGEMENT_PROFILES["canonical_raw"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        signal_rows.append({
            "name": name, "definition": VARIANT_META[name],
            "metrics": common._metrics(
                _run(signal_fn, baseline, RANGES["train"]))})
    selected_signal = _select(signal_rows)

    raw_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_breakout_acc,
        atr_sl=1.0, atr_tp=4.5, max_hold=40)
    live_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_breakout_acc,
        htf_filter=True, trend_period=200, trend_ma_type="ema",
        atr_sl=1.0, atr_tp=4.5, max_hold=40)
    timing_sensitivity = {
        "legacy_same_close_train": common._metrics(
            _run(bt.sig_breakout_acc, baseline, RANGES["train"],
                 entry_mode="same_close")),
        "live_feasible_next_open_train": next(
            row["metrics"] for row in signal_rows
            if row["name"] == "current_acceptance20_two_closes"),
    }

    windows = {}
    for name, (start, end) in RANGES.items():
        i0 = max(0, int(len(candles) * start))
        i1 = min(len(candles), int(len(candles) * end))
        windows[name] = {
            "bars": i1 - i0,
            "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": (
            "LIVE_SIGNAL_PARITY_VERIFIED; NEXT_OPEN_ENTRY_ADDED_FOR_EXECUTION_PARITY"),
        "parity_contract": {
            "signal_closes": "Python i/i-1 == MQL5 shifts 1/2",
            "range": "Python i-21..i-2 == MQL5 shifts 22..3",
            "entry": "next bar open proxy; live EA fills on the first executable tick",
        },
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "entry_timing_sensitivity_train_only": timing_sensitivity,
        "execution_audit": {
            "raw_no_ema200": _execution_summary(raw_execution),
            "live_ema200_no_trailing": _execution_summary(live_execution),
            "note": (
                "execution_audit uses the legacy same-close fill and no trailing; "
                "it is a conservative blocker diagnostic, not the performance result"),
        },
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "Turtle source rules entered intraday; one-close variants are close proxies",
            "OHLC cannot resolve stop/target order when both are touched in one bar",
            "the trailing overlay is bar-based and cannot reproduce tick path exactly",
            "the original Turtle system was diversified; this audit isolates Gold only",
        ],
    }
    if selected_signal is None:
        positives = [row["name"] for row in signal_rows
                     if (row["metrics"]["profit_factor"] or 0.0) > 1.0
                     and row["metrics"]["expectancy_r"] > 0.0]
        artifact["positive_but_ineligible_train_candidates"] = positives
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TRAIN_SAMPLE_NO_HOLDOUT_OPENED"
            if positives else "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE")
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        management_rows.append({
            "name": name,
            "params": {
                **profile["management"],
                "channel_exit": (
                    name.rsplit("exit", 1)[-1]
                    if profile["exit_override"] is not None else None),
            },
            "metrics": common._metrics(
                _run(signal_fn, profile, RANGES["train"]))})
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact

    profile = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(
        _run(signal_fn, profile, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    validation_flags = []
    buy = validation["by_side"]["BUY"]
    sell = validation["by_side"]["SELL"]
    if (buy["trades"] >= MIN_VALIDATION_TRADES - 1
            and buy["expectancy_r"] <= 0 and sell["trades"] <= 1):
        validation_flags.append(
            "aggregate_profit_is_driven_by_one_sell_while_15_buys_are_negative")
    artifact["validation_robustness_flags"] = validation_flags
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    artifact["test"] = common._metrics(
        _run(signal_fn, profile, RANGES["test"]))
    artifact["stress"] = common._metrics(
        _run(signal_fn, profile, RANGES["test"], costs=STRESS))
    artifact["test_failures"] = _test_failures(
        artifact["test"], artifact["stress"])
    if artifact["test_failures"] == ["insufficient_test_sample"]:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TEST_SAMPLE_RISK_GATE_NOT_OPENED")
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
