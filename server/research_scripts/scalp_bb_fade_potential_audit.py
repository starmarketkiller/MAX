#!/usr/bin/env python3
"""Audit sequenziale di SCALP_BB_FADE e challenger Bollinger ufficiali.

La strategia e' research-only e manca uno storico M15/M30 lungo. Il run H4 e'
quindi un proxy per la famiglia di segnale, non una promozione live. TRAIN
seleziona segnale e gestione; VALIDATION decide se il TEST puo' essere aperto.
"""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea


OUT_PATH = "server/data_cache/scalp_bb_fade_potential_audit_v1.json"
STRATEGY = "SCALP_BB_FADE"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15

SOURCES = {
    "official_bollinger_rules": "https://www.bollingerbands.com/bollinger-band-rules",
    "official_bollinger_definition": "https://www.bollingerbands.com/bollinger-bands",
    "gold_intraday_robustness": "https://doi.org/10.1016/j.intfin.2021.101481",
}

VARIANT_META = {
    "current_same_band_reentry_20_2": {
        "period": 20, "deviations": 2.0,
        "origin": "current NEXUS research baseline",
        "note": "previous close is compared with the current bar band",
    },
    "true_reentry_20_2": {
        "period": 20, "deviations": 2.0,
        "origin": SOURCES["official_bollinger_rules"],
        "note": "previous close uses previous band; current close uses current band",
    },
    "true_reentry_10_1_9": {
        "period": 10, "deviations": 1.9,
        "origin": SOURCES["official_bollinger_rules"],
    },
    "true_reentry_50_2_1": {
        "period": 50, "deviations": 2.1,
        "origin": SOURCES["official_bollinger_rules"],
    },
    "true_reentry_20_2_adx_below_25": {
        "period": 20, "deviations": 2.0, "adx_max": 25.0,
        "origin": SOURCES["official_bollinger_rules"],
        "note": "predeclared range-regime hypothesis from the official band-walk warning",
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


def _bands(closes, period, deviations, i):
    middle = bt.sma(closes, period, i)
    std = bt._std(closes, period, i)
    if middle is None or std is None or std == 0:
        return None
    return middle, middle + deviations * std, middle - deviations * std


def _true_reentry_signal(period=20, deviations=2.0, adx_max=None):
    def build(candles):
        closes = [bar["close"] for bar in candles]
        adx = bt.adx_series(candles, 14) if adx_max is not None else None
        out = [0] * len(candles)
        for i in range(1, len(candles)):
            previous = _bands(closes, period, deviations, i - 1)
            current = _bands(closes, period, deviations, i)
            if previous is None or current is None:
                continue
            if adx is not None and (adx[i] is None or adx[i] >= adx_max):
                continue
            _, prev_upper, prev_lower = previous
            _, upper, lower = current
            if closes[i - 1] < prev_lower and closes[i] > lower:
                out[i] = 1
            elif closes[i - 1] > prev_upper and closes[i] < upper:
                out[i] = -1
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    "current_same_band_reentry_20_2": bt.sig_scalp_bb_fade,
    "true_reentry_20_2": _true_reentry_signal(20, 2.0),
    "true_reentry_10_1_9": _true_reentry_signal(10, 1.9),
    "true_reentry_50_2_1": _true_reentry_signal(50, 2.1),
    "true_reentry_20_2_adx_below_25": _true_reentry_signal(20, 2.0, 25.0),
}


def _mean_target_sltp(sl_atr, period=20):
    """SL ATR e target statico alla media centrale nota all'ingresso."""
    def sltp(candles, ind, i, direction, entry, atr):
        closes = [bar["close"] for bar in candles]
        target = bt.sma(closes, period, i)
        if target is None or (direction == 1 and target <= entry) or (
                direction == -1 and target >= entry):
            return None
        return entry - direction * sl_atr * atr, target
    return sltp


MANAGEMENT_PROFILES = {
    "historical_generic_atr": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40},
        "sltp_override": None,
    },
    "tight_scalp_atr": {
        "management": {"atr_sl": 1.0, "atr_tp": 1.5, "max_hold": 12},
        "sltp_override": None,
    },
    "middle_band_target_sl_1atr": {
        "management": {"atr_sl": 1.0, "atr_tp": 3.0, "max_hold": 20},
        "sltp_override": _mean_target_sltp(1.0),
    },
    "middle_band_target_sl_1_5atr": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 20},
        "sltp_override": _mean_target_sltp(1.5),
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS):
    kwargs = dict(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range,
        signal_overrides={STRATEGY: signal_fn}, **costs,
        **profile["management"])
    if profile["sltp_override"] is not None:
        kwargs["sltp_overrides"] = {STRATEGY: profile["sltp_override"]}
    return bt.run_backtest(**kwargs)


def _r_stats(trades):
    rs = [float(trade.get("r", 0.0)) for trade in trades]
    positive = sum(value for value in rs if value > 0)
    negative = abs(sum(value for value in rs if value < 0))
    return {
        "trades": len(rs),
        "expectancy_r": round(sum(rs) / len(rs), 3) if rs else 0.0,
        "profit_factor_r": round(positive / negative, 2) if negative else None,
    }


def _metrics(result):
    trades = result["trade_list"]
    return {
        "data_source": result["data_source"], "trades": result["trades"],
        "profit_factor": result["profit_factor"],
        "expectancy_r": result["expectancy_r"], "return_pct": result["return_pct"],
        "max_dd_pct": result["max_dd_pct"], "win_rate": result["win_rate"],
        "by_side": {side: _r_stats([t for t in trades if t["side"] == side])
                    for side in ("BUY", "SELL")},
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
    baseline_profile = MANAGEMENT_PROFILES["historical_generic_atr"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        result = _run(signal_fn, baseline_profile, RANGES["train"])
        signal_rows.append({"name": name, "definition": VARIANT_META[name],
                            "metrics": _metrics(result)})
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME,
        signal_override=SIGNAL_VARIANTS["current_same_band_reentry_20_2"],
        atr_sl=1.5, atr_tp=3.0)
    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "timeframe_role": "research proxy; not intended M15/M30",
        "start_equity_eur": START_EQUITY,
        "dataset": {"source": source, "bars": len(candles),
                    "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"]},
        "contract_status": "RESEARCH_ONLY_SIGNAL_AND_EXIT_CONTRACT_AMBIGUOUS",
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES, "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "baseline_execution_audit": {
            "fresh_signals": execution["fresh_theoretical_signals"],
            "fresh_trade_opens": execution["fresh_trades_opened"],
            "fresh_opportunity_loss_pct": execution["fresh_opportunity_loss_pct"],
            "fresh_reasons": execution["fresh_reasons"],
        },
        "contract_findings": [
            "current code compares previous close to the current bar band, not the previous band",
            "strategy promises a snap-back to the mean but historically exits at a generic ATR target",
            "official guidance says band tags are not signals and prices can walk the band in trends",
        ],
        "engine_limitations": [
            "no long frozen M15/M30 dataset is present; H4 is only a proxy",
            "SCALP_BB_FADE has no live MQL5 implementation to parity-check",
        ],
    }
    if selected_signal is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE_ON_H4_PROXY"
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        result = _run(signal_fn, profile, RANGES["train"])
        definition = dict(profile["management"])
        definition["structural_middle_band_target"] = profile["sltp_override"] is not None
        management_rows.append({"name": name, "params": definition,
                                "metrics": _metrics(result)})
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE_ON_H4_PROXY"
        return artifact

    profile = MANAGEMENT_PROFILES[selected_management]
    validation = _metrics(_run(signal_fn, profile, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    artifact["test"] = _metrics(_run(signal_fn, profile, RANGES["test"]))
    artifact["stress"] = _metrics(
        _run(signal_fn, profile, RANGES["test"], costs=STRESS))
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
