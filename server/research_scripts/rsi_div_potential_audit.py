#!/usr/bin/env python3
"""Audit staged RSI_DIV: lag fisso live contro swing/pivot confermati."""
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/rsi_div_potential_audit_v1.json"
STRATEGY = "RSI_DIV"
TIMEFRAMES = ("1h", "4h")
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15

SOURCES = {
    "tradingview_rsi_divergence": "https://www.tradingview.com/support/solutions/43000589127-rsi-divergence-indicator/",
    "technical_rules_reality_check": "https://doi.org/10.1016/j.ijforecast.2010.09.001",
    "wilder_rsi_reference": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI",
}


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder(candles)
        return cache["series"][i]
    return signal


def _fixed_lag_signal(lag, low_threshold, high_threshold):
    def build(candles):
        rsi = bt.rsi_series([bar["close"] for bar in candles], 14)
        out = [0] * len(candles)
        for i in range(lag, len(candles)):
            if rsi[i] is None or rsi[i - lag] is None:
                continue
            if (candles[i]["low"] < candles[i - lag]["low"]
                    and rsi[i] > rsi[i - lag] and rsi[i] < low_threshold):
                out[i] = 1
            elif (candles[i]["high"] > candles[i - lag]["high"]
                  and rsi[i] < rsi[i - lag] and rsi[i] > high_threshold):
                out[i] = -1
        return out
    return _cached_builder(build)


def _is_pivot(values, i, left, right, low):
    if i < left or i + right >= len(values) or values[i] is None:
        return False
    peers = values[i - left:i] + values[i + 1:i + right + 1]
    peers = [value for value in peers if value is not None]
    if len(peers) != left + right:
        return False
    return values[i] < min(peers) if low else values[i] > max(peers)


def _pivot_divergence_signal(left=2, right=2, anchor="price",
                             low_threshold=40, high_threshold=60):
    """Segnale emesso solo quando il pivot e' confermato da `right` barre."""
    def build(candles):
        lows = [bar["low"] for bar in candles]
        highs = [bar["high"] for bar in candles]
        rsi = bt.rsi_series([bar["close"] for bar in candles], 14)
        out = [0] * len(candles)
        previous_low = previous_high = None
        for i in range(left + right, len(candles)):
            pivot_i = i - right
            low_values = lows if anchor == "price" else rsi
            high_values = highs if anchor == "price" else rsi
            if _is_pivot(low_values, pivot_i, left, right, True):
                if (previous_low is not None and rsi[pivot_i] is not None
                        and rsi[previous_low] is not None
                        and lows[pivot_i] < lows[previous_low]
                        and rsi[pivot_i] > rsi[previous_low]
                        and rsi[pivot_i] < low_threshold):
                    out[i] = 1
                previous_low = pivot_i
            if _is_pivot(high_values, pivot_i, left, right, False):
                if (previous_high is not None and rsi[pivot_i] is not None
                        and rsi[previous_high] is not None
                        and highs[pivot_i] > highs[previous_high]
                        and rsi[pivot_i] < rsi[previous_high]
                        and rsi[pivot_i] > high_threshold and out[i] == 0):
                    out[i] = -1
                previous_high = pivot_i
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    "current_fixed_lag7_40_60": bt.sig_rsi_div,
    "fixed_lag14_35_65": _fixed_lag_signal(14, 35, 65),
    "price_pivot_2_2_40_60": _pivot_divergence_signal(2, 2, "price"),
    "price_pivot_3_3_40_60": _pivot_divergence_signal(3, 3, "price"),
    "rsi_pivot_2_2_40_60": _pivot_divergence_signal(2, 2, "rsi"),
}

VARIANT_META = {
    "current_fixed_lag7_40_60": "live NEXUS parity baseline; fixed bars, not swing pivots",
    "fixed_lag14_35_65": "predeclared longer/stricter fixed-lag sensitivity",
    "price_pivot_2_2_40_60": "regular divergence on confirmed price pivots",
    "price_pivot_3_3_40_60": "slower confirmed price-pivot sensitivity",
    "rsi_pivot_2_2_40_60": "regular divergence on confirmed RSI pivots",
}

MANAGEMENT_PROFILES = {
    "canonical_no_overlay": {"atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40},
    "live_trailing_overlay": {"atr_sl": 1.0, "atr_tp": 4.5, "max_hold": 40,
                              "trailing_atr": 1.5, "trailing_activate_atr": 1.0},
    "balanced_reversal": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 30},
    "tight_reversal": {"atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 20},
}


def _run(timeframe, signal_fn, profile, bar_range, costs=COSTS):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=timeframe,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range,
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


def run_audit():
    datasets = {}
    signal_rows = []
    execution = {}
    baseline = MANAGEMENT_PROFILES["canonical_no_overlay"]
    for timeframe in TIMEFRAMES:
        candles, source = bt._fetch_real("XAUUSD", timeframe, require_real=True)
        datasets[timeframe] = {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "role": "canonical" if timeframe == "1h" else "longer-time-span sensitivity",
        }
        for name, signal_fn in SIGNAL_VARIANTS.items():
            signal_rows.append({
                "name": f"{timeframe}|{name}", "timeframe": timeframe,
                "signal": name, "definition": VARIANT_META[name],
                "metrics": common._metrics(
                    _run(timeframe, signal_fn, baseline, RANGES["train"]))})
        diag = ea.execution_audit(
            STRATEGY, timeframe, signal_override=bt.sig_rsi_div,
            atr_sl=1.0, atr_tp=4.5, max_hold=40)
        execution[timeframe] = {
            "fresh_signals": diag["fresh_theoretical_signals"],
            "fresh_trade_opens": diag["fresh_trades_opened"],
            "fresh_opportunity_loss_pct": diag["fresh_opportunity_loss_pct"],
            "fresh_reasons": diag["fresh_reasons"],
        }
    selected = _select(signal_rows)
    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "start_equity_eur": START_EQUITY, "datasets": datasets,
        "contract_status": "LIVE_PARITY_OK_BUT_FIXED_LAG_IS_NOT_SWING_DIVERGENCE",
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES, "signal_train": signal_rows,
        "selected_candidate_on_train_only": selected,
        "baseline_execution_audit": execution,
        "limitations": [
            "the canonical H1 frozen snapshot spans only a few months",
            "H4 is a time-span sensitivity and cannot replace the live H1 contract",
            "confirmed pivots delay entry by right-bars but do not use future data",
            "OHLC bars cannot determine intrabar path when stop and target are both touched",
        ],
    }
    if selected is None:
        positives = [row["name"] for row in signal_rows
                     if (row["metrics"]["profit_factor"] or 0.0) > 1.0
                     and row["metrics"]["expectancy_r"] > 0.0]
        artifact["positive_but_ineligible_train_candidates"] = positives
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TRAIN_SAMPLE_NO_HOLDOUT_OPENED"
            if positives else "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE")
        return artifact

    timeframe, signal_name = selected.split("|", 1)
    signal_fn = SIGNAL_VARIANTS[signal_name]
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        management_rows.append({
            "name": name, "params": profile,
            "metrics": common._metrics(
                _run(timeframe, signal_fn, profile, RANGES["train"]))})
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact
    profile = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(
        _run(timeframe, signal_fn, profile, RANGES["validation"]))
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
        _run(timeframe, signal_fn, profile, RANGES["test"]))
    artifact["stress"] = common._metrics(
        _run(timeframe, signal_fn, profile, RANGES["test"], STRESS))
    artifact["test_failures"] = common._test_failures(artifact["test"], artifact["stress"])
    artifact["verdict"] = (
        "FAIL_TEST_EDGE" if artifact["test_failures"]
        else "PROVISIONAL_PASS_REQUIRES_LONG_H1_REPLICATION")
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
