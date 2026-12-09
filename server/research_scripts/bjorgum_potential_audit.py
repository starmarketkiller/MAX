#!/usr/bin/env python3
"""Audit staged H4 della famiglia Bjorgum Key Levels."""
from collections import Counter
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import execution_audit as ea
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/bjorgum_potential_audit_v1.json"
STRATEGY = "BJORGUM"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 15
LOOKBACK = 30

SOURCES = {
    "bjorgum_original": (
        "https://www.tradingview.com/script/CapG3ivf-Bjorgum-Key-Levels/"),
    "tradingview_pivot_reversal": (
        "https://www.tradingview.com/support/solutions/43000594526-"
        "pivot-reversal-strategy/"),
    "support_resistance_evidence": "https://arxiv.org/abs/2101.07410",
    "prior_period_levels": (
        "https://www.luxalgo.com/library/concept/prior-period-levels/"),
}


def _levels(candles, i, lookback=LOOKBACK):
    if i < lookback:
        return None, None
    window = candles[i - lookback:i]
    return (max(c["high"] for c in window),
            min(c["low"] for c in window))


def _bjorgum_signal(mode):
    """Regole causali semplificate delle forme pubbliche Key Levels."""
    allowed = {"rejection", "multi_bounce", "breakout", "false_break", "backcheck"}
    if mode not in allowed:
        raise ValueError("modalita Bjorgum non supportata")
    cache_key = f"_bjorgum_{mode}"

    def build(candles, atr):
        out = [0] * len(candles)
        up_break = None
        down_break = None
        for i in range(LOOKBACK, len(candles)):
            a = atr[i]
            if not a or a <= 0:
                continue
            hi, lo = _levels(candles, i)
            cur = candles[i]
            body = abs(cur["close"] - cur["open"])
            width = cur["high"] - cur["low"]
            clv = ((cur["close"] - cur["low"]) / width) if width > 0 else 0.5

            if mode == "rejection":
                buy = (cur["low"] <= lo + 0.10 * a
                       and cur["close"] >= lo + 0.20 * a
                       and cur["close"] > cur["open"] and clv >= 0.65)
                sell = (cur["high"] >= hi - 0.10 * a
                        and cur["close"] <= hi - 0.20 * a
                        and cur["close"] < cur["open"] and clv <= 0.35)
            elif mode == "multi_bounce":
                window = candles[i - LOOKBACK:i]
                lower_bounces = sum(
                    1 for bar in window
                    if bar["low"] <= lo + 0.25 * a
                    and bar["close"] >= lo + 0.20 * a)
                upper_bounces = sum(
                    1 for bar in window
                    if bar["high"] >= hi - 0.25 * a
                    and bar["close"] <= hi - 0.20 * a)
                buy = (lower_bounces >= 2 and cur["close"] > lo
                       and abs(cur["close"] - lo) <= 0.50 * a)
                sell = (upper_bounces >= 2 and cur["close"] < hi
                        and abs(cur["close"] - hi) <= 0.50 * a)
            elif mode == "breakout":
                buy = cur["close"] > hi + 0.10 * a and body >= 0.30 * a
                sell = cur["close"] < lo - 0.10 * a and body >= 0.30 * a
            elif mode == "false_break":
                buy = (cur["low"] < lo and cur["close"] > lo + 0.10 * a
                       and cur["close"] > cur["open"])
                sell = (cur["high"] > hi and cur["close"] < hi - 0.10 * a
                        and cur["close"] < cur["open"])
            else:
                buy = sell = False
                if up_break is not None:
                    level, break_i = up_break
                    if i - break_i > 10 or cur["close"] < level - 0.20 * a:
                        up_break = None
                    elif (i > break_i and cur["low"] <= level + 0.20 * a
                          and cur["close"] > level + 0.10 * a
                          and cur["close"] > cur["open"] and clv >= 0.55):
                        buy, up_break = True, None
                if down_break is not None:
                    level, break_i = down_break
                    if i - break_i > 10 or cur["close"] > level + 0.20 * a:
                        down_break = None
                    elif (i > break_i and cur["high"] >= level - 0.20 * a
                          and cur["close"] < level - 0.10 * a
                          and cur["close"] < cur["open"] and clv <= 0.45):
                        sell, down_break = True, None
                if cur["close"] > hi + 0.10 * a and body >= 0.30 * a:
                    up_break = (hi, i)
                if cur["close"] < lo - 0.10 * a and body >= 0.30 * a:
                    down_break = (lo, i)
            if buy:
                out[i] = 1
            elif sell:
                out[i] = -1
        return out

    def signal(candles, ind, i):
        if cache_key not in ind:
            ind[cache_key] = build(candles, ind["atr"])
        return ind[cache_key][i]
    signal._bjorgum_mode = mode
    return signal


SIGNAL_VARIANTS = {
    "live_close_near_30bar_extreme": bt.sig_bjorgum,
    "touch_rejection_clv": _bjorgum_signal("rejection"),
    "multi_bounce_level": _bjorgum_signal("multi_bounce"),
    "key_level_breakout": _bjorgum_signal("breakout"),
    "false_break_trap": _bjorgum_signal("false_break"),
    "breakout_backcheck": _bjorgum_signal("backcheck"),
}

VARIANT_META = {
    "live_close_near_30bar_extreme": "exact current MQL5 contract",
    "touch_rejection_clv": SOURCES["tradingview_pivot_reversal"],
    "multi_bounce_level": SOURCES["support_resistance_evidence"],
    "key_level_breakout": SOURCES["bjorgum_original"],
    "false_break_trap": SOURCES["bjorgum_original"],
    "breakout_backcheck": SOURCES["bjorgum_original"],
}


def _structural_sltp(signal_fn):
    mode = getattr(signal_fn, "_bjorgum_mode", "live")

    def sltp(candles, ind, i, direction, entry, atr):
        hi, lo = _levels(candles, i)
        if hi is None or lo is None or not atr or atr <= 0:
            return None
        continuation = mode in ("breakout", "backcheck")
        reference = (hi if direction == 1 else lo) if continuation else (
            lo if direction == 1 else hi)
        if direction == 1:
            sl = min(reference - 0.30 * atr, entry - 0.20 * atr)
            tp = entry + 2.0 * (entry - sl)
        else:
            sl = max(reference + 0.30 * atr, entry + 0.20 * atr)
            tp = entry - 2.0 * (sl - entry)
        return sl, tp
    return sltp


MANAGEMENT_PROFILES = {
    "canonical_raw": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40},
        "structural": False,
    },
    "ema200_direction": {
        "management": {
            "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
            "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        },
        "structural": False,
    },
    "live_trailing_overlay": {
        "management": {
            "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
            "trailing_atr": 1.5, "trailing_activate_atr": 0.5,
        },
        "structural": False,
    },
    "level_stop_2r": {
        "management": {"atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40},
        "structural": True,
    },
    "tight_static": {
        "management": {"atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 30},
        "structural": False,
    },
    "wider_static": {
        "management": {"atr_sl": 2.0, "atr_tp": 3.0, "max_hold": 40},
        "structural": False,
    },
}


def _run(signal_fn, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    kwargs = dict(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: signal_fn}, **profile["management"], **costs)
    if profile["structural"]:
        kwargs["sltp_overrides"] = {STRATEGY: _structural_sltp(signal_fn)}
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


def _filter_funnel(candles, ind):
    counts = Counter()
    for i in range(LOOKBACK, len(candles)):
        atr = ind["atr"][i]
        if not atr or atr <= 0:
            counts["WARMUP"] += 1
            continue
        hi, lo = _levels(candles, i)
        close = candles[i]["close"]
        if abs(close - lo) <= 0.5 * atr:
            counts["NEAR_LOW"] += 1
            counts["LIVE_BUY" if close > lo else "SIDE_REJECT_LOW"] += 1
        elif abs(close - hi) <= 0.5 * atr:
            counts["NEAR_HIGH"] += 1
            counts["LIVE_SELL" if close < hi else "SIDE_REJECT_HIGH"] += 1
        else:
            counts["NOT_NEAR_EXTREME"] += 1
    return {"classified_bars": len(candles) - LOOKBACK, "counts": dict(counts)}


def _execution_summary(result):
    return {
        "fresh_signals": result["fresh_theoretical_signals"],
        "fresh_trade_opens": result["fresh_trades_opened"],
        "fresh_opportunity_loss_pct": result["fresh_opportunity_loss_pct"],
        "fresh_reasons": result["fresh_reasons"],
    }


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    ind = bt._prep(candles)
    baseline = MANAGEMENT_PROFILES["canonical_raw"]
    signal_rows = [{
        "name": name, "definition": VARIANT_META[name],
        "metrics": common._metrics(_run(fn, baseline, RANGES["train"])),
    } for name, fn in SIGNAL_VARIANTS.items()]
    selected_signal = _select(signal_rows)

    execution = ea.execution_audit(
        STRATEGY, TIMEFRAME, signal_override=bt.sig_bjorgum,
        atr_sl=1.5, atr_tp=3.0, max_hold=40)
    windows = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        windows[name] = {
            "bars": i1 - i0, "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "production_status": "ENABLED_BEFORE_THIS_AUDIT",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "timestamp_timezone": "as supplied by frozen Yahoo snapshot",
            "windows": windows,
        },
        "contract_status": "MQL_PYTHON_PARITY_VERIFIED_PINE_ONE_BAR_DELAY_FIXED",
        "parity_contract": {
            "signal_bar": "MQL shift1 equals Python i and Pine close",
            "pivot_window": "MQL shifts2..31 equals Python i-30:i and Pine offsets1..30",
            "distance": "0.5 ATR from prior 30-bar high/low",
            "entry": "next bar open proxy",
        },
        "contract_corrections": [
            "Pine close[1] changed to close",
            "Pine high/low offsets [2..31] changed to [1..30]",
        ],
        "web_research_scope": "rule discovery only; source performance is not transferred",
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "timing_sensitivity_train_live": {
            "next_open": common._metrics(_run(
                bt.sig_bjorgum, baseline, RANGES["train"])),
            "same_close_legacy": common._metrics(_run(
                bt.sig_bjorgum, baseline, RANGES["train"], entry_mode="same_close")),
        },
        "live_filter_funnel_full_dataset": _filter_funnel(candles, ind),
        "execution_audit": _execution_summary(execution),
        "limitations": [
            "XAUUSD spot snapshot is not broker tick data and omits swap/rollover",
            "the challenger zones simplify the original open-source indicator into auditable rules",
            "H4 OHLC cannot reproduce intrabar fills or tick trailing exactly",
            "router MTF/velocity/reaction scoring is outside the naked-edge simulator",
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
            "params": {**profile["management"], "structural": profile["structural"]},
            "metrics": common._metrics(_run(
                signal_fn, profile, RANGES["train"])),
        })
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
