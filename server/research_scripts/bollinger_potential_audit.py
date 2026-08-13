#!/usr/bin/env python3
"""Audit staged D1 di BOLLINGER e challenger documentati.

Il segnale e la gestione vengono selezionati soltanto sul TRAIN. VALIDATION e
TEST restano sigillati fino al superamento del gate precedente.
"""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/bollinger_potential_audit_v1.json"
STRATEGY = "BOLLINGER"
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
    "john_bollinger_rules": (
        "https://www.bollingerbands.com/bollinger-band-rules"),
    "john_bollinger_definition": (
        "https://www.bollingerbands.com/bollinger-bands"),
    "tradingview_percent_b": (
        "https://www.tradingview.com/support/solutions/43000501971-"
        "bollinger-bands-b-b/"),
    "tradingview_strategy": (
        "https://www.tradingview.com/support/solutions/43000589104-"
        "bollinger-bands-strategy/"),
    "fidelity_bollinger": (
        "https://www.fidelity.com/learning-center/trading-investing/"
        "technical-analysis/technical-indicator-guide/bollinger-bands"),
}


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder(candles)
        return cache["series"][i]
    return signal


def _bands(closes, period, deviations, i):
    middle = bt.sma(closes, period, i)
    std = bt._std(closes, period, i)
    if middle is None or std is None or std == 0:
        return None
    return middle, middle + deviations * std, middle - deviations * std


def _reentry_signal(period=20, deviations=2.0, trend_period=None):
    """Rientro: ogni close viene confrontato con la propria banda temporale."""
    def build(candles):
        closes = [bar["close"] for bar in candles]
        trend = bt.ema_series(closes, trend_period) if trend_period else None
        out = [0] * len(candles)
        for i in range(1, len(candles)):
            previous = _bands(closes, period, deviations, i - 1)
            current = _bands(closes, period, deviations, i)
            if previous is None or current is None:
                continue
            _, prev_upper, prev_lower = previous
            _, upper, lower = current
            long_event = closes[i - 1] <= prev_lower and closes[i] > lower
            short_event = closes[i - 1] >= prev_upper and closes[i] < upper
            if trend is not None:
                if trend[i] is None:
                    continue
                long_event = long_event and closes[i] > trend[i]
                short_event = short_event and closes[i] < trend[i]
            if long_event:
                out[i] = 1
            elif short_event:
                out[i] = -1
        return out
    return _cached_builder(build)


def _continuation_signal(period=20, deviations=2.0):
    """Evento di prima chiusura fuori banda, nella direzione del breakout."""
    def build(candles):
        closes = [bar["close"] for bar in candles]
        out = [0] * len(candles)
        for i in range(1, len(candles)):
            previous = _bands(closes, period, deviations, i - 1)
            current = _bands(closes, period, deviations, i)
            if previous is None or current is None:
                continue
            _, prev_upper, prev_lower = previous
            _, upper, lower = current
            if closes[i - 1] <= prev_upper and closes[i] > upper:
                out[i] = 1
            elif closes[i - 1] >= prev_lower and closes[i] < lower:
                out[i] = -1
        return out
    return _cached_builder(build)


def _direction_only(signal_fn, direction):
    """Ablation direzionale emersa dal breakdown BUY/SELL del TRAIN."""
    def signal(candles, ind, i):
        value = signal_fn(candles, ind, i)
        return value if value == direction else 0
    return signal


SIGNAL_VARIANTS = {
    "live_reentry_20_2": bt.sig_bollinger,
    "short_reentry_10_1_9": _reentry_signal(10, 1.9),
    "long_reentry_50_2_1": _reentry_signal(50, 2.1),
    "trend_aligned_reentry_20_2_ema200": _reentry_signal(20, 2.0, 200),
    "outside_continuation_20_2": _continuation_signal(20, 2.0),
    "train_discovered_live_long_only": _direction_only(bt.sig_bollinger, 1),
}

VARIANT_META = {
    "live_reentry_20_2": {
        "period": 20, "deviations": 2.0, "mode": "reentry",
        "origin": "current NEXUS live contract",
    },
    "short_reentry_10_1_9": {
        "period": 10, "deviations": 1.9, "mode": "reentry",
        "origin": SOURCES["john_bollinger_rules"],
    },
    "long_reentry_50_2_1": {
        "period": 50, "deviations": 2.1, "mode": "reentry",
        "origin": SOURCES["john_bollinger_rules"],
    },
    "trend_aligned_reentry_20_2_ema200": {
        "period": 20, "deviations": 2.0, "mode": "reentry",
        "trend": "EMA200 direction at signal close",
        "origin": SOURCES["tradingview_percent_b"],
    },
    "outside_continuation_20_2": {
        "period": 20, "deviations": 2.0, "mode": "continuation",
        "origin": SOURCES["john_bollinger_rules"],
        "note": "tests whether the live strategy reverses a sourced continuation setup",
    },
    "train_discovered_live_long_only": {
        "period": 20, "deviations": 2.0, "mode": "reentry_long_only",
        "origin": "planned TRAIN BUY/SELL decomposition of current NEXUS contract",
        "note": "frozen before validation; no holdout was inspected",
    },
}


def _band_exit(target):
    """Uscita dinamica a SMA20 o banda opposta; il livello usa solo la barra i."""
    if target not in ("middle", "opposite"):
        raise ValueError("target banda non supportato")

    def exit_fn(candles, ind, i, pos):
        bands = _bands(ind["close"], 20, 2.0, i)
        if bands is None:
            return None
        middle, upper, lower = bands
        level = middle if target == "middle" else (upper if pos["dir"] == 1 else lower)
        if pos["dir"] == 1 and level > pos["entry"] and candles[i]["high"] >= level:
            return f"{target.upper()}_BAND", level
        if pos["dir"] == -1 and level < pos["entry"] and candles[i]["low"] <= level:
            return f"{target.upper()}_BAND", level
        return None
    return exit_fn


MANAGEMENT_PROFILES = {
    "canonical_static": {
        "management": {"atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 40},
        "exit_override": None,
    },
    "live_overlay_trail": {
        "management": {
            "atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 40,
            "trailing_atr": 1.5, "trailing_activate_atr": 1.0,
        },
        "exit_override": None,
    },
    "middle_band_target_sl1": {
        "management": {"atr_sl": 1.0, "atr_tp": 10.0, "max_hold": 40},
        "exit_override": _band_exit("middle"),
    },
    "opposite_band_target_sl1": {
        "management": {"atr_sl": 1.0, "atr_tp": 10.0, "max_hold": 40},
        "exit_override": _band_exit("opposite"),
    },
    "historical_generic": {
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
        kwargs["position_exit_overrides"] = {
            STRATEGY: profile["exit_override"]}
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


def _signal_census(candles):
    closes = [bar["close"] for bar in candles]
    counts = Counter()
    for i in range(1, len(candles)):
        previous = _bands(closes, 20, 2.0, i - 1)
        current = _bands(closes, 20, 2.0, i)
        if previous is None or current is None:
            counts["WARMUP"] += 1
            continue
        _, prev_upper, prev_lower = previous
        _, upper, lower = current
        if closes[i - 1] <= prev_lower and closes[i] > lower:
            counts["REENTRY_BUY"] += 1
        elif closes[i - 1] >= prev_upper and closes[i] < upper:
            counts["REENTRY_SELL"] += 1
        elif closes[i] < lower:
            counts["OUTSIDE_LOWER"] += 1
        elif closes[i] > upper:
            counts["OUTSIDE_UPPER"] += 1
        else:
            counts["INSIDE_NO_REENTRY"] += 1
    return {"classified_bars": len(candles) - 1, "counts": dict(counts)}


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    baseline = MANAGEMENT_PROFILES["canonical_static"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        signal_rows.append({
            "name": name, "definition": VARIANT_META[name],
            "metrics": common._metrics(
                _run(signal_fn, baseline, RANGES["train"]))})
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_bollinger,
        atr_sl=1.0, atr_tp=2.0, max_hold=40)
    timing_sensitivity = {
        "legacy_same_close_train": common._metrics(
            _run(bt.sig_bollinger, baseline, RANGES["train"],
                 entry_mode="same_close")),
        "live_feasible_next_open_train": next(
            row["metrics"] for row in signal_rows
            if row["name"] == "live_reentry_20_2"),
    }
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
            "LIVE_SIGNAL_PARITY_VERIFIED; NEXT_OPEN_ENTRY_USED"),
        "parity_contract": {
            "bands": "SMA20 +/- 2 population standard deviations",
            "signal": "Python i/i-1 == MQL5 closed-bar shifts 1/2",
            "entry": "next bar open proxy; live EA fills on first executable tick",
            "live_profile": "SL1 ATR, TP2 ATR, no HTF/BE; global trail 1.5 ATR activates at 1 ATR",
        },
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "train_discovery_note": (
            "the long-only candidate was added after the planned TRAIN side "
            "decomposition; validation and test were still sealed"),
        "entry_timing_sensitivity_train_only": timing_sensitivity,
        "signal_census_full_dataset": _signal_census(candles),
        "execution_audit": {
            "canonical_no_overlay": _execution_summary(execution),
            "note": (
                "same-close diagnostic without trailing; performance results use next-open"),
        },
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "OHLC cannot resolve stop/target/trailing order when multiple levels are touched",
            "the live global trail is only a bar-based approximation here",
            "holdout indicators are re-warmed independently to keep windows sealed",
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
                "dynamic_band_exit": profile["exit_override"] is not None,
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
        artifact["verdict"] = (
            "PROVISIONAL_EDGE_PASS_RISK_AND_BROKER_GATES_REQUIRED")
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
