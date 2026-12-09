#!/usr/bin/env python3
"""Audit staged D1 di LIQ_SWEEP: causalita', blocker e challenger web."""
from collections import Counter
from dataclasses import dataclass
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/liq_sweep_potential_audit_v1.json"
STRATEGY = "LIQ_SWEEP"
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
    "production_contract": "MQL5/Include/NEXUS_v1/NXS_Strategies.mqh",
    "shared_sweep_detector": "MQL5/Include/NEXUS_v1/NXS_MarketAnalysis.mqh",
    "swing_wick_close_reclaim": (
        "https://www.tradingview.com/script/EYSbkVeb-"
        "Liquidity-Sweeps-Quantum-Algo/"),
    "follow_through_beyond_sweep_extreme": (
        "https://www.tradingview.com/script/YPuN3zog-"
        "Edo-Liquidity-Sweeps/"),
    "displacement_confirmation_window": (
        "https://www.tradingview.com/script/Y6gO4MHi-"
        "Liquidity-Sweep-Levels-Pro/"),
    "sweep_fvg_retrace_sequence": (
        "https://www.tradingview.com/script/loNFaWST-"
        "Liquidity-Sweep-Signals/"),
    "previous_day_week_liquidity": (
        "https://www.tradingview.com/script/Fzdk4xFb-"
        "EonMetrics-Liquidity-Toolkit/"),
}


def _cascade_sweep(candles, ind, i):
    return bt._sweep_ext_at(candles, ind, i)


def _directional_reclaim(body_mult=0.0, wick_fraction=0.0):
    def signal(candles, ind, i):
        sw = _cascade_sweep(candles, ind, i)
        if not sw or not sw["confirmed"]:
            return 0
        atr = ind["atr"][i]
        if not atr:
            return 0
        bar = candles[i]
        body = abs(bar["close"] - bar["open"])
        if body < body_mult * atr:
            return 0
        spread = bar["high"] - bar["low"]
        if spread <= 0:
            return 0
        if sw["dir"] == 1 and bar["close"] > bar["open"]:
            lower_wick = min(bar["open"], bar["close"]) - bar["low"]
            return 1 if lower_wick >= wick_fraction * spread else 0
        if sw["dir"] == -1 and bar["close"] < bar["open"]:
            upper_wick = bar["high"] - max(bar["open"], bar["close"])
            return -1 if upper_wick >= wick_fraction * spread else 0
        return 0
    return signal


def _is_pivot_high(candles, p, wing=3):
    return bt._is_swing_high_at(candles, p, wing)


def _is_pivot_low(candles, p, wing=3):
    return bt._is_swing_low_at(candles, p, wing)


class PivotSweep:
    """Active confirmed pivot pools; a clean close-through retires the pool."""

    def __init__(self, *, confirmation="immediate", window=5, wing=3):
        self.confirmation = confirmation
        self.window = int(window)
        self.wing = int(wing)
        self._candles = None
        self._signals = None
        self._stats = None

    def _build(self, candles):
        signals = [0] * len(candles)
        active_highs, active_lows, pending = [], [], []
        stats = Counter()
        for i, bar in enumerate(candles):
            # A later close beyond the sweep candle's opposite extreme confirms
            # displacement. Invalidation/expiry happens before new events.
            survivors = []
            for event in pending:
                age = i - event["i"]
                if age <= 0:
                    survivors.append(event)
                    continue
                if age > self.window:
                    stats["FOLLOW_THROUGH_EXPIRED"] += 1
                    continue
                if event["dir"] == 1:
                    if bar["close"] < event["low"]:
                        stats["FOLLOW_THROUGH_INVALIDATED"] += 1
                        continue
                    confirmed = bar["close"] > event["high"]
                else:
                    if bar["close"] > event["high"]:
                        stats["FOLLOW_THROUGH_INVALIDATED"] += 1
                        continue
                    confirmed = bar["close"] < event["low"]
                if confirmed:
                    signals[i] = event["dir"]
                    stats["FOLLOW_THROUGH_SIGNAL"] += 1
                    continue
                survivors.append(event)
            pending = survivors

            high_survivors = []
            for level in active_highs:
                if bar["high"] <= level["price"]:
                    high_survivors.append(level)
                    continue
                if bar["close"] < level["price"]:
                    stats["PIVOT_HIGH_SWEEP"] += 1
                    event = {"dir": -1, "i": i, "high": bar["high"],
                             "low": bar["low"]}
                    if self.confirmation == "immediate" and bar["close"] < bar["open"]:
                        signals[i] = -1
                        stats["IMMEDIATE_SIGNAL"] += 1
                    elif self.confirmation == "follow_through":
                        pending.append(event)
                else:
                    stats["PIVOT_HIGH_CLEAN_BREAK"] += 1
            active_highs = high_survivors

            low_survivors = []
            for level in active_lows:
                if bar["low"] >= level["price"]:
                    low_survivors.append(level)
                    continue
                if bar["close"] > level["price"]:
                    stats["PIVOT_LOW_SWEEP"] += 1
                    event = {"dir": 1, "i": i, "high": bar["high"],
                             "low": bar["low"]}
                    if self.confirmation == "immediate" and bar["close"] > bar["open"]:
                        signals[i] = 1
                        stats["IMMEDIATE_SIGNAL"] += 1
                    elif self.confirmation == "follow_through":
                        pending.append(event)
                else:
                    stats["PIVOT_LOW_CLEAN_BREAK"] += 1
            active_lows = low_survivors

            p = i - self.wing
            if p >= self.wing:
                if _is_pivot_high(candles, p, self.wing):
                    active_highs.append({"price": candles[p]["high"], "p": p})
                    stats["PIVOT_HIGH_CONFIRMED"] += 1
                if _is_pivot_low(candles, p, self.wing):
                    active_lows.append({"price": candles[p]["low"], "p": p})
                    stats["PIVOT_LOW_CONFIRMED"] += 1
        return signals, dict(stats)

    def _ensure(self, candles):
        if self._candles is not candles:
            self._candles = candles
            self._signals, self._stats = self._build(candles)

    def signal(self, candles, ind, i):
        self._ensure(candles)
        return self._signals[i]

    def census(self, candles):
        self._ensure(candles)
        return self._stats


class PeriodFollowThrough:
    """Cascade sweep, then close beyond its candle extreme within N bars."""

    def __init__(self, window=5):
        self.window = int(window)
        self._candles = self._ind = None
        self._signals = None
        self._stats = None

    def _build(self, candles, ind):
        signals = [0] * len(candles)
        pending, stats = [], Counter()
        for i, bar in enumerate(candles):
            survivors = []
            for event in pending:
                age = i - event["i"]
                if age > self.window:
                    stats["EXPIRED"] += 1
                    continue
                if event["dir"] == 1:
                    if bar["close"] < event["low"]:
                        stats["INVALIDATED"] += 1
                        continue
                    confirmed = bar["close"] > event["high"]
                else:
                    if bar["close"] > event["high"]:
                        stats["INVALIDATED"] += 1
                        continue
                    confirmed = bar["close"] < event["low"]
                if confirmed:
                    signals[i] = event["dir"]
                    stats["SIGNAL"] += 1
                else:
                    survivors.append(event)
            pending = survivors
            sw = _cascade_sweep(candles, ind, i)
            if sw and sw["confirmed"]:
                pending.append({"dir": sw["dir"], "i": i,
                                "high": bar["high"], "low": bar["low"]})
                stats["SWEEP_EVENT"] += 1
        return signals, dict(stats)

    def _ensure(self, candles, ind):
        if self._candles is not candles or self._ind is not ind:
            self._candles, self._ind = candles, ind
            self._signals, self._stats = self._build(candles, ind)

    def signal(self, candles, ind, i):
        self._ensure(candles, ind)
        return self._signals[i]

    def census(self, candles, ind):
        self._ensure(candles, ind)
        return self._stats


class SweepFvgRetrace:
    """Cascade sweep -> later reversal FVG -> first midpoint retrace."""

    def __init__(self, sequence_window=5, retest_window=10):
        self.sequence_window = int(sequence_window)
        self.retest_window = int(retest_window)
        self._candles = self._ind = None
        self._signals = None
        self._stats = None

    def _build(self, candles, ind):
        signals = [0] * len(candles)
        sweeps, zones, stats = [], [], Counter()
        for i, bar in enumerate(candles):
            zone_survivors = []
            for zone in zones:
                if i - zone["formed_i"] > self.retest_window:
                    stats["FVG_RETEST_EXPIRED"] += 1
                    continue
                if bar["low"] <= zone["mid"] <= bar["high"]:
                    signals[i] = zone["dir"]
                    stats["FVG_RETRACE_SIGNAL"] += 1
                    continue
                zone_survivors.append(zone)
            zones = zone_survivors

            sweep_survivors = []
            for event in sweeps:
                age = i - event["i"]
                if age > self.sequence_window:
                    stats["SEQUENCE_EXPIRED"] += 1
                    continue
                if age < 2:
                    sweep_survivors.append(event)
                    continue
                if event["dir"] == 1 and bar["low"] > candles[i - 2]["high"]:
                    lo, hi = candles[i - 2]["high"], bar["low"]
                elif event["dir"] == -1 and bar["high"] < candles[i - 2]["low"]:
                    lo, hi = bar["high"], candles[i - 2]["low"]
                else:
                    sweep_survivors.append(event)
                    continue
                zones.append({"dir": event["dir"], "formed_i": i,
                              "mid": (lo + hi) / 2.0})
                stats["POST_SWEEP_FVG"] += 1
            sweeps = sweep_survivors

            sw = _cascade_sweep(candles, ind, i)
            if sw and sw["confirmed"]:
                sweeps.append({"dir": sw["dir"], "i": i})
                stats["SWEEP_EVENT"] += 1
        return signals, dict(stats)

    def _ensure(self, candles, ind):
        if self._candles is not candles or self._ind is not ind:
            self._candles, self._ind = candles, ind
            self._signals, self._stats = self._build(candles, ind)

    def signal(self, candles, ind, i):
        self._ensure(candles, ind)
        return self._signals[i]

    def census(self, candles, ind):
        self._ensure(candles, ind)
        return self._stats


@dataclass(frozen=True)
class Candidate:
    name: str
    definition: str
    signal: object
    stateful: object = None


_PERIOD_FOLLOW = PeriodFollowThrough(window=5)
_PIVOT_IMMEDIATE = PivotSweep(confirmation="immediate", wing=3)
_PIVOT_FOLLOW = PivotSweep(confirmation="follow_through", window=5, wing=3)
_FVG_RETRACE = SweepFvgRetrace(sequence_window=5, retest_window=10)

SIGNAL_CANDIDATES = {
    "production_cascade_body070": Candidate(
        "production_cascade_body070",
        "corrected MQL cascade + directional delivery body >=0.7ATR",
        bt.sig_liq_sweep_ext),
    "cascade_body040": Candidate(
        "cascade_body040",
        "blocker ablation: same cascade and color with body >=0.4ATR",
        _directional_reclaim(body_mult=0.4)),
    "cascade_color_reclaim": Candidate(
        "cascade_color_reclaim",
        "same cascade; wick close-back plus reversal candle color",
        _directional_reclaim()),
    "cascade_wick_quality040": Candidate(
        "cascade_wick_quality040",
        "same cascade/color; rejection wick >=40% of candle range",
        _directional_reclaim(wick_fraction=0.4)),
    "cascade_follow_through_5": Candidate(
        "cascade_follow_through_5",
        "later close beyond sweep-candle opposite extreme within five D1 bars",
        _PERIOD_FOLLOW.signal, _PERIOD_FOLLOW),
    "pivot_pool_color_reclaim": Candidate(
        "pivot_pool_color_reclaim",
        "active confirmed wing-3 pivot pool, wick-through/close-back and color",
        _PIVOT_IMMEDIATE.signal, _PIVOT_IMMEDIATE),
    "pivot_pool_follow_through_5": Candidate(
        "pivot_pool_follow_through_5",
        "active pivot sweep plus later close beyond sweep-candle extreme",
        _PIVOT_FOLLOW.signal, _PIVOT_FOLLOW),
    "cascade_post_fvg_mid_retrace": Candidate(
        "cascade_post_fvg_mid_retrace",
        "cascade sweep, reversal FVG within five bars, later midpoint retrace",
        _FVG_RETRACE.signal, _FVG_RETRACE),
}

MANAGEMENT_PROFILES = {
    "canonical_static": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "sltp_mode": "atr",
    },
    "corrected_live_overlay": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "trailing_atr": 2.5, "trailing_activate_atr": 1.0,
        "sltp_mode": "atr",
    },
    "no_ema_static_control": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "sltp_mode": "atr",
    },
    "nearer_atr_2r": {
        "atr_sl": 1.0, "atr_tp": 2.0, "max_hold": 30,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "sltp_mode": "atr",
    },
    "wide_atr_2r": {
        "atr_sl": 2.0, "atr_tp": 4.0, "max_hold": 50,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "sltp_mode": "atr",
    },
    "sweep_extreme_2r": {
        "max_hold": 40, "htf_filter": True, "trend_period": 200,
        "trend_ma_type": "ema", "sltp_mode": "extreme_2",
    },
    "sweep_extreme_3r": {
        "max_hold": 50, "htf_filter": True, "trend_period": 200,
        "trend_ma_type": "ema", "sltp_mode": "extreme_3",
    },
    "canonical_breakeven_1r": {
        "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "breakeven_r": 1.0, "sltp_mode": "atr",
    },
}


def _extreme_sltp(rr):
    def sltp(candles, ind, i, direction, entry, atr):
        if direction == 1:
            sl = min(candles[i]["low"] - 0.1 * atr, entry - 0.1 * atr)
            return sl, entry + rr * (entry - sl)
        sl = max(candles[i]["high"] + 0.1 * atr, entry + 0.1 * atr)
        return sl, entry - rr * (sl - entry)
    return sltp


def _run(candidate, profile, bar_range, costs=COSTS):
    params = dict(profile)
    mode = params.pop("sltp_mode")
    sltp = None
    if mode.startswith("extreme_"):
        sltp = _extreme_sltp(float(mode.split("_", 1)[1]))
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode="next_open",
        signal_overrides={STRATEGY: candidate.signal},
        sltp_overrides={STRATEGY: sltp} if sltp else None,
        **params, **costs)


def _selected_level(sw):
    if sw.get("sweptPML"):
        return "Monthly-Low"
    if sw.get("sweptPMH"):
        return "Monthly-High"
    if sw.get("sweptPWL"):
        return "Weekly-Low"
    if sw.get("sweptPWH"):
        return "Weekly-High"
    if sw.get("sweptPDL"):
        return "Daily-Low"
    if sw.get("sweptPDH"):
        return "Daily-High"
    if sw.get("sweptAsiaLow"):
        return "Asia-Low"
    if sw.get("sweptAsiaHigh"):
        return "Asia-High"
    if sw.get("sweptEQL"):
        return "Equal-Low"
    if sw.get("sweptEQH"):
        return "Equal-High"
    return "None"


def _base_funnel(candles, ind):
    counts = Counter()
    for i in range(2, len(candles) - 1):
        sw = _cascade_sweep(candles, ind, i)
        if not sw:
            continue
        for key, label in (
                ("sweptPDH", "DAILY_HIGH_SWEEP"),
                ("sweptPDL", "DAILY_LOW_SWEEP"),
                ("sweptPWH", "WEEKLY_HIGH_SWEEP"),
                ("sweptPWL", "WEEKLY_LOW_SWEEP"),
                ("sweptPMH", "MONTHLY_HIGH_SWEEP"),
                ("sweptPML", "MONTHLY_LOW_SWEEP"),
                ("sweptEQH", "EQUAL_HIGH_SWEEP"),
                ("sweptEQL", "EQUAL_LOW_SWEEP")):
            counts[label] += int(sw.get(key, False))
        if not sw["confirmed"]:
            continue
        counts["CASCADE_CONFIRMED"] += 1
        counts["SELECTED_" + _selected_level(sw).upper().replace("-", "_")] += 1
        atr = ind["atr"][i]
        if not atr:
            continue
        bar = candles[i]
        color_ok = ((sw["dir"] == 1 and bar["close"] > bar["open"]) or
                    (sw["dir"] == -1 and bar["close"] < bar["open"]))
        counts["DIRECTIONAL_COLOR_PASS"] += int(color_ok)
        body = abs(bar["close"] - bar["open"])
        counts["BODY_040_PASS"] += int(color_ok and body >= 0.4 * atr)
        base_pass = color_ok and body >= 0.7 * atr
        counts["BODY_070_PASS"] += int(base_pass)
        if base_pass:
            ema = ind["ema200"][i]
            next_open = candles[i + 1]["open"]
            blocked = ema is not None and (
                (sw["dir"] == 1 and next_open < ema) or
                (sw["dir"] == -1 and next_open > ema))
            counts["EMA200_BLOCK"] += int(blocked)
            counts["PROFILE_PASS"] += int(not blocked)
    # Old D1 pdh/pdl used the signal candle's own high/low, so strict
    # high>pdh and low<pdl could never be true. Keep this explicit in evidence.
    counts["OLD_MQL_D1_DAILY_SWEEP_MATHEMATICALLY_POSSIBLE"] = 0
    return dict(counts)


def _profile_gate_funnel(candles, ind, candidate):
    counts = Counter()
    for i in range(2, len(candles) - 1):
        direction = candidate.signal(candles, ind, i)
        if not direction:
            continue
        counts["RAW_SIGNAL"] += 1
        counts["RAW_BUY" if direction == 1 else "RAW_SELL"] += 1
        ema = ind["ema200"][i]
        next_open = candles[i + 1]["open"]
        blocked = ema is not None and (
            (direction == 1 and next_open < ema) or
            (direction == -1 and next_open > ema))
        counts["EMA200_BLOCK" if blocked else "EMA200_PASS"] += 1
    return dict(counts)


def _windows(candles):
    result = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        result[name] = {"bars": i1 - i0, "first_bar": candles[i0]["time"],
                        "last_bar": candles[i1 - 1]["time"]}
    return result


def _select(rows, minimum=MIN_TRAIN_TRADES):
    return common._select(rows, min_trades=minimum)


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


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    ind = bt._prep(candles)
    baseline = MANAGEMENT_PROFILES["canonical_static"]
    signal_rows = [{
        "name": name, "definition": candidate.definition,
        "metrics": common._metrics(_run(candidate, baseline, RANGES["train"])),
    } for name, candidate in SIGNAL_CANDIDATES.items()]
    selected_signal = _select(signal_rows)

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "dataset": {"source": source, "bars": len(candles),
                    "first_bar": candles[0]["time"],
                    "last_bar": candles[-1]["time"],
                    "windows": _windows(candles)},
        "contract_status": "D1_SAME_BAR_LEVEL_BUG_FIXED_PINE_DELAY_FIXED",
        "contract_corrections": [
            "MQL D1 signal shift1 now compares with D1 shift2 PDH/PDL",
            "W1/MN1 same-timeframe consumers also step their own reference to shift2",
            "Pine evaluates current closed D1 OHLC instead of OHLC[1]",
            "research enters at next D1 open and checks EMA200 at that fill price",
        ],
        "production_contract": {
            "levels": "Asia -> daily -> weekly -> monthly; equal H/L fallback",
            "confirmation": "wick beyond, close back, body >=0.7ATR and reversal color",
            "management": "SL1.5ATR TP3ATR EMA200 gate; global trail2.5 after +1ATR",
        },
        "web_research_scope": (
            "public scripts freeze mechanical challengers only; public performance "
            "claims are not transferred to XAUUSD"),
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "base_gate_funnel_full_dataset": _base_funnel(candles, ind),
        "profile_gate_funnel_full_dataset": {
            name: _profile_gate_funnel(candles, ind, candidate)
            for name, candidate in SIGNAL_CANDIDATES.items()},
        "stateful_census_full_dataset": {
            name: (candidate.stateful.census(candles, ind)
                   if isinstance(candidate.stateful, (PeriodFollowThrough, SweepFvgRetrace))
                   else candidate.stateful.census(candles))
            for name, candidate in SIGNAL_CANDIDATES.items()
            if candidate.stateful is not None},
        "limitations": [
            "D1 OHLC cannot reconstruct the live rolling M15 Asia range",
            "D1 OHLC cannot resolve intrabar stop/target ordering; adverse-first is used",
            "each split rebuilds indicators and state machines inside its own window",
            "Yahoo spot OHLC omits broker ticks, dynamic spread, swap and executable volume",
            "router, portfolio correlation, margin and account gates are outside naked-edge selection",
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

    candidate = SIGNAL_CANDIDATES[selected_signal]
    management_rows = [{
        "name": name, "params": profile,
        "metrics": common._metrics(_run(candidate, profile, RANGES["train"])),
    } for name, profile in MANAGEMENT_PROFILES.items()]
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact

    profile = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(_run(candidate, profile, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_TEST_NOT_OPENED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_TEST_NOT_OPENED")
        return artifact

    artifact["test"] = common._metrics(_run(
        candidate, profile, RANGES["test"]))
    artifact["stress"] = common._metrics(_run(
        candidate, profile, RANGES["test"], costs=STRESS))
    artifact["test_failures"] = _test_failures(artifact["test"], artifact["stress"])
    if artifact["test_failures"] == ["insufficient_test_sample"]:
        artifact["verdict"] = "PAUSE_INSUFFICIENT_TEST_SAMPLE_RISK_GATE_NOT_OPENED"
    elif artifact["test_failures"]:
        artifact["verdict"] = "FAIL_TEST_EDGE"
    else:
        artifact["verdict"] = "PROVISIONAL_D1_EDGE_PASS_ASIA_AND_BROKER_REQUIRED"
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
