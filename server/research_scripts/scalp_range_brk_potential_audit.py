#!/usr/bin/env python3
"""Audit H4 proxy di SCALP_RANGE_BRK e challenger Donchian/Turtle."""
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/scalp_range_brk_potential_audit_v1.json"
STRATEGY = "SCALP_RANGE_BRK"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15

SOURCES = {
    "original_turtle_rules": "https://www.tradingwithrayner.com/wp-content/uploads/2014/11/OriginalTurtleRules.pdf",
    "turtle_rules_summary": "https://www.theturtletrader.com/turtle-trading-rules/",
    "commodity_trend_following": "https://doi.org/10.1016/j.jbankfin.2009.08.004",
}

VARIANT_META = {
    "current_n12_body_0_4atr": {
        "lookback": 12, "body_atr_min": 0.4,
        "origin": "current NEXUS research baseline",
    },
    "fast_n8_body_0_4atr": {
        "lookback": 8, "body_atr_min": 0.4,
        "origin": "predeclared faster scalp hypothesis",
    },
    "n20_body_0_4atr": {
        "lookback": 20, "body_atr_min": 0.4,
        "origin": SOURCES["original_turtle_rules"],
        "note": "Turtle lookback with the current NEXUS candle-strength filter",
    },
    "turtle_n20_no_body_filter": {
        "lookback": 20, "body_atr_min": None,
        "origin": SOURCES["original_turtle_rules"],
    },
    "turtle_n55_no_body_filter": {
        "lookback": 55, "body_atr_min": None,
        "origin": SOURCES["original_turtle_rules"],
    },
}


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder(candles)
        return cache["series"][i]

    return signal


def _range_breakout_signal(lookback, body_atr_min=None):
    def build(candles):
        atr = bt.atr_series(candles, 14)
        out = [0] * len(candles)
        for i in range(lookback, len(candles)):
            if atr[i] is None or atr[i] <= 0:
                continue
            high = max(bar["high"] for bar in candles[i - lookback:i])
            low = min(bar["low"] for bar in candles[i - lookback:i])
            bar = candles[i]
            body = abs(bar["close"] - bar["open"])
            body_ok = body_atr_min is None or body > body_atr_min * atr[i]
            if body_ok and bar["close"] > high and bar["close"] > bar["open"]:
                out[i] = 1
            elif body_ok and bar["close"] < low and bar["close"] < bar["open"]:
                out[i] = -1
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    "current_n12_body_0_4atr": bt.sig_scalp_range_brk,
    "fast_n8_body_0_4atr": _range_breakout_signal(8, 0.4),
    "n20_body_0_4atr": _range_breakout_signal(20, 0.4),
    "turtle_n20_no_body_filter": _range_breakout_signal(20),
    "turtle_n55_no_body_filter": _range_breakout_signal(55),
}


def _channel_exit(lookback):
    """Exit stop sul canale opposto, escludendo la barra corrente."""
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
    "historical_generic": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40},
        "exit_override": None,
    },
    "tight_scalp": {
        "management": {"atr_sl": 1.0, "atr_tp": 1.5, "max_hold": 12},
        "exit_override": None,
    },
    "wide_rr": {
        "management": {"atr_sl": 1.5, "atr_tp": 5.0, "max_hold": 60},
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


def _run(signal_fn, profile, bar_range, costs=COSTS):
    kwargs = dict(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range,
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


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    baseline_profile = MANAGEMENT_PROFILES["historical_generic"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        signal_rows.append({
            "name": name, "definition": VARIANT_META[name],
            "metrics": common._metrics(_run(signal_fn, baseline_profile, RANGES["train"]))})
    selected_signal = _select(signal_rows)
    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=SIGNAL_VARIANTS["current_n12_body_0_4atr"],
        atr_sl=1.5, atr_tp=3.0)
    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "timeframe_role": "research proxy; not intended M15/M30",
        "start_equity_eur": START_EQUITY,
        "dataset": {"source": source, "bars": len(candles),
                    "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"]},
        "contract_status": "RESEARCH_ONLY_NO_LIVE_OR_CANONICAL_MANAGEMENT_PROFILE",
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES, "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "baseline_execution_audit": {
            "fresh_signals": execution["fresh_theoretical_signals"],
            "fresh_trade_opens": execution["fresh_trades_opened"],
            "fresh_opportunity_loss_pct": execution["fresh_opportunity_loss_pct"],
            "fresh_reasons": execution["fresh_reasons"],
        },
        "engine_limitations": [
            "no long frozen M15/M30 dataset is present; H4 is only a proxy",
            "SCALP_RANGE_BRK has no live MQL5 implementation to parity-check",
            "Turtle channel exits are OHLC stop approximations; intrabar order is unknowable",
        ],
    }
    if selected_signal is None:
        positive_small = [row["name"] for row in signal_rows
                          if (row["metrics"]["profit_factor"] or 0.0) > 1.0
                          and row["metrics"]["expectancy_r"] > 0.0]
        artifact["positive_but_ineligible_train_candidates"] = positive_small
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TRAIN_SAMPLE_NO_HOLDOUT_OPENED"
            if positive_small else "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE_ON_H4_PROXY")
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        params = dict(profile["management"])
        params["channel_exit"] = name.split("exit")[-1] if profile["exit_override"] else None
        management_rows.append({
            "name": name, "params": params,
            "metrics": common._metrics(_run(signal_fn, profile, RANGES["train"]))})
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE_ON_H4_PROXY"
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
    artifact["test_failures"] = common._test_failures(artifact["test"], artifact["stress"])
    artifact["verdict"] = (
        "FAIL_TEST_EDGE_ON_H4_PROXY" if artifact["test_failures"]
        else "PROXY_PASS_REQUIRES_LONG_M15_M30_REPLICATION")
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
