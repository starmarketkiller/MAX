#!/usr/bin/env python3
"""Audit staged D1 di BB_SQUEEZE dopo il ripristino della parita' MQL5."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/bb_squeeze_potential_audit_v1.json"
STRATEGY = "BB_SQUEEZE"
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
    "john_bollinger_rules": "https://www.bollingerbands.com/bollinger-band-rules",
    "tradingview_bandwidth": (
        "https://www.tradingview.com/support/solutions/43000501972-"
        "bollinger-bandwidth-bbw/"),
    "fidelity_bandwidth": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/bollinger-band-width"),
}


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder(candles)
        return cache["series"][i]
    return signal


def _band_components(candles, period=20, deviations=2.0):
    closes = [bar["close"] for bar in candles]
    middle = [bt.sma(closes, period, i) for i in range(len(candles))]
    std = [bt._std(closes, period, i) for i in range(len(candles))]
    upper = [None] * len(candles)
    lower = [None] * len(candles)
    bandwidth = [None] * len(candles)
    for i, (mid, dev) in enumerate(zip(middle, std)):
        if mid is None or dev is None or mid <= 0:
            continue
        upper[i] = mid + deviations * dev
        lower[i] = mid - deviations * dev
        bandwidth[i] = (upper[i] - lower[i]) / mid
    return closes, bandwidth, upper, lower


def _squeeze_flags(bandwidth, lookback, percentile_max):
    flags = [None] * len(bandwidth)
    for i in range(lookback + 1, len(bandwidth)):
        current = bandwidth[i]
        history = bandwidth[i - lookback - 1:i - 1]
        if (current is None or current <= 0 or len(history) != lookback
                or any(value is None for value in history)):
            continue
        percentile = 100.0 * sum(value < current for value in history) / lookback
        flags[i] = percentile <= percentile_max
    return flags


def _release_from_bands(closes, bandwidth, upper, lower, lookback=150,
                        percentile_max=20.0, min_squeeze_bars=5,
                        release_window=3):
    """Arma durante la contrazione e spara sul breakout dopo il rilascio."""
    flags = _squeeze_flags(bandwidth, lookback, percentile_max)
    out = [0] * len(closes)
    squeeze_bars = 0
    armed = False
    remaining = 0
    for i in range(lookback + 1, len(closes)):
        flag = flags[i]
        if flag is None:
            continue
        if flag:
            squeeze_bars += 1
            if squeeze_bars >= min_squeeze_bars:
                armed = True
            remaining = 0
            continue
        if squeeze_bars > 0 and armed:
            remaining = release_window
        squeeze_bars = 0
        if not armed or remaining <= 0:
            continue
        bw = bandwidth[i]
        bw_prev = bandwidth[i - 1]
        expanding = bw is not None and bw_prev is not None and bw > bw_prev
        if expanding and closes[i] > upper[i]:
            out[i] = 1
        elif expanding and closes[i] < lower[i]:
            out[i] = -1
        if out[i] != 0:
            armed = False
            remaining = 0
        else:
            remaining -= 1
            if remaining == 0:
                armed = False
    return out


def _exact_signal(lookback=150, percentile_max=20.0, min_squeeze_bars=5):
    return _cached_builder(lambda candles: bt.bb_squeeze_series(
        candles, lookback=lookback, percentile_max=percentile_max,
        min_squeeze_bars=min_squeeze_bars))


def _release_signal(lookback=150, percentile_max=20.0,
                    min_squeeze_bars=5, release_window=3):
    def build(candles):
        components = _band_components(candles)
        return _release_from_bands(
            *components, lookback=lookback, percentile_max=percentile_max,
            min_squeeze_bars=min_squeeze_bars,
            release_window=release_window)
    return _cached_builder(build)


def _legacy_python_proxy(candles, ind, i, look=40):
    """Proxy sostituito: conservato solo per quantificare i vecchi risultati."""
    closes = ind["close"]
    sd = bt._std(closes, 20, i)
    mid = bt.sma(closes, 20, i)
    if None in (sd, mid) or i < look:
        return 0
    width = 4 * sd
    widths = [(bt._std(closes, 20, j) or 0) * 4 for j in range(i - look, i)]
    if width <= min(widths) * 1.05:
        high = bt._hh(candles, 20, i - 1)
        low = bt._ll(candles, 20, i - 1)
        if high and closes[i] > high:
            return 1
        if low and closes[i] < low:
            return -1
    return 0


SIGNAL_VARIANTS = {
    "live_exact_150_p20_min5": bt.sig_bb_squeeze,
    "exact_150_p20_min3": _exact_signal(150, 20.0, 3),
    "exact_150_p30_min3": _exact_signal(150, 30.0, 3),
    "release_150_p20_min5_window3": _release_signal(150, 20.0, 5, 3),
    "deep_release_125_p10_min1_window5": _release_signal(125, 10.0, 1, 5),
}

VARIANT_META = {
    "live_exact_150_p20_min5": {
        "lookback": 150, "percentile_max": 20.0, "min_squeeze_bars": 5,
        "mode": "breakout_while_still_squeeze", "origin": "current MQL5 contract",
    },
    "exact_150_p20_min3": {
        "lookback": 150, "percentile_max": 20.0, "min_squeeze_bars": 3,
        "mode": "duration ablation", "origin": SOURCES["tradingview_bandwidth"],
    },
    "exact_150_p30_min3": {
        "lookback": 150, "percentile_max": 30.0, "min_squeeze_bars": 3,
        "mode": "threshold and duration ablation",
        "origin": SOURCES["tradingview_bandwidth"],
    },
    "release_150_p20_min5_window3": {
        "lookback": 150, "percentile_max": 20.0, "min_squeeze_bars": 5,
        "release_window": 3, "mode": "breakout_after_squeeze",
        "origin": SOURCES["tradingview_bandwidth"],
    },
    "deep_release_125_p10_min1_window5": {
        "lookback": 125, "percentile_max": 10.0, "min_squeeze_bars": 1,
        "release_window": 5, "mode": "deep contraction then release",
        "origin": SOURCES["fidelity_bandwidth"],
    },
}


MANAGEMENT_PROFILES = {
    "canonical_no_overlay": {
        "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
    },
    "disabled_live_global_trail": {
        "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
        "trailing_atr": 1.5, "trailing_activate_atr": 1.0,
    },
    "continuation_wide_trail": {
        "atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
        "trailing_atr": 2.5, "trailing_activate_atr": 1.0,
    },
    "balanced_static": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
    },
    "wide_static": {
        "atr_sl": 2.0, "atr_tp": 6.0, "max_hold": 60,
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn}, **profile, **costs)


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


def _exact_funnel(candles, lookback=150, percentile_max=20.0,
                  min_squeeze_bars=5):
    closes, bandwidth, upper, lower = _band_components(candles)
    flags = _squeeze_flags(bandwidth, lookback, percentile_max)
    counts = Counter()
    squeeze_bars = 0
    consumed = False
    for i in range(len(candles)):
        flag = flags[i]
        if flag is None:
            counts["WARMUP"] += 1
            continue
        if not flag:
            counts["NOT_SQUEEZE"] += 1
            squeeze_bars = 0
            consumed = False
            continue
        squeeze_bars += 1
        if squeeze_bars < min_squeeze_bars:
            counts["SQUEEZE_TOO_SHORT"] += 1
            continue
        if consumed:
            counts["EPISODE_ALREADY_CONSUMED"] += 1
            continue
        if bandwidth[i] <= bandwidth[i - 1]:
            counts["NOT_EXPANDING"] += 1
            continue
        if closes[i] > upper[i]:
            counts["RAW_BUY"] += 1
            consumed = True
        elif closes[i] < lower[i]:
            counts["RAW_SELL"] += 1
            consumed = True
        else:
            counts["PRICE_INSIDE_BANDS"] += 1
    return {"classified_bars": len(candles), "counts": dict(counts)}


def _execution_summary(result):
    return {
        "fresh_signals": result["fresh_theoretical_signals"],
        "fresh_trade_opens": result["fresh_trades_opened"],
        "fresh_opportunity_loss_pct": result["fresh_opportunity_loss_pct"],
        "fresh_reasons": result["fresh_reasons"],
    }


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    baseline = MANAGEMENT_PROFILES["canonical_no_overlay"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        signal_rows.append({
            "name": name, "definition": VARIANT_META[name],
            "metrics": common._metrics(
                _run(signal_fn, baseline, RANGES["train"]))})
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_bb_squeeze,
        atr_sl=1.0, atr_tp=4.5, max_hold=40)
    legacy = common._metrics(
        _run(_legacy_python_proxy, baseline, RANGES["train"]))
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
        "contract_status": "RESEARCH_ENGINE_CORRECTED_TO_LIVE_STATE_MACHINE",
        "engine_correction": {
            "removed_proxy": "40-bar absolute minimum width plus 20-bar price channel",
            "live_contract": (
                "150-bar BandWidth percentile, 20th percentile, 5 consecutive "
                "squeeze bars, expansion, outside close, one-shot per episode"),
            "legacy_proxy_train": legacy,
        },
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "live_filter_funnel_full_dataset": _exact_funnel(candles),
        "execution_audit": {
            "exact_signal_canonical_management": _execution_summary(execution),
            "note": "same-close/no-trailing blocker diagnostic; performance uses next-open",
        },
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "the EA state begins when attached; the backtest reconstructs state from warmup history",
            "OHLC cannot reproduce the tick path of the global trailing overlay",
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
            "name": name, "params": profile,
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
