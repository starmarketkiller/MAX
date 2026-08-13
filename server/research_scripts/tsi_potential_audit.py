#!/usr/bin/env python3
"""Audit TSI D1 con baseline fedele e challenger documentati sul web.

Le fonti esterne forniscono definizioni e ipotesi, non evidenza trasferibile a
XAUUSD. Tutte le varianti sono quindi selezionate soltanto sul TRAIN e devono
superare VALIDATION prima che il TEST venga letto.
"""
import json
import os
import sys
from collections import Counter
from dataclasses import replace

sys.path.insert(0, "server")
import backtest as bt
import broker_feasibility as bf
from research_scripts import execution_audit as ea
from research_scripts.gold_risk_5_diagnostic import monte_carlo


OUT_PATH = "server/data_cache/tsi_potential_audit_v1.json"
STRATEGY = "TSI"
TIMEFRAME = "1d"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 30

SOURCES = {
    "active_trader_sd_tsi": "https://www.surinotes.com/research/articles/TSI_ActiveTrader0902.pdf",
    "thinkorswim_tsi_reference": "https://toslc.thinkorswim.com/center/reference/Tech-Indicators/studies-library/T-U/TrueStrengthIndex.html",
}

VARIANT_META = {
    "current_signal_cross_25_13_7": {
        "rule": "TSI crosses its EMA signal",
        "params": {"long": 25, "short": 13, "signal": 7},
        "origin": "current NEXUS baseline",
    },
    "zero_line_cross_25_13": {
        "rule": "TSI crosses the zero line",
        "params": {"long": 25, "short": 13},
        "origin": SOURCES["thinkorswim_tsi_reference"],
    },
    "signal_cross_zero_aligned_25_13_7": {
        "rule": "signal cross accepted only above zero for BUY/below zero for SELL",
        "params": {"long": 25, "short": 13, "signal": 7},
        "origin": SOURCES["active_trader_sd_tsi"],
    },
    "sd_tsi_39_5_5": {
        "rule": "TSI 39/5/5 cross, zero aligned, slopes agree in SD_TSI 39/13/3",
        "params": {"entry": [39, 5, 5], "sd_tsi": [39, 13, 3, 39, 13]},
        "origin": SOURCES["active_trader_sd_tsi"],
    },
}

MANAGEMENT_PROFILES = {
    "mt5_live_profile_bar_approx": {
        "atr_sl": 1.5, "atr_tp": 4.5, "breakeven_r": 1.0,
        "trailing_atr": 1.5, "trailing_activate_atr": 1.0,
        "allow_flip": False,
    },
    "profile_without_atr_overlay": {
        "atr_sl": 1.5, "atr_tp": 4.5, "breakeven_r": 1.0,
        "trailing_atr": 0.0, "trailing_activate_atr": 0.0,
        "allow_flip": False,
    },
    "historical_generic_management": {
        "atr_sl": 1.5, "atr_tp": 3.0, "breakeven_r": 0.0,
        "trailing_atr": 0.0, "trailing_activate_atr": 0.0,
        "allow_flip": False,
    },
    "live_profile_with_flip_hypothesis": {
        "atr_sl": 1.5, "atr_tp": 4.5, "breakeven_r": 1.0,
        "trailing_atr": 1.5, "trailing_activate_atr": 1.0,
        "allow_flip": True,
    },
}


def _ema(values, period):
    out = [None] * len(values)
    if not values:
        return out
    alpha = 2.0 / (period + 1.0)
    state = float(values[0])
    out[0] = state
    for i in range(1, len(values)):
        state = float(values[i]) * alpha + state * (1.0 - alpha)
        out[i] = state
    return out


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder([bar["close"] for bar in candles])
        return cache["series"][i]

    return signal


def _signal_cross(long_period=25, short_period=13, signal_period=7,
                  zero_aligned=False):
    def build(closes):
        tsi = bt.tsi_series(closes, long_period, short_period)
        signal = bt._tsi_signal_series(tsi, signal_period)
        out = [0] * len(closes)
        for i in range(1, len(closes)):
            if i < long_period * 3 or None in (tsi[i - 1], tsi[i], signal[i - 1], signal[i]):
                continue
            if tsi[i - 1] <= signal[i - 1] and tsi[i] > signal[i]:
                if not zero_aligned or tsi[i] > 0:
                    out[i] = 1
            elif tsi[i - 1] >= signal[i - 1] and tsi[i] < signal[i]:
                if not zero_aligned or tsi[i] < 0:
                    out[i] = -1
        return out
    return _cached_builder(build)


def _zero_line_cross(long_period=25, short_period=13):
    def build(closes):
        tsi = bt.tsi_series(closes, long_period, short_period)
        out = [0] * len(closes)
        for i in range(1, len(closes)):
            if i < long_period * 3 or tsi[i - 1] is None or tsi[i] is None:
                continue
            if tsi[i - 1] <= 0 < tsi[i]:
                out[i] = 1
            elif tsi[i - 1] >= 0 > tsi[i]:
                out[i] = -1
        return out
    return _cached_builder(build)


def _triple_tsi(closes, r=39, s=13, u=3):
    momentum = [0.0] + [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    numerator = _ema(_ema(_ema(momentum, r), s), u)
    denominator = _ema(_ema(_ema([abs(value) for value in momentum], r), s), u)
    return [
        100.0 * numerator[i] / denominator[i] if denominator[i] else 0.0
        for i in range(len(closes))
    ]


def _sd_tsi_signal():
    def build(closes):
        entry_tsi = bt.tsi_series(closes, 39, 5)
        entry_signal = bt._tsi_signal_series(entry_tsi, 5)
        trend_tsi = _triple_tsi(closes, 39, 13, 3)
        price_trend = _ema(_ema(closes, 39), 13)
        out = [0] * len(closes)
        for i in range(1, len(closes)):
            if i < 39 * 3 or None in (
                    entry_tsi[i - 1], entry_tsi[i],
                    entry_signal[i - 1], entry_signal[i]):
                continue
            tsi_slope = trend_tsi[i] - trend_tsi[i - 1]
            price_slope = price_trend[i] - price_trend[i - 1]
            sd_value = trend_tsi[i] if tsi_slope * price_slope > 0 else 0.0
            cross_up = entry_tsi[i - 1] <= entry_signal[i - 1] and entry_tsi[i] > entry_signal[i]
            cross_down = entry_tsi[i - 1] >= entry_signal[i - 1] and entry_tsi[i] < entry_signal[i]
            if cross_up and entry_tsi[i] > 0 and sd_value > 0:
                out[i] = 1
            elif cross_down and entry_tsi[i] < 0 and sd_value < 0:
                out[i] = -1
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    "current_signal_cross_25_13_7": _signal_cross(),
    "zero_line_cross_25_13": _zero_line_cross(),
    "signal_cross_zero_aligned_25_13_7": _signal_cross(zero_aligned=True),
    "sd_tsi_39_5_5": _sd_tsi_signal(),
}


def _run(signal_fn, management, bar_range, risk_pct=BASE_RISK_PCT, costs=COSTS):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=risk_pct,
        require_real_data=True, bar_range=bar_range, max_hold=40,
        htf_filter=True, trend_period=200, trend_ma_type="ema",
        signal_overrides={STRATEGY: signal_fn}, **costs, **management)


def _r_stats(trades):
    rs = [float(trade.get("r", 0.0)) for trade in trades]
    positive = sum(value for value in rs if value > 0)
    negative = abs(sum(value for value in rs if value < 0))
    return {
        "trades": len(rs),
        "expectancy_r": round(sum(rs) / len(rs), 3) if rs else 0.0,
        "sum_r": round(sum(rs), 2),
        "profit_factor_r": round(positive / negative, 2) if negative else None,
    }


def _metrics(result):
    trades = result["trade_list"]
    return {
        "data_source": result["data_source"], "trades": result["trades"],
        "profit_factor": result["profit_factor"], "expectancy_r": result["expectancy_r"],
        "return_pct": result["return_pct"], "max_dd_pct": result["max_dd_pct"],
        "win_rate": result["win_rate"], "avg_loss_mfe_r": result["avg_loss_mfe_r"],
        "near_miss_loss_pct": result["near_miss_loss_pct"],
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
        row["metrics"]["expectancy_r"],
        row["metrics"]["profit_factor"] or 0.0,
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


def _spec(volume_min):
    return replace(bf.XAUUSD_HIGH_LEVERAGE_001,
                   name=f"XAUUSD TSI 1:500 min={volume_min}",
                   volume_min=volume_min, volume_step=volume_min)


def _risk_sweep(signal_fn, management):
    rows = []
    for risk_pct in (1.0, 2.0, 3.0, 4.0, 5.0):
        train = _run(signal_fn, management, RANGES["train"], risk_pct)
        test = _run(signal_fn, management, RANGES["test"], risk_pct)
        stress = _run(signal_fn, management, RANGES["test"], risk_pct, STRESS)
        replay = bf.replay_trades(
            test["trade_list"], _spec(0.001), start_equity=START_EQUITY,
            round_up_below_min=True, max_trade_risk_pct=5.0)
        mc = monte_carlo(replay["trade_returns"])
        failures = []
        if train["max_dd_pct"] > 30.0: failures.append("train_dd")
        if test["max_dd_pct"] > 25.0: failures.append("test_dd")
        if (stress["profit_factor"] or 0.0) < 1.0: failures.append("stress_pf")
        if replay["executed_trades"] < MIN_TEST_TRADES: failures.append("test_sample")
        if mc and mc["p_lose_half_account_pct"] > 5.0: failures.append("mc_lose_half")
        rows.append({
            "risk_pct": risk_pct, "train": _metrics(train), "test": _metrics(test),
            "stress": _metrics(stress),
            "broker_replay": {k: v for k, v in replay.items() if k != "trade_returns"},
            "monte_carlo": mc, "failures": failures, "pass": not failures})
    return rows


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    baseline_management = MANAGEMENT_PROFILES["profile_without_atr_overlay"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        result = _run(signal_fn, baseline_management, RANGES["train"])
        signal_rows.append({"name": name, "definition": VARIANT_META[name],
                            "metrics": _metrics(result)})
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, htf_filter=True, trend_period=200,
        trend_ma_type="ema", atr_sl=1.5, atr_tp=4.5)
    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "timeframe": TIMEFRAME,
        "symbol": "XAUUSD", "start_equity_eur": START_EQUITY,
        "dataset": {"source": source, "bars": len(candles),
                    "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"]},
        "web_research_scope": "rule discovery only; no source performance is assumed to transfer to XAUUSD",
        "sources": SOURCES, "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "execution_audit": {
            "fresh_signals": execution["fresh_theoretical_signals"],
            "fresh_trade_opens": execution["fresh_trades_opened"],
            "fresh_opportunity_loss_pct": execution["fresh_opportunity_loss_pct"],
            "fresh_reasons": execution["fresh_reasons"],
            "trend_filter": execution["trend_filter"],
        },
        "engine_limitations": [
            "MT5 trailing is tick-based while Python is bar-close/OHLC",
            "SD_TSI challenger follows the published formulas but is not a native MT5 strategy yet",
            "broker contract fields remain assumptions until exported from the target broker",
        ],
    }
    if selected_signal is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE"
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = []
    for name, management in MANAGEMENT_PROFILES.items():
        result = _run(signal_fn, management, RANGES["train"])
        management_rows.append({"name": name, "params": management,
                                "metrics": _metrics(result)})
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact

    management = MANAGEMENT_PROFILES[selected_management]
    validation_raw = _run(signal_fn, management, RANGES["validation"])
    validation = _metrics(validation_raw)
    val_failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = val_failures
    if val_failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if val_failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    test_raw = _run(signal_fn, management, RANGES["test"])
    stress_raw = _run(signal_fn, management, RANGES["test"], costs=STRESS)
    artifact["test"] = _metrics(test_raw)
    artifact["stress"] = _metrics(stress_raw)
    artifact["broker_feasibility"] = {
        "min_001": bf.evaluate_trades(test_raw["trade_list"], _spec(0.01)),
        "min_0001": bf.evaluate_trades(test_raw["trade_list"], _spec(0.001)),
        "min_00001": bf.evaluate_trades(test_raw["trade_list"], _spec(0.0001)),
    }
    artifact["risk_sweep"] = _risk_sweep(signal_fn, management)
    artifact["verdict"] = (
        "PROVISIONAL_EDGE_INSUFFICIENT_TEST_SAMPLE"
        if artifact["test"]["trades"] < MIN_TEST_TRADES
        else "RESEARCH_PASS")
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
