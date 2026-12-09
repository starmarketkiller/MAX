#!/usr/bin/env python3
"""Audit staged D1 di ADX_RSI e challenger DMI/RSI di Wilder."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/adx_rsi_potential_audit_v1.json"
STRATEGY = "ADX_RSI"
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
    "mql5_iadx": "https://www.mql5.com/en/docs/indicators/iadx",
    "fidelity_dmi": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/DMI"),
    "fidelity_rsi": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/RSI"),
    "commodity_trend_following": "https://doi.org/10.1016/j.jbankfin.2009.08.004",
    "precious_metals_data_snooping": (
        "https://www.businessperspectives.org/index.php/journals?controller="
        "pdfview&item_id=3730&task=download"),
}


def _adx_rsi_signal(adx_threshold=20.0, use_rsi=True, require_di=False,
                    di_cross=False):
    def signal(candles, ind, i):
        if i < 1:
            return 0
        e50, e50p = ind["ema50"][i], ind["ema50"][i - 1]
        adx, rsi = ind["adx"][i], ind["rsi"][i]
        plus, minus = ind["plus_di"][i], ind["minus_di"][i]
        plus_p, minus_p = ind["plus_di"][i - 1], ind["minus_di"][i - 1]
        if None in (e50, e50p, adx, rsi) or adx < adx_threshold:
            return 0
        close = ind["close"][i]
        trend_up = e50 > e50p
        long_ok = trend_up and close > e50
        short_ok = not trend_up and close < e50
        if require_di or di_cross:
            if None in (plus, minus):
                return 0
            long_ok = long_ok and plus > minus
            short_ok = short_ok and minus > plus
        if di_cross:
            if None in (plus_p, minus_p):
                return 0
            long_ok = long_ok and plus_p <= minus_p
            short_ok = short_ok and minus_p <= plus_p
        if use_rsi:
            if long_ok and 45 < rsi < 65:
                return 1
            if short_ok and 35 < rsi < 55:
                return -1
            return 0
        if long_ok:
            return 1
        if short_ok:
            return -1
        return 0
    return signal


def _direction_only(signal_fn, direction):
    """Ablation direzionale emersa dal breakdown BUY/SELL del TRAIN."""
    def signal(candles, ind, i):
        value = signal_fn(candles, ind, i)
        return value if value == direction else 0
    return signal


SIGNAL_VARIANTS = {
    "current_adx20_ema50_rsi_ranges": bt.sig_adx_rsi,
    "wilder_adx25_ema50_rsi_ranges": _adx_rsi_signal(adx_threshold=25.0),
    "dmi_state20_ema50_rsi_ranges": _adx_rsi_signal(
        adx_threshold=20.0, require_di=True),
    "dmi_cross25_ema50_rsi_ranges": _adx_rsi_signal(
        adx_threshold=25.0, di_cross=True),
    "adx20_ema50_no_rsi": _adx_rsi_signal(
        adx_threshold=20.0, use_rsi=False),
    "train_discovered_current_long_only": _direction_only(bt.sig_adx_rsi, 1),
}

VARIANT_META = {
    "current_adx20_ema50_rsi_ranges": (
        "live parity baseline: ADX strength + EMA50 slope + RSI trend ranges"),
    "wilder_adx25_ema50_rsi_ranges": (
        "same contract with the conventional strong-trend threshold 25"),
    "dmi_state20_ema50_rsi_ranges": (
        "adds +DI/-DI direction to ADX strength; state condition"),
    "dmi_cross25_ema50_rsi_ranges": (
        "Wilder/Fidelity DI crossover event with ADX 25 and NEXUS RSI ranges"),
    "adx20_ema50_no_rsi": (
        "RSI ablation to measure whether the internal band is suppressing edge"),
    "train_discovered_current_long_only": (
        "single side ablation frozen after the planned TRAIN BUY/SELL breakdown; "
        "no holdout was inspected"),
}


MANAGEMENT_PROFILES = {
    "canonical_no_overlay": {
        "atr_sl": 1.0, "atr_tp": 10.0, "max_hold": 40,
    },
    "profile_ema200_be": {
        "atr_sl": 1.0, "atr_tp": 10.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "breakeven_r": 1.5,
    },
    "live_profile_full": {
        "atr_sl": 1.0, "atr_tp": 10.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "breakeven_r": 1.5, "trailing_atr": 2.5,
        "trailing_activate_atr": 1.0,
    },
    "wide_no_ema200": {
        "atr_sl": 1.0, "atr_tp": 10.0, "max_hold": 40,
        "breakeven_r": 1.5, "trailing_atr": 2.5,
        "trailing_activate_atr": 1.0,
    },
    "balanced_static": {
        "atr_sl": 2.0, "atr_tp": 4.0, "max_hold": 40,
    },
    "historical_generic": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode="next_open",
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


def _internal_filter_funnel(candles):
    """Una sola causa per ogni barra con indicatori maturi, in ordine live."""
    ind = bt._prep(candles)
    counts = Counter()
    for i in range(1, len(candles)):
        values = (ind["ema50"][i], ind["ema50"][i - 1],
                  ind["rsi"][i], ind["adx"][i])
        if any(value is None for value in values):
            counts["WARMUP"] += 1
            continue
        e50, e50p, rsi, adx = values
        if adx < 20.0:
            counts["ADX_BELOW_20"] += 1
            continue
        close = ind["close"][i]
        trend_up = e50 > e50p
        if (trend_up and close <= e50) or (not trend_up and close >= e50):
            counts["PRICE_NOT_ALIGNED_WITH_EMA50"] += 1
            continue
        if ((trend_up and not 45 < rsi < 65)
                or (not trend_up and not 35 < rsi < 55)):
            counts["RSI_OUTSIDE_TREND_RANGE"] += 1
            continue
        counts["RAW_BUY" if trend_up else "RAW_SELL"] += 1
    mature = sum(value for key, value in counts.items() if key != "WARMUP")
    return {"mature_bars": mature, "counts": dict(counts)}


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

    raw_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_adx_rsi,
        atr_sl=1.0, atr_tp=10.0, max_hold=40)
    profile_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_adx_rsi,
        htf_filter=True, trend_period=200, trend_ma_type="ema",
        atr_sl=1.0, atr_tp=10.0, max_hold=40)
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
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": (
            "LIVE_SIGNAL_PARITY_VERIFIED_AFTER_WILDER_ADX_SEED_FIX"),
        "indicator_fix": (
            "first ADX moved from index 2p to 2p-1 and the skipped DX at 2p "
            "is now included; +DI/-DI are retained for sourced challengers"),
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "train_discovery_note": (
            "the long-only candidate was added after the planned TRAIN side "
            "decomposition; validation and test were still sealed"),
        "internal_filter_funnel_full_dataset": _internal_filter_funnel(candles),
        "execution_audit": {
            "raw_no_ema200": _execution_summary(raw_execution),
            "profile_ema200_no_management": _execution_summary(profile_execution),
            "note": "same-close/no-trailing diagnostic; performance uses next-open",
        },
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "same-timeframe EMA200 is a trend gate, not a true higher-timeframe feed",
            "OHLC cannot reproduce tick ordering of breakeven and trailing updates",
            "re-warmed holdout indicators intentionally discard pre-window history",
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
