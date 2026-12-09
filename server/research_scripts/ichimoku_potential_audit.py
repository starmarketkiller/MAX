#!/usr/bin/env python3
"""Audit staged H4 di ICHIMOKU e varianti documentate del sistema completo."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/ichimoku_potential_audit_v1.json"
STRATEGY = "ICHIMOKU"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 15

SOURCES = {
    "mql5_iichimoku": "https://www.mql5.com/en/docs/indicators/iichimoku",
    "tradingview_cloud": (
        "https://www.tradingview.com/support/solutions/43000589152-"
        "ichimoku-cloud/"),
    "tradingview_rating": (
        "https://www.tradingview.com/support/solutions/43000614331-"
        "technical-ratings/"),
    "fidelity_ichimoku": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/ichimoku-cloud"),
}


def _midpoint(candles, period, i):
    if i < period - 1:
        return None
    return (bt._hh(candles, period, i) + bt._ll(candles, period, i)) / 2.0


def _levels(candles, i, shift=26):
    raw_i = i - shift
    raw_prev = raw_i - 1
    if raw_prev < 51 or i < 26:
        return None
    tenkan = _midpoint(candles, 9, i)
    kijun = _midpoint(candles, 26, i)
    tenkan_prev = _midpoint(candles, 9, i - 1)
    kijun_prev = _midpoint(candles, 26, i - 1)
    raw_tenkan = _midpoint(candles, 9, raw_i)
    raw_kijun = _midpoint(candles, 26, raw_i)
    raw_tenkan_prev = _midpoint(candles, 9, raw_prev)
    raw_kijun_prev = _midpoint(candles, 26, raw_prev)
    span_a = (raw_tenkan + raw_kijun) / 2.0
    span_a_prev = (raw_tenkan_prev + raw_kijun_prev) / 2.0
    span_b = _midpoint(candles, 52, raw_i)
    span_b_prev = _midpoint(candles, 52, raw_prev)
    return {
        "tenkan": tenkan, "kijun": kijun,
        "tenkan_prev": tenkan_prev, "kijun_prev": kijun_prev,
        "span_a": span_a, "span_b": span_b,
        "span_a_prev": span_a_prev, "span_b_prev": span_b_prev,
        "top": max(span_a, span_b), "bottom": min(span_a, span_b),
        "top_prev": max(span_a_prev, span_b_prev),
        "bottom_prev": min(span_a_prev, span_b_prev),
    }


def _ichimoku_signal(mode):
    if mode not in ("cloud_break", "cloud_color", "tenkan_cross", "rating_state"):
        raise ValueError("modalita Ichimoku non supportata")

    def signal(candles, ind, i):
        levels = _levels(candles, i)
        if levels is None:
            return 0
        close = candles[i]["close"]
        prev = candles[i - 1]["close"]
        if mode in ("cloud_break", "cloud_color"):
            buy = prev <= levels["top_prev"] and close > levels["top"]
            sell = prev >= levels["bottom_prev"] and close < levels["bottom"]
            if mode == "cloud_color":
                buy = buy and levels["span_a"] > levels["span_b"]
                sell = sell and levels["span_a"] < levels["span_b"]
        elif mode == "tenkan_cross":
            buy = (levels["tenkan_prev"] <= levels["kijun_prev"]
                   and levels["tenkan"] > levels["kijun"]
                   and min(levels["tenkan"], levels["kijun"]) > levels["top"]
                   and close > levels["top"])
            sell = (levels["tenkan_prev"] >= levels["kijun_prev"]
                    and levels["tenkan"] < levels["kijun"]
                    and max(levels["tenkan"], levels["kijun"]) < levels["bottom"]
                    and close < levels["bottom"])
        else:
            buy_now = (levels["span_a"] > levels["span_b"]
                       and levels["kijun"] > levels["span_a"]
                       and levels["tenkan"] > levels["kijun"]
                       and close > levels["tenkan"])
            sell_now = (levels["span_a"] < levels["span_b"]
                        and levels["kijun"] < levels["span_a"]
                        and levels["tenkan"] < levels["kijun"]
                        and close < levels["tenkan"])
            previous_levels = _levels(candles, i - 1)
            if previous_levels is None:
                return 0
            prev_buy = (previous_levels["span_a"] > previous_levels["span_b"]
                        and previous_levels["kijun"] > previous_levels["span_a"]
                        and previous_levels["tenkan"] > previous_levels["kijun"]
                        and prev > previous_levels["tenkan"])
            prev_sell = (previous_levels["span_a"] < previous_levels["span_b"]
                         and previous_levels["kijun"] < previous_levels["span_a"]
                         and previous_levels["tenkan"] < previous_levels["kijun"]
                         and prev < previous_levels["tenkan"])
            buy, sell = buy_now and not prev_buy, sell_now and not prev_sell
        if buy:
            return 1
        if sell:
            return -1
        return 0
    return signal


def _direction_only(signal_fn, direction):
    def signal(candles, ind, i):
        value = signal_fn(candles, ind, i)
        return value if value == direction else 0
    return signal


SIGNAL_VARIANTS = {
    "live_kumo_break_tenkan_kijun": bt.sig_ichimoku,
    "kumo_break_only": _ichimoku_signal("cloud_break"),
    "kumo_break_cloud_color": _ichimoku_signal("cloud_color"),
    "tenkan_kijun_cross_outside_cloud": _ichimoku_signal("tenkan_cross"),
    "tradingview_full_rating_state_event": _ichimoku_signal("rating_state"),
    "live_kumo_break_long_only": _direction_only(bt.sig_ichimoku, 1),
}

VARIANT_META = {
    "live_kumo_break_tenkan_kijun": "current MQL5 contract",
    "kumo_break_only": "ablation of the current Tenkan/Kijun confirmation",
    "kumo_break_cloud_color": SOURCES["tradingview_cloud"],
    "tenkan_kijun_cross_outside_cloud": SOURCES["fidelity_ichimoku"],
    "tradingview_full_rating_state_event": SOURCES["tradingview_rating"],
    "live_kumo_break_long_only": "predeclared directional ablation for Gold",
}


def _kijun_exit(candles, ind, i, pos):
    kijun = _midpoint(candles, 26, i)
    if kijun is None:
        return None
    close = candles[i]["close"]
    if pos["dir"] == 1 and close < kijun:
        return "KIJUN_EXIT", close
    if pos["dir"] == -1 and close > kijun:
        return "KIJUN_EXIT", close
    return None


MANAGEMENT_PROFILES = {
    "canonical_raw": {
        "management": {"atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40},
        "exit_override": None,
    },
    "profile_ema200": {
        "management": {
            "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        },
        "exit_override": None,
    },
    "disabled_live_full_overlay": {
        "management": {
            "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
            "trailing_atr": 1.5, "trailing_activate_atr": 1.0,
        },
        "exit_override": None,
    },
    "kijun_exit_sl1": {
        "management": {"atr_sl": 1.0, "atr_tp": 10.0, "max_hold": 80},
        "exit_override": _kijun_exit,
    },
    "balanced_static": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40},
        "exit_override": None,
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    kwargs = dict(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn}, **profile["management"], **costs)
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


def _filter_funnel(candles):
    counts = Counter()
    for i in range(1, len(candles)):
        levels = _levels(candles, i)
        if levels is None:
            counts["WARMUP"] += 1
            continue
        close, prev = candles[i]["close"], candles[i - 1]["close"]
        buy_cross = prev <= levels["top_prev"] and close > levels["top"]
        sell_cross = prev >= levels["bottom_prev"] and close < levels["bottom"]
        if buy_cross:
            if levels["tenkan"] > levels["kijun"]:
                counts["RAW_BUY"] += 1
            else:
                counts["TENKAN_KIJUN_REJECT_BUY"] += 1
        elif sell_cross:
            if levels["tenkan"] < levels["kijun"]:
                counts["RAW_SELL"] += 1
            else:
                counts["TENKAN_KIJUN_REJECT_SELL"] += 1
        else:
            counts["NO_KUMO_CROSS"] += 1
    return {"classified_bars": len(candles) - 1, "counts": dict(counts)}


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
        STRATEGY, TIMEFRAME, signal_override=bt.sig_ichimoku,
        atr_sl=1.0, atr_tp=4.5, max_hold=40)
    profile_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_ichimoku,
        htf_filter=True, trend_period=200, trend_ma_type="ema",
        atr_sl=1.0, atr_tp=4.5, max_hold=40)
    windows = {}
    for name, (start, end) in RANGES.items():
        i0 = int(len(candles) * start)
        i1 = int(len(candles) * end)
        windows[name] = {
            "bars": i1 - i0, "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "production_status": "DISABLED_BY_NXS_PROFILE_ENABLED",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": "LIVE_SIGNAL_PARITY_VERIFIED",
        "parity_contract": {
            "periods": "Tenkan 9, Kijun/forward shift 26, Senkou B 52",
            "cloud": "raw spans from i-26/i-27 reproduce displayed cloud at i/i-1",
            "entry": "next bar open proxy",
        },
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "live_filter_funnel_full_dataset": _filter_funnel(candles),
        "execution_audit": {
            "raw_no_ema200": _execution_summary(raw_execution),
            "profile_ema200": _execution_summary(profile_execution),
            "note": "same-close/no-trailing diagnostic; performance uses next-open",
        },
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "same-timeframe EMA200 is a profile gate, not a true higher-timeframe cloud",
            "global trailing is approximated from OHLC rather than ticks",
            "the production profile currently disables this strategy",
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
            "params": {**profile["management"],
                       "kijun_exit": profile["exit_override"] is not None},
            "metrics": common._metrics(
                _run(signal_fn, profile, RANGES["train"]))})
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
