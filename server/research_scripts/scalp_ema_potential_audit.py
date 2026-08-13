#!/usr/bin/env python3
"""Audit controllato di SCALP_EMA e di tre challenger pre-dichiarati.

SCALP_EMA e' research-only e non possiede ancora un contratto live MQL5. Il
repository non contiene inoltre uno storico M15/M30 congelato abbastanza lungo.
Questo audit usa quindi XAUUSD H4 soltanto come *proxy di ricerca* per capire se
la famiglia di segnale merita un successivo test intraday; non puo' promuovere
la strategia a live e non apre il TEST se la VALIDATION fallisce.

Le fonti web suggeriscono ipotesi da falsificare, non performance trasferibili:
la letteratura su Gold intraday trova i parametri piu' lunghi mediamente migliori
di quelli tradizionali, mentre altri risultati mostrano che l'edge puo' sparire
dopo costi e correzioni per data-snooping.
"""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea


OUT_PATH = "server/data_cache/scalp_ema_potential_audit_v1.json"
STRATEGY = "SCALP_EMA"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15

SOURCES = {
    "gold_intraday_ma": "https://doi.org/10.1016/j.intfin.2017.06.005",
    "precious_metals_data_snooping": (
        "https://www.businessperspectives.org/index.php/journals?"
        "controller=pdfview&item_id=3730&task=download"),
    "china_gold_intraday_robustness": "https://doi.org/10.1016/j.intfin.2021.101481",
    "vwap_ema_preprint": "https://ssrn.com/abstract=6650958",
}

VARIANT_META = {
    "current_ema_5_9_trend_20_rsi7": {
        "fast": 5, "slow": 9, "trend": 20, "rsi_period": 7,
        "rsi_gate": [25, 75], "origin": "current NEXUS research baseline",
    },
    "ema_5_9_trend_20_without_rsi": {
        "fast": 5, "slow": 9, "trend": 20, "rsi_period": None,
        "origin": "ablation of the current NEXUS baseline",
    },
    "longer_ema_10_30_trend_100": {
        "fast": 10, "slow": 30, "trend": 100, "rsi_period": None,
        "origin": SOURCES["gold_intraday_ma"],
        "note": "predeclared longer-parameter hypothesis; not a published optimum",
    },
    "longer_ema_20_50_trend_200": {
        "fast": 20, "slow": 50, "trend": 200, "rsi_period": None,
        "origin": SOURCES["gold_intraday_ma"],
        "note": "predeclared longer-parameter hypothesis; not a published optimum",
    },
}

MANAGEMENT_PROFILES = {
    "tight_scalp": {
        "atr_sl": 1.0, "atr_tp": 1.5, "max_hold": 12,
        "breakeven_r": 0.0, "trailing_atr": 0.0,
    },
    "tight_rr2": {
        "atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 16,
        "breakeven_r": 0.0, "trailing_atr": 0.0,
    },
    "historical_generic": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "breakeven_r": 0.0, "trailing_atr": 0.0,
    },
    "generic_with_be": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "breakeven_r": 1.0, "trailing_atr": 0.0,
    },
}


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder([bar["close"] for bar in candles])
        return cache["series"][i]

    return signal


def _ema_cross_signal(fast, slow, trend, rsi_period=None, rsi_gate=(25, 75)):
    """Cross confermato dalla EMA di regime, con RSI opzionale."""
    def build(closes):
        fast_s = bt.ema_series(closes, fast)
        slow_s = bt.ema_series(closes, slow)
        trend_s = bt.ema_series(closes, trend)
        rsi_s = bt.rsi_series(closes, rsi_period) if rsi_period else None
        out = [0] * len(closes)
        for i in range(1, len(closes)):
            values = (fast_s[i - 1], slow_s[i - 1], fast_s[i], slow_s[i], trend_s[i])
            if any(value is None for value in values):
                continue
            cross_up = fast_s[i - 1] <= slow_s[i - 1] and fast_s[i] > slow_s[i]
            cross_down = fast_s[i - 1] >= slow_s[i - 1] and fast_s[i] < slow_s[i]
            if cross_up and closes[i] > trend_s[i]:
                if rsi_s is None or (rsi_s[i] is not None and rsi_s[i] < rsi_gate[1]):
                    out[i] = 1
            elif cross_down and closes[i] < trend_s[i]:
                if rsi_s is None or (rsi_s[i] is not None and rsi_s[i] > rsi_gate[0]):
                    out[i] = -1
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    name: _ema_cross_signal(
        meta["fast"], meta["slow"], meta["trend"], meta.get("rsi_period"),
        tuple(meta.get("rsi_gate", (25, 75))))
    for name, meta in VARIANT_META.items()
}


def _run(signal_fn, management, bar_range, costs=COSTS):
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range,
        signal_overrides={STRATEGY: signal_fn}, **costs, **management)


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
    baseline_management = MANAGEMENT_PROFILES["historical_generic"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        result = _run(signal_fn, baseline_management, RANGES["train"])
        signal_rows.append({"name": name, "definition": VARIANT_META[name],
                            "metrics": _metrics(result)})
    selected_signal = _select(signal_rows)

    baseline_execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=SIGNAL_VARIANTS[
            "current_ema_5_9_trend_20_rsi7"], atr_sl=1.5, atr_tp=3.0)
    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "timeframe_role": "research proxy; not intended M15/M30",
        "start_equity_eur": START_EQUITY,
        "dataset": {"source": source, "bars": len(candles),
                    "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"]},
        "contract_status": "RESEARCH_ONLY_NO_LIVE_MQL5_OR_STRATEGY_MANAGEMENT_PROFILE",
        "web_research_scope": "hypothesis discovery only; no source performance is transferred",
        "sources": SOURCES, "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "baseline_execution_audit": {
            "fresh_signals": baseline_execution["fresh_theoretical_signals"],
            "fresh_trade_opens": baseline_execution["fresh_trades_opened"],
            "fresh_opportunity_loss_pct": baseline_execution["fresh_opportunity_loss_pct"],
            "fresh_reasons": baseline_execution["fresh_reasons"],
        },
        "blocked_web_challengers": [{
            "name": "session_vwap_ema50_pullback_ema200_regime",
            "origin": SOURCES["vwap_ema_preprint"],
            "reason": "requires trustworthy intraday volume and session VWAP; frozen OHLC has neither",
        }],
        "engine_limitations": [
            "no long frozen M15/M30 dataset is present, so H4 is only a signal-family proxy",
            "SCALP_EMA has no MQL5 implementation to parity-check",
            "the strategy comment says tight TP but no canonical SL/TP profile exists",
        ],
    }
    if selected_signal is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE_ON_H4_PROXY"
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
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE_ON_H4_PROXY"
        return artifact

    management = MANAGEMENT_PROFILES[selected_management]
    validation_raw = _run(signal_fn, management, RANGES["validation"])
    validation = _metrics(validation_raw)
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
        "FAIL_TEST_EDGE_ON_H4_PROXY"
        if artifact["test_failures"]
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
