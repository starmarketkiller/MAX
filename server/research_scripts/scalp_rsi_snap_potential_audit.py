#!/usr/bin/env python3
"""Audit H4 proxy di SCALP_RSI_SNAP e challenger RSI documentati."""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea


OUT_PATH = "server/data_cache/scalp_rsi_snap_potential_audit_v1.json"
STRATEGY = "SCALP_RSI_SNAP"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15

SOURCES = {
    "wilder_rsi_reference": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/RSI"),
    "wilder_failure_swings": (
        "https://chartschool.stockcharts.com/table-of-contents/technical-indicators-"
        "and-overlays/technical-indicators/relative-strength-index-rsi"),
    "connors_rsi2": (
        "https://chartschool.stockcharts.com/table-of-contents/trading-strategies-"
        "and-models/trading-strategies/rsi-2"),
}

VARIANT_META = {
    "current_rsi7_turn_20_80": {
        "period": 7, "low": 20, "high": 80,
        "origin": "current NEXUS research baseline",
        "rule": "previous RSI is extreme, RSI turns, candle has reversal color",
    },
    "rsi7_threshold_reentry_20_80": {
        "period": 7, "low": 20, "high": 80,
        "origin": "ablation of current NEXUS baseline",
        "rule": "RSI crosses back through the extreme threshold with reversal candle",
    },
    "wilder_rsi14_threshold_reentry_30_70": {
        "period": 14, "low": 30, "high": 70,
        "origin": SOURCES["wilder_rsi_reference"],
        "rule": "traditional RSI levels, cross back through threshold with reversal candle",
    },
    "connors_rsi2_10_90_sma200": {
        "period": 2, "low": 10, "high": 90, "trend": 200,
        "origin": SOURCES["connors_rsi2"],
        "rule": "RSI2 extreme only in the direction of the SMA200 regime",
    },
    "wilder_rsi14_failure_swing_30_70": {
        "period": 14, "low": 30, "high": 70,
        "origin": SOURCES["wilder_failure_swings"],
        "rule": "four-stage RSI-only failure swing confirmation",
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


def _threshold_reentry_signal(period, low, high):
    def build(candles):
        closes = [bar["close"] for bar in candles]
        rsi = bt.rsi_series(closes, period)
        out = [0] * len(candles)
        for i in range(1, len(candles)):
            if rsi[i - 1] is None or rsi[i] is None:
                continue
            bull = candles[i]["close"] > candles[i]["open"]
            bear = candles[i]["close"] < candles[i]["open"]
            if rsi[i - 1] < low <= rsi[i] and bull:
                out[i] = 1
            elif rsi[i - 1] > high >= rsi[i] and bear:
                out[i] = -1
        return out
    return _cached_builder(build)


def _connors_rsi2_signal():
    def build(candles):
        closes = [bar["close"] for bar in candles]
        rsi = bt.rsi_series(closes, 2)
        trend = bt.sma
        out = [0] * len(candles)
        for i in range(199, len(candles)):
            sma200 = trend(closes, 200, i)
            if rsi[i] is None or sma200 is None:
                continue
            if rsi[i] < 10 and closes[i] > sma200:
                out[i] = 1
            elif rsi[i] > 90 and closes[i] < sma200:
                out[i] = -1
        return out
    return _cached_builder(build)


def _failure_swing_signal(period=14, low=30, high=70):
    """Macchina a stati per i failure swing RSI descritti da Wilder."""
    def build(candles):
        closes = [bar["close"] for bar in candles]
        rsi = bt.rsi_series(closes, period)
        out = [0] * len(candles)
        bull_state = bear_state = 0
        bull_low = bull_peak = bull_pullback = None
        bear_high = bear_trough = bear_pullback = None
        for i in range(period + 1, len(candles)):
            value, previous = rsi[i], rsi[i - 1]
            if value is None or previous is None:
                continue

            if bull_state == 0 and value < low:
                bull_state, bull_low = 1, value
            elif bull_state == 1:
                bull_low = min(bull_low, value)
                if value >= low:
                    bull_state, bull_peak = 2, value
            elif bull_state == 2:
                if value < low:
                    bull_state, bull_low = 1, value
                elif value >= bull_peak:
                    bull_peak = value
                elif value < previous:
                    bull_state, bull_pullback = 3, value
            elif bull_state == 3:
                if value < low:
                    bull_state, bull_low = 1, value
                elif value < bull_pullback:
                    bull_pullback = value
                elif value > previous:
                    bull_state = 4
            elif bull_state == 4:
                if value < low:
                    bull_state, bull_low = 1, value
                elif value > bull_peak:
                    out[i], bull_state = 1, 0

            if bear_state == 0 and value > high:
                bear_state, bear_high = 1, value
            elif bear_state == 1:
                bear_high = max(bear_high, value)
                if value <= high:
                    bear_state, bear_trough = 2, value
            elif bear_state == 2:
                if value > high:
                    bear_state, bear_high = 1, value
                elif value <= bear_trough:
                    bear_trough = value
                elif value > previous:
                    bear_state, bear_pullback = 3, value
            elif bear_state == 3:
                if value > high:
                    bear_state, bear_high = 1, value
                elif value > bear_pullback:
                    bear_pullback = value
                elif value < previous:
                    bear_state = 4
            elif bear_state == 4:
                if value > high:
                    bear_state, bear_high = 1, value
                elif value < bear_trough:
                    out[i], bear_state = -1, 0
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    "current_rsi7_turn_20_80": bt.sig_scalp_rsi_snap,
    "rsi7_threshold_reentry_20_80": _threshold_reentry_signal(7, 20, 80),
    "wilder_rsi14_threshold_reentry_30_70": _threshold_reentry_signal(14, 30, 70),
    "connors_rsi2_10_90_sma200": _connors_rsi2_signal(),
    "wilder_rsi14_failure_swing_30_70": _failure_swing_signal(),
}

MANAGEMENT_PROFILES = {
    "historical_generic": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40},
    "tight_scalp": {"atr_sl": 1.0, "atr_tp": 1.5, "max_hold": 12},
    "tight_rr2": {"atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 16},
    "wider_target": {"atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40},
}


def _run(signal_fn, management, bar_range, costs=COSTS):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range,
        signal_overrides={STRATEGY: signal_fn}, **costs, **management)


def _r_stats(trades):
    rs = [float(trade.get("r", 0.0)) for trade in trades]
    positive = sum(v for v in rs if v > 0)
    negative = abs(sum(v for v in rs if v < 0))
    return {"trades": len(rs),
            "expectancy_r": round(sum(rs) / len(rs), 3) if rs else 0.0,
            "profit_factor_r": round(positive / negative, 2) if negative else None}


def _metrics(result):
    trades = result["trade_list"]
    return {
        "data_source": result["data_source"], "trades": result["trades"],
        "profit_factor": result["profit_factor"], "expectancy_r": result["expectancy_r"],
        "return_pct": result["return_pct"], "max_dd_pct": result["max_dd_pct"],
        "win_rate": result["win_rate"],
        "by_side": {s: _r_stats([t for t in trades if t["side"] == s])
                    for s in ("BUY", "SELL")},
        "exit_reasons": dict(Counter(t["reason"] for t in trades)),
    }


def _select(rows, min_trades=MIN_TRAIN_TRADES):
    eligible = [row for row in rows
                if row["metrics"]["trades"] >= min_trades
                and (row["metrics"]["profit_factor"] or 0.0) > 1.0
                and row["metrics"]["expectancy_r"] > 0.0]
    if not eligible:
        return None
    return max(eligible, key=lambda row: (
        row["metrics"]["expectancy_r"], row["metrics"]["profit_factor"] or 0.0,
        -row["metrics"]["max_dd_pct"]))["name"]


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
    if (test["profit_factor"] or 0.0) < 1.0:
        failures.append("test_profit_factor")
    if test["expectancy_r"] <= 0.0:
        failures.append("test_expectancy")
    if (stress["profit_factor"] or 0.0) < 1.0:
        failures.append("stress_profit_factor")
    return failures


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    baseline_management = MANAGEMENT_PROFILES["historical_generic"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        signal_rows.append({
            "name": name, "definition": VARIANT_META[name],
            "metrics": _metrics(_run(signal_fn, baseline_management, RANGES["train"]))})
    selected_signal = _select(signal_rows)
    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=SIGNAL_VARIANTS["current_rsi7_turn_20_80"],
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
            "SCALP_RSI_SNAP has no live MQL5 implementation to parity-check",
            "Connors challenger tests the documented entry family under common ATR exits, not its equity-specific full system",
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
    for name, management in MANAGEMENT_PROFILES.items():
        management_rows.append({
            "name": name, "params": management,
            "metrics": _metrics(_run(signal_fn, management, RANGES["train"]))})
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE_ON_H4_PROXY"
        return artifact

    management = MANAGEMENT_PROFILES[selected_management]
    validation = _metrics(_run(signal_fn, management, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    artifact["test"] = _metrics(_run(signal_fn, management, RANGES["test"]))
    artifact["stress"] = _metrics(
        _run(signal_fn, management, RANGES["test"], costs=STRESS))
    artifact["test_failures"] = _test_failures(artifact["test"], artifact["stress"])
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
