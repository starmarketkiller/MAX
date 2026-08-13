#!/usr/bin/env python3
"""Audit staged di EMA_PULLBACK su XAUUSD H4 e challenger pre-dichiarati."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/ema_pullback_potential_audit_v1.json"
STRATEGY = "EMA_PULLBACK"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15

SOURCES = {
    "gold_intraday_ma_study": "https://doi.org/10.1016/j.intfin.2017.06.005",
    "gold_vwap_ema_preprint": "https://ssrn.com/abstract=6650958",
    "global_futures_trend_model": "https://doi.org/10.3390/jrfm12030111",
}


def _cached_builder(builder):
    cache = {"candles": None, "series": None}

    def signal(candles, ind, i):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["series"] = builder(candles)
        return cache["series"][i]

    return signal


def _ema_pullback_signal(fast, slow, *, regime=None, persist=5,
                         impulse_atr=1.0, touch_atr=0.15):
    """Regola NEXUS generalizzata; impulso fedele agli shift MQL5 2..12."""
    def build(candles):
        closes = [bar["close"] for bar in candles]
        ef = bt.ema_series(closes, fast)
        es = bt.ema_series(closes, slow)
        er = bt.ema_series(closes, regime) if regime else None
        atr = bt.atr_series(candles, 14)
        out = [0] * len(candles)
        warmup = max(slow, regime or 0, persist + 1, 14)
        for i in range(warmup, len(candles)):
            if None in (ef[i], es[i], atr[i]) or not atr[i]:
                continue
            up = ef[i] > es[i]
            if er is not None and er[i] is not None:
                if (up and closes[i] < er[i]) or (not up and closes[i] > er[i]):
                    continue
            trend_ok = True
            for k in range(persist):
                idx = i - k
                if None in (ef[idx], es[idx], ef[idx - 1]):
                    trend_ok = False
                    break
                ok = (ef[idx] > es[idx] and ef[idx] >= ef[idx - 1]) if up \
                    else (ef[idx] < es[idx] and ef[idx] <= ef[idx - 1])
                if not ok:
                    trend_ok = False
                    break
            if not trend_ok:
                continue
            had_impulse = False
            for k in range(2, 13):
                idx = i - k
                if idx < 0 or ef[idx] is None:
                    continue
                extreme = candles[idx]["high"] if up else candles[idx]["low"]
                distance = (extreme - ef[idx]) if up else (ef[idx] - extreme)
                if distance >= atr[i] * impulse_atr:
                    had_impulse = True
                    break
            if not had_impulse:
                continue
            bar = candles[i]
            tolerance = atr[i] * touch_atr
            if (up and bar["low"] <= ef[i] + tolerance
                    and bar["close"] > ef[i] and bar["close"] > bar["open"]
                    and bar["close"] > es[i]):
                out[i] = 1
            elif (not up and bar["high"] >= ef[i] - tolerance
                  and bar["close"] < ef[i] and bar["close"] < bar["open"]
                  and bar["close"] < es[i]):
                out[i] = -1
        return out
    return _cached_builder(build)


SIGNAL_VARIANTS = {
    "current_raw_20_50": bt.sig_ema_pullback,
    "current_live_20_50_ema200_gate": _ema_pullback_signal(20, 50, regime=200),
    "longer_40_100_ema200_gate": _ema_pullback_signal(40, 100, regime=200),
    "source_50_200_rejection": _ema_pullback_signal(50, 200),
}

VARIANT_META = {
    "current_raw_20_50": {
        "parameters": {"fast": 20, "slow": 50, "ema200_gate": False},
        "origin": "NEXUS raw signal after parity correction",
    },
    "current_live_20_50_ema200_gate": {
        "parameters": {"fast": 20, "slow": 50, "ema200_gate": True},
        "origin": "NEXUS live profile",
    },
    "longer_40_100_ema200_gate": {
        "parameters": {"fast": 40, "slow": 100, "ema200_gate": True},
        "origin": SOURCES["gold_intraday_ma_study"],
        "note": "predeclared longer-horizon hypothesis; periods are not claimed by the paper",
    },
    "source_50_200_rejection": {
        "parameters": {"fast": 50, "slow": 200, "ema200_gate": "implicit"},
        "origin": SOURCES["gold_vwap_ema_preprint"],
        "note": "EMA-only ablation: session VWAP/news exclusions are unavailable on H4",
    },
}


def _ema_close_exit(period):
    cache = {"candles": None, "ema": None}

    def exit_fn(candles, ind, i, pos):
        if cache["candles"] is not candles:
            cache["candles"] = candles
            cache["ema"] = bt.ema_series([bar["close"] for bar in candles], period)
        level = cache["ema"][i]
        if level is None:
            return None
        close = candles[i]["close"]
        if (pos["dir"] == 1 and close < level) or (pos["dir"] == -1 and close > level):
            return f"EMA{period}_CLOSE_EXIT", close
        return None
    return exit_fn


MANAGEMENT_PROFILES = {
    "canonical_no_overlay": {
        "management": {"atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40},
        "exit_override": None,
    },
    "live_trailing_overlay": {
        "management": {"atr_sl": 1.5, "atr_tp": 4.0, "max_hold": 40,
                       "trailing_atr": 1.5, "trailing_activate_atr": 1.0},
        "exit_override": None,
    },
    "wide_trend_trailing": {
        "management": {"atr_sl": 1.5, "atr_tp": 5.0, "max_hold": 40,
                       "trailing_atr": 2.5, "trailing_activate_atr": 1.0},
        "exit_override": None,
    },
    "ema50_close_exit": {
        "management": {"atr_sl": 1.5, "atr_tp": 1000.0, "max_hold": 40},
        "exit_override": _ema_close_exit(50),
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
    baseline_profile = MANAGEMENT_PROFILES["canonical_no_overlay"]
    signal_rows = []
    for name, signal_fn in SIGNAL_VARIANTS.items():
        signal_rows.append({
            "name": name, "definition": VARIANT_META[name],
            "metrics": common._metrics(_run(signal_fn, baseline_profile, RANGES["train"]))})
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_ema_pullback,
        htf_filter=True, trend_period=200, trend_ma_type="ema",
        atr_sl=1.5, atr_tp=4.0, max_hold=40)
    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "dataset": {"source": source, "bars": len(candles),
                    "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"]},
        "contract_status": "PARITY_FIXED_IMPULSE_WINDOW_2_TO_12",
        "parity_fix": "Python used shifts 1..11; live MQL5 and declared rule use 2..12",
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES, "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "live_execution_audit_without_trailing": {
            "fresh_signals": execution["fresh_theoretical_signals"],
            "fresh_trade_opens": execution["fresh_trades_opened"],
            "fresh_opportunity_loss_pct": execution["fresh_opportunity_loss_pct"],
            "fresh_reasons": execution["fresh_reasons"],
        },
        "limitations": [
            "the frozen H4 snapshot is shorter than the requested three-year broker horizon",
            "the execution blocker diagnostic omits the live trailing overlay and can overstate position blocks",
            "the VWAP challenger is an EMA-only ablation because reliable session volume/news data are absent",
            "OHLC bars cannot determine intrabar path when stop and target are both touched",
        ],
    }
    if selected_signal is None:
        positive_small = [row["name"] for row in signal_rows
                          if (row["metrics"]["profit_factor"] or 0.0) > 1.0
                          and row["metrics"]["expectancy_r"] > 0.0]
        artifact["positive_but_ineligible_train_candidates"] = positive_small
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_TRAIN_SAMPLE_NO_HOLDOUT_OPENED"
            if positive_small else "FAIL_TRAIN_NO_SIGNAL_VARIANT_EDGE")
        return artifact

    signal_fn = SIGNAL_VARIANTS[selected_signal]
    management_rows = []
    for name, profile in MANAGEMENT_PROFILES.items():
        params = dict(profile["management"])
        params["custom_exit"] = name if profile["exit_override"] else None
        management_rows.append({
            "name": name, "params": params,
            "metrics": common._metrics(_run(signal_fn, profile, RANGES["train"]))})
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
    artifact["stress"] = common._metrics(_run(signal_fn, profile, RANGES["test"], STRESS))
    artifact["test_failures"] = common._test_failures(artifact["test"], artifact["stress"])
    artifact["verdict"] = (
        "FAIL_TEST_EDGE" if artifact["test_failures"]
        else "PROVISIONAL_PASS_REQUIRES_3Y_BROKER_REPLICATION")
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
