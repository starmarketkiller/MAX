#!/usr/bin/env python3
"""Audit staged D1 di FVG_MIT: base causale e challenger stateful."""
from collections import Counter
from dataclasses import dataclass
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/fvg_mit_potential_audit_v1.json"
STRATEGY = "FVG_MIT"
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
    "nexus_base_contract": "MQL5/Include/NEXUS_v1/NXS_Strategies_SMC.mqh",
    "nexus_nxr_contract": "MQL5/Include/NEXUS_v1/NXS_ReusePerformancePack.mqh",
    "open_source_touch_ce_full_fill": (
        "https://www.tradingview.com/script/VsLxc2Iz/"),
    "public_first_touch_rejection_close_atr": (
        "https://www.tradingview.com/script/OW5M4xhU-"
        "FVG-Prime-Fair-Value-Gap-Prime/"),
    "open_source_stateful_absorption": (
        "https://www.tradingview.com/script/3q4Hafiv-"
        "Fair-Value-Gap-Absorption-Indicator-LuxAlgo/"),
    "public_state_machine_rejection_depth": (
        "https://www.tradingview.com/script/aSaCCQZT-"
        "Fair-Value-Gap-Signals-UAlgo/"),
    "open_source_partial_full_mitigation_library": (
        "https://www.tradingview.com/script/6oYXzwzQ-FvgCalculations/"),
}


def _legacy_same_bar_touch(candles, ind, i):
    """Proxy pre-audit: non e' produzione, conservato come controllo."""
    zone = bt._fvg_mit_base_zone(candles, ind, i)
    if zone is None:
        return 0
    direction, lower, upper = zone
    bar = candles[i]
    atr = ind["atr"][i]
    touched = bar["high"] >= lower and bar["low"] <= upper
    body = abs(bar["close"] - bar["open"])
    rejection = (
        bar["close"] > bar["open"] and body > 0.35 * atr
        if direction == 1 else
        bar["close"] < bar["open"] and body > 0.35 * atr
    )
    return direction if touched and rejection else 0


class StatefulFVG:
    """Sequenza causale: forma zona, persiste, poi retest/rejection."""

    def __init__(self, *, gap_atr, rejection, depth="touch", max_touches=1,
                 max_age=60, displacement_atr=0.0, body_atr=0.35):
        self.gap_atr = float(gap_atr)
        self.rejection = rejection
        self.depth = depth
        self.max_touches = int(max_touches)
        self.max_age = int(max_age)
        self.displacement_atr = float(displacement_atr)
        self.body_atr = float(body_atr)
        self._candles = None
        self._ind = None
        self._signals = None
        self._levels = None
        self._stats = None

    def _gap(self, candles, ind, i):
        if i < 2:
            return None
        atr = ind["atr"][i]
        if not atr:
            return None
        direction = 0
        lower = upper = 0.0
        if candles[i]["low"] > candles[i - 2]["high"]:
            direction = 1
            lower, upper = candles[i - 2]["high"], candles[i]["low"]
        elif candles[i]["high"] < candles[i - 2]["low"]:
            direction = -1
            lower, upper = candles[i]["high"], candles[i - 2]["low"]
        if not direction or (upper - lower) < self.gap_atr * atr:
            return None
        if self.displacement_atr > 0:
            middle = candles[i - 1]
            middle_range = middle["high"] - middle["low"]
            middle_body = abs(middle["close"] - middle["open"])
            atr_middle = ind["atr"][i - 1]
            if (not atr_middle or
                    middle_range < self.displacement_atr * atr_middle or
                    middle_body < 0.50 * middle_range):
                return None
        return {"direction": direction, "lower": lower, "upper": upper,
                "formed_i": i, "touches": 0}

    def _depth_ok(self, bar, zone):
        if self.depth == "touch":
            return bar["high"] >= zone["lower"] and bar["low"] <= zone["upper"]
        midpoint = (zone["lower"] + zone["upper"]) * 0.5
        return (bar["low"] <= midpoint if zone["direction"] == 1
                else bar["high"] >= midpoint)

    def _rejection_ok(self, bar, atr, zone):
        direction = zone["direction"]
        body = abs(bar["close"] - bar["open"])
        if self.rejection == "body":
            return body > self.body_atr * atr and (
                bar["close"] > bar["open"] if direction == 1
                else bar["close"] < bar["open"])
        if self.rejection == "close_reclaim":
            return (bar["low"] <= zone["upper"] and
                    bar["close"] > zone["upper"]) if direction == 1 else (
                    bar["high"] >= zone["lower"] and
                    bar["close"] < zone["lower"])
        if self.rejection == "pin_clv":
            rng = bar["high"] - bar["low"]
            if rng <= 0:
                return False
            upper_wick = bar["high"] - max(bar["open"], bar["close"])
            lower_wick = min(bar["open"], bar["close"]) - bar["low"]
            clv = (bar["close"] - bar["low"]) / rng
            if direction == 1:
                return (bar["close"] > bar["open"] and clv >= 0.60 and
                        lower_wick >= max(body * 0.65, rng * 0.18))
            return (bar["close"] < bar["open"] and clv <= 0.40 and
                    upper_wick >= max(body * 0.65, rng * 0.18))
        raise ValueError(f"rejection sconosciuta: {self.rejection}")

    def _build(self, candles, ind):
        signals = [0] * len(candles)
        levels = [None] * len(candles)
        active = []
        stats = Counter()
        for i, bar in enumerate(candles):
            atr = ind["atr"][i]
            survivors = []
            candidates = []
            for zone in active:
                if i <= zone["formed_i"]:
                    survivors.append(zone)
                    continue
                if i - zone["formed_i"] > self.max_age:
                    stats["AGE_EXPIRED"] += 1
                    continue
                invalid = (
                    bar["close"] <= zone["lower"] if zone["direction"] == 1
                    else bar["close"] >= zone["upper"])
                if invalid:
                    stats["CLOSE_INVALIDATED"] += 1
                    continue
                touched = bar["high"] >= zone["lower"] and bar["low"] <= zone["upper"]
                if not touched:
                    survivors.append(zone)
                    continue
                zone["touches"] += 1
                stats["ZONE_TOUCH"] += 1
                depth_ok = self._depth_ok(bar, zone)
                reject_ok = bool(atr) and self._rejection_ok(bar, atr, zone)
                stats["DEPTH_PASS" if depth_ok else "DEPTH_BLOCK"] += 1
                stats["REJECTION_PASS" if reject_ok else "REJECTION_BLOCK"] += 1
                if depth_ok and reject_ok:
                    candidates.append(zone)
                    stats["SIGNAL_CANDIDATE"] += 1
                    continue
                if zone["touches"] >= self.max_touches:
                    stats["TOUCH_BUDGET_EXPIRED"] += 1
                    continue
                survivors.append(zone)
            if candidates:
                chosen = max(candidates, key=lambda z: z["formed_i"])
                signals[i] = chosen["direction"]
                levels[i] = (chosen["lower"], chosen["upper"])
                stats["SIGNAL_BAR"] += 1
            active = survivors
            gap = self._gap(candles, ind, i)
            if gap is not None:
                active.append(gap)
                stats["GAP_CREATED"] += 1
                # Limite operativo congelato: zone piu' recenti, 20 per lato.
                for direction in (1, -1):
                    same = [z for z in active if z["direction"] == direction]
                    if len(same) > 20:
                        oldest = min(same, key=lambda z: z["formed_i"])
                        active.remove(oldest)
                        stats["CAPACITY_EXPIRED"] += 1
        return signals, levels, dict(stats)

    def _ensure(self, candles, ind):
        if self._candles is not candles or self._ind is not ind:
            self._candles = candles
            self._ind = ind
            self._signals, self._levels, self._stats = self._build(candles, ind)

    def signal(self, candles, ind, i):
        self._ensure(candles, ind)
        return self._signals[i]

    def sltp(self, candles, ind, i, direction, entry, atr):
        self._ensure(candles, ind)
        level = self._levels[i]
        if level is None:
            return None
        lower, upper = level
        if direction == 1:
            return min(lower - 0.4 * atr, entry - 0.05 * atr), entry + 2.5 * atr
        return max(upper + 0.4 * atr, entry + 0.05 * atr), entry - 2.5 * atr

    def census(self, candles, ind):
        self._ensure(candles, ind)
        return dict(self._stats)


@dataclass(frozen=True)
class Candidate:
    name: str
    definition: str
    signal: object
    sltp: object
    entry_gate: object = None
    stateful: object = None


_FIRST_TOUCH = StatefulFVG(
    gap_atr=0.15, rejection="body", depth="touch", max_touches=1)
_REJECTION_CLOSE = StatefulFVG(
    gap_atr=0.25, rejection="close_reclaim", depth="touch", max_touches=2)
_CE_REJECTION = StatefulFVG(
    gap_atr=0.25, rejection="close_reclaim", depth="ce", max_touches=2)
_DISPLACEMENT_PIN = StatefulFVG(
    gap_atr=0.15, rejection="pin_clv", depth="touch", max_touches=2,
    displacement_atr=0.75)

SIGNAL_CANDIDATES = {
    "production_fixed_age_open_snapshot": Candidate(
        "production_fixed_age_open_snapshot",
        "MQL base: fixed shift7/5 zone, prior D1 body, next D1 open inside zone; exact open-only subset",
        bt.sig_fvg_mit, bt._fvg_mit_sl_tp, bt._fvg_mit_entry_gate),
    "legacy_same_bar_touch_proxy": Candidate(
        "legacy_same_bar_touch_proxy",
        "pre-audit Python approximation; same D1 supplies touch and rejection, not production",
        _legacy_same_bar_touch, bt._fvg_mit_sl_tp),
    "stateful_first_touch_body_015": Candidate(
        "stateful_first_touch_body_015",
        "persistent 3-candle FVG >=0.15 ATR; first touch only plus directional body rejection",
        _FIRST_TOUCH.signal, _FIRST_TOUCH.sltp, stateful=_FIRST_TOUCH),
    "stateful_rejection_close_025": Candidate(
        "stateful_rejection_close_025",
        "persistent FVG >=0.25 ATR; max two tests; close must reclaim the near edge",
        _REJECTION_CLOSE.signal, _REJECTION_CLOSE.sltp,
        stateful=_REJECTION_CLOSE),
    "stateful_ce_rejection_025": Candidate(
        "stateful_ce_rejection_025",
        "persistent FVG >=0.25 ATR; CE penetration plus close reclaim; max two tests",
        _CE_REJECTION.signal, _CE_REJECTION.sltp, stateful=_CE_REJECTION),
    "stateful_displacement_pin_015": Candidate(
        "stateful_displacement_pin_015",
        "persistent FVG >=0.15 ATR after 0.75 ATR displacement; pin/CLV rejection",
        _DISPLACEMENT_PIN.signal, _DISPLACEMENT_PIN.sltp,
        stateful=_DISPLACEMENT_PIN),
}

MANAGEMENT_PROFILES = {
    "canonical_static": {
        "target_mode": "atr_2.5", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "corrected_live_overlay": {
        "target_mode": "atr_2.5", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "trailing_atr": 2.5, "trailing_activate_atr": 1.0,
    },
    "no_ema_static_control": {"target_mode": "atr_2.5", "max_hold": 40},
    "nearer_target_2atr": {
        "target_mode": "atr_2.0", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "wider_target_3atr": {
        "target_mode": "atr_3.0", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "structural_2r": {
        "target_mode": "risk_2.0", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
    },
    "breakeven_1r": {
        "target_mode": "atr_2.5", "max_hold": 40,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "breakeven_r": 1.0,
    },
}


def _targeted_sltp(candidate, mode):
    kind, value = mode.split("_", 1)
    multiplier = float(value)

    def sltp(candles, ind, i, direction, entry, atr):
        base = candidate.sltp(candles, ind, i, direction, entry, atr)
        if base is None:
            return None
        sl, _ = base
        if kind == "atr":
            tp = entry + direction * multiplier * atr
        elif kind == "risk":
            tp = entry + direction * multiplier * abs(entry - sl)
        else:
            raise ValueError(f"target mode sconosciuto: {mode}")
        return sl, tp

    return sltp


def _run(candidate, profile, bar_range, costs=COSTS, entry_mode="next_open"):
    params = dict(profile)
    target_mode = params.pop("target_mode")
    return bt.run_backtest(
        symbol="XAUUSD", strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode=entry_mode,
        signal_overrides={STRATEGY: candidate.signal},
        sltp_overrides={STRATEGY: _targeted_sltp(candidate, target_mode)},
        entry_gate_overrides={STRATEGY: candidate.entry_gate},
        **params, **costs)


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


def _base_funnel(candles, ind):
    counts = Counter()
    for i in range(len(candles) - 1):
        zone = bt._fvg_mit_base_zone(candles, ind, i)
        if zone is None:
            continue
        counts["FIXED_AGE_ZONE"] += 1
        direction, lower, upper = zone
        if bt.sig_fvg_mit(candles, ind, i) != direction:
            counts["PRIOR_D1_REJECTION_BLOCK"] += 1
            continue
        counts["PRIOR_D1_REJECTION_PASS"] += 1
        next_bar = candles[i + 1]
        open_pass = lower <= next_bar["open"] <= upper
        range_pass = next_bar["high"] >= lower and next_bar["low"] <= upper
        counts["NEXT_OPEN_IN_ZONE" if open_pass else "NEXT_OPEN_OUTSIDE"] += 1
        counts["NEXT_D1_RANGE_TOUCH" if range_pass else "NEXT_D1_NO_TOUCH"] += 1
        if range_pass and not open_pass:
            counts["INTRADAY_ONLY_OPPORTUNITY_UNSIMULATED"] += 1
        ema = ind["ema200"][i]
        if open_pass and ema is not None and (
                (direction == 1 and next_bar["open"] < ema) or
                (direction == -1 and next_bar["open"] > ema)):
            counts["PROFILE_EMA200_BLOCK_AFTER_OPEN_GATE"] += 1
    counts["LEGACY_SAME_BAR_TOUCH_SIGNALS"] = sum(
        _legacy_same_bar_touch(candles, ind, i) != 0
        for i in range(len(candles)))
    return dict(counts)


def _windows(candles):
    result = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        result[name] = {
            "bars": i1 - i0, "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }
    return result


def run_audit():
    candles, source = bt._fetch_real("XAUUSD", TIMEFRAME, require_real=True)
    ind = bt._prep(candles)
    baseline = MANAGEMENT_PROFILES["canonical_static"]
    signal_rows = [{
        "name": name, "definition": candidate.definition,
        "metrics": common._metrics(_run(
            candidate, baseline, RANGES["train"])),
    } for name, candidate in SIGNAL_CANDIDATES.items()]
    selected_signal = _select(signal_rows)

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": "XAUUSD",
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "production_mode_audited": "BASE_PATH_INP_NXR_ENABLE_FALSE_OPEN_ONLY_SUBSET",
        "dataset": {
            "source": source, "bars": len(candles),
            "first_bar": candles[0]["time"], "last_bar": candles[-1]["time"],
            "windows": _windows(candles),
        },
        "contract_status": "BASE_TIMING_FIXED_NXR_ON_PATH_UNVALIDATED",
        "contract_corrections": [
            "closed D1 rejection no longer reuses its own high/low as the next live-BID touch",
            "entry-price gates run at the actual fill quote, so signal functions never read i+1",
            "base parity is explicitly limited to next-D1-open snapshots; later intraday touches need M15",
            "Pine verification must distinguish delayed bar-close approximation from live MQL timing",
            "NXR ON remains a separate persistent M15/H1 state machine and is not inferred from D1 results",
        ],
        "production_contract": {
            "base_zone": "fixed-age D1 gap from shifts 7/5",
            "base_confirmation": "shift1 directional body >0.35 D1 ATR",
            "base_entry": "live BID inside zone during current D1; audit reproduces open snapshot only",
            "base_management": "zone edge +/-0.4 D1 ATR, TP2.5 D1 ATR, EMA200 profile gate",
            "overlay": "trail2.5 D1 ATR after +1.0 D1 ATR",
        },
        "web_research_scope": (
            "public scripts define frozen challengers only; their descriptions "
            "do not transfer profitability evidence to XAUUSD"),
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "base_timing_funnel_full_dataset": _base_funnel(candles, ind),
        "stateful_census_full_dataset": {
            name: candidate.stateful.census(candles, ind)
            for name, candidate in SIGNAL_CANDIDATES.items()
            if candidate.stateful is not None
        },
        "nxr_on_path": {
            "status": "NOT_OPENED",
            "contract": (
                "persistent M15/H1 FVG zones, M15 closed-bar reaction quality, "
                "touch lifecycle and structural liquidity targets"),
            "blocker": (
                "no multi-year M15 series aligned with the H1 context and live state lifecycle"),
            "selection_use": "FORBIDDEN",
        },
        "limitations": [
            "D1 OHLC cannot determine the order of touch, stop and target inside a day",
            "the exact base live entry after the D1 open needs aligned M15 data",
            "bar_range windows rebuild indicators and active zones inside each split",
            "Yahoo spot OHLC omits broker ticks, dynamic spread, swap and volume quality",
            "router, portfolio correlation and account gates are outside naked-edge selection",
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
        "metrics": common._metrics(_run(
            candidate, profile, RANGES["train"])),
    } for name, profile in MANAGEMENT_PROFILES.items()]
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE"
        return artifact

    profile = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(_run(
        candidate, profile, RANGES["validation"]))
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
    artifact["test_failures"] = _test_failures(
        artifact["test"], artifact["stress"])
    if artifact["test_failures"] == ["insufficient_test_sample"]:
        artifact["verdict"] = "PAUSE_INSUFFICIENT_TEST_SAMPLE_RISK_GATE_NOT_OPENED"
    elif artifact["test_failures"]:
        artifact["verdict"] = "FAIL_TEST_EDGE"
    else:
        artifact["verdict"] = (
            "PROVISIONAL_D1_EDGE_PASS_EXACT_INTRADAY_NXR_AND_BROKER_REQUIRED")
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
