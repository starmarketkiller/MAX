#!/usr/bin/env python3
"""Audit source-driven di MALAYSIAN_SNR su XAUUSD.

This script deliberately separates the currently deployed/site proxies from
four mechanical interpretations frozen from the supplied Malaysian SNR PDFs.
It is a research audit, not a promotion test: the repository has no long M15
snapshot and its H4 snapshot covers only about 21 months.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import json
import os
import sys

sys.path.insert(0, "server")
import backtest as bt
from research_scripts import scalp_rsi_snap_potential_audit as common


OUT_PATH = "server/data_cache/malaysian_snr_potential_audit_v1.json"
STRATEGY = "MALAYSIAN_SNR"
SYMBOL = "XAUUSD"
TIMEFRAME = "4h"
START_EQUITY = 200.0
BASE_RISK_PCT = 1.0
RANGES = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "test": (0.8, 1.0)}
COSTS = bt.COST_PRESETS["retail_standard"]
STRESS = bt.COST_PRESETS["stress"]
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 15
MIN_TEST_TRADES = 15

SOURCES = {
    "alchemist_pdf": (
        "docs/sources/corpus/"
        "863955768-MSNR-x-SMC-x-ICT-the-Alchemist-Yanu-Emmanuel.pdf"),
    "malaysian_way_pdf": "docs/sources/corpus/SNR Malaysia.pdf",
    "rare_snr_pdf": "docs/sources/corpus/My Rare SNR Course.pdf",
    "rare_trendline_pdf": "docs/sources/corpus/My Rare SNR Course 2.pdf",
    "live_legacy": "MQL5/Include/NEXUS_v1/NXS_Strategies_SMC.mqh",
    "live_nxr": "MQL5/Include/NEXUS_v1/NXS_ReusePerformancePack.mqh",
    "site_proxy": "server/backtest.py",
}


def _bull(bar):
    return bar["close"] > bar["open"]


def _bear(bar):
    return bar["close"] < bar["open"]


def _engulfing(candles, i, direction):
    if i < 1:
        return False
    prev, cur = candles[i - 1], candles[i]
    if direction == 1:
        return (_bear(prev) and _bull(cur) and
                cur["open"] <= prev["close"] and
                cur["close"] >= prev["open"])
    return (_bull(prev) and _bear(cur) and
            cur["open"] >= prev["close"] and
            cur["close"] <= prev["open"])


class SourceZoneSignal:
    """Causal zone lifecycle for one frozen interpretation of the PDFs."""

    def __init__(self, *, mode, momentum_atr=1.0, first_touch_only=True,
                 only_flipped=False, require_engulfing=False,
                 require_storyline=False, max_touches=3,
                 max_age=250, min_wick_fraction=0.20):
        self.mode = mode
        self.momentum_atr = float(momentum_atr)
        self.first_touch_only = bool(first_touch_only)
        self.only_flipped = bool(only_flipped)
        self.require_engulfing = bool(require_engulfing)
        self.require_storyline = bool(require_storyline)
        self.max_touches = int(max_touches)
        self.max_age = int(max_age)
        self.min_wick_fraction = float(min_wick_fraction)
        self._candles = None
        self._signals = None
        self._setups = None
        self._stats = None

    @staticmethod
    def _breaks_body(bar, zone):
        body_lo = min(bar["open"], bar["close"])
        body_hi = max(bar["open"], bar["close"])
        if zone["direction"] == 1:
            return body_hi < zone["lower"]
        return body_lo > zone["upper"]

    def _candidate_zone(self, candles, ind, i):
        if i < 1 or not ind["atr"][i]:
            return None
        prev, cur = candles[i - 1], candles[i]
        atr = ind["atr"][i]
        direction = 0
        source = ""
        if self.mode == "classic_av":
            if _bear(prev) and _bull(cur):
                direction, source = 1, "CLASSIC_V_CLOSE_OPEN"
            elif _bull(prev) and _bear(cur):
                direction, source = -1, "CLASSIC_A_CLOSE_OPEN"
            else:
                return None
        elif self.mode == "gap_momentum":
            body = abs(cur["close"] - cur["open"])
            if body < self.momentum_atr * atr:
                return None
            direction = 1 if _bull(cur) else (-1 if _bear(cur) else 0)
            if not direction:
                return None
            source = "GAP_ORIGIN_BULL_IMPULSE" if direction == 1 else "GAP_ORIGIN_BEAR_IMPULSE"
        else:
            raise ValueError(f"unknown mode: {self.mode}")

        level_a, level_b = prev["close"], cur["open"]
        midpoint = (level_a + level_b) / 2.0
        half_width = max(0.035 * atr, abs(level_a - level_b) / 2.0)
        return {
            "direction": direction,
            "lower": midpoint - half_width,
            "upper": midpoint + half_width,
            "created_i": i,
            "touches": 0,
            "flipped": False,
            "active": True,
            "source": source,
        }

    def _dedupe_or_add(self, zones, zone, atr, stats):
        midpoint = (zone["lower"] + zone["upper"]) / 2.0
        tolerance = 0.10 * atr
        for existing in zones:
            if not existing["active"] or existing["direction"] != zone["direction"]:
                continue
            other = (existing["lower"] + existing["upper"]) / 2.0
            if abs(midpoint - other) <= tolerance:
                stats["DUPLICATE_ZONE_SKIPPED"] += 1
                return
        zones.append(zone)
        stats["ZONES_CREATED"] += 1
        stats[zone["source"]] += 1

    def _build(self, candles, ind):
        signals = [0] * len(candles)
        setups = [None] * len(candles)
        zones = []
        stats = Counter()
        for i, bar in enumerate(candles):
            eligible = []
            for zone in zones:
                if not zone["active"] or i <= zone["created_i"]:
                    continue
                if i - zone["created_i"] > self.max_age:
                    zone["active"] = False
                    stats["ZONE_EXPIRED"] += 1
                    continue
                if self._breaks_body(bar, zone):
                    zone["direction"] *= -1
                    zone["flipped"] = True
                    zone["created_i"] = i
                    zone["touches"] = 0
                    stats["FULL_BODY_FLIP"] += 1
                    continue
                if bar["high"] < zone["lower"] or bar["low"] > zone["upper"]:
                    continue

                stats["ZONE_INTERSECTION"] += 1
                prior_touches = zone["touches"]
                zone["touches"] += 1
                if prior_touches == 0:
                    stats["FIRST_TOUCH"] += 1
                body_lo = min(bar["open"], bar["close"])
                body_hi = max(bar["open"], bar["close"])
                body_touch = body_hi >= zone["lower"] and body_lo <= zone["upper"]
                stats["BODY_TOUCH" if body_touch else "WICK_ONLY_TOUCH"] += 1

                direction = zone["direction"]
                if direction == 1:
                    wick = min(bar["open"], bar["close"]) - bar["low"]
                    wick_only = body_lo > zone["upper"] and bar["low"] <= zone["upper"]
                    rejected = _bull(bar) and bar["close"] > zone["upper"]
                else:
                    wick = bar["high"] - max(bar["open"], bar["close"])
                    wick_only = body_hi < zone["lower"] and bar["high"] >= zone["lower"]
                    rejected = _bear(bar) and bar["close"] < zone["lower"]
                spread = bar["high"] - bar["low"]
                wick_quality = spread > 0 and wick / spread >= self.min_wick_fraction
                if wick_only:
                    stats["VALID_WICK_SIDE"] += 1
                if rejected:
                    stats["DIRECTIONAL_REJECTION"] += 1
                if wick_quality:
                    stats["WICK_QUALITY_PASS"] += 1

                touch_ok = (prior_touches == 0 if self.first_touch_only
                            else prior_touches < self.max_touches)
                flip_ok = zone["flipped"] if self.only_flipped else True
                engulf_ok = _engulfing(candles, i, direction) if self.require_engulfing else True
                if self.require_engulfing and engulf_ok:
                    stats["ENGULFING_PASS"] += 1
                storyline_ok = True
                if self.require_storyline:
                    storyline_ok = (i >= 4 and
                                    ((direction == 1 and bar["close"] > candles[i - 4]["close"]) or
                                     (direction == -1 and bar["close"] < candles[i - 4]["close"])))
                    stats["STORYLINE_PASS" if storyline_ok else "STORYLINE_BLOCK"] += 1

                if (touch_ok and flip_ok and wick_only and rejected and
                        wick_quality and engulf_ok and storyline_ok):
                    eligible.append(zone.copy())

                if zone["touches"] >= self.max_touches:
                    zone["active"] = False
                    stats["ZONE_TOUCH_LIMIT"] += 1

            if eligible:
                directions = {zone["direction"] for zone in eligible}
                if len(directions) > 1:
                    stats["AMBIGUOUS_OPPOSING_ZONES"] += 1
                else:
                    direction = directions.pop()
                    ranked = sorted(
                        eligible,
                        key=lambda z: (z["flipped"], -z["touches"], z["created_i"]),
                        reverse=True,
                    )
                    chosen = ranked[0]
                    signals[i] = direction
                    setups[i] = chosen
                    stats["SIGNAL"] += 1
                    stats["SIGNAL_BUY" if direction == 1 else "SIGNAL_SELL"] += 1

            zone = self._candidate_zone(candles, ind, i)
            if zone is not None:
                self._dedupe_or_add(zones, zone, ind["atr"][i], stats)
            if len(zones) > 256:
                zones = [zone for zone in zones if zone["active"]][-192:]

        return signals, setups, dict(stats)

    def _ensure(self, candles, ind):
        if self._candles is not candles:
            self._candles = candles
            self._signals, self._setups, self._stats = self._build(candles, ind)

    def signal(self, candles, ind, i):
        self._ensure(candles, ind)
        return self._signals[i]

    def sltp(self, rr):
        rr = float(rr)

        def calculate(candles, ind, i, direction, entry, atr):
            self._ensure(candles, ind)
            setup = self._setups[i]
            if not setup:
                return None
            if direction == 1:
                sl = min(setup["lower"], candles[i]["low"]) - 0.15 * atr
                risk = entry - sl
                return None if risk <= 0 else (sl, entry + rr * risk)
            sl = max(setup["upper"], candles[i]["high"]) + 0.15 * atr
            risk = sl - entry
            return None if risk <= 0 else (sl, entry - rr * risk)

        return calculate

    def census(self, candles, ind):
        self._ensure(candles, ind)
        return self._stats


@dataclass(frozen=True)
class Candidate:
    name: str
    definition: str
    signal: object
    stateful: SourceZoneSignal | None = None
    source_family: bool = False


CLASSIC_FIRST = SourceZoneSignal(mode="classic_av", first_touch_only=True)
CLASSIC_ANY3 = SourceZoneSignal(mode="classic_av", first_touch_only=False)
GAP_FIRST = SourceZoneSignal(mode="gap_momentum", momentum_atr=1.0,
                             first_touch_only=True)
GAP_STORY = SourceZoneSignal(mode="gap_momentum", momentum_atr=1.0,
                             first_touch_only=True, require_storyline=True)
GAP_ENGULF = SourceZoneSignal(mode="gap_momentum", momentum_atr=1.0,
                              first_touch_only=False, require_engulfing=True)
GAP_FLIP = SourceZoneSignal(mode="gap_momentum", momentum_atr=1.0,
                            first_touch_only=True, only_flipped=True)

SIGNAL_CANDIDATES = {
    "current_site_close_extreme": Candidate(
        "current_site_close_extreme",
        "site proxy: rejection near 20-bar highest/lowest close",
        bt.sig_malaysian_snr,
    ),
    "classic_av_first_wick": Candidate(
        "classic_av_first_wick",
        "adjacent bearish->bullish V / bullish->bearish A close-open level; first wick-only rejection",
        CLASSIC_FIRST.signal, CLASSIC_FIRST, True,
    ),
    "classic_av_wick_up_to_3": Candidate(
        "classic_av_wick_up_to_3",
        "same A/V primitive; source-conflict challenger allowing wick-only rejection on touches 1-3",
        CLASSIC_ANY3.signal, CLASSIC_ANY3, True,
    ),
    "gap_impulse_first_wick": Candidate(
        "gap_impulse_first_wick",
        "origin close-open of >=1ATR momentum candle; first wick-only directional rejection",
        GAP_FIRST.signal, GAP_FIRST, True,
    ),
    "gap_impulse_first_wick_storyline": Candidate(
        "gap_impulse_first_wick_storyline",
        "same gap origin plus four-bar directional storyline proxy",
        GAP_STORY.signal, GAP_STORY, True,
    ),
    "gap_impulse_engulf_retest": Candidate(
        "gap_impulse_engulf_retest",
        "gap-origin retest requires wick-only rejection and full-body engulfing confirmation",
        GAP_ENGULF.signal, GAP_ENGULF, True,
    ),
    "gap_impulse_flip_first_wick": Candidate(
        "gap_impulse_flip_first_wick",
        "momentum origin must first flip on a full body beyond the level, then first wick-only retest",
        GAP_FLIP.signal, GAP_FLIP, True,
    ),
}

REFERENCE_MANAGEMENT = {
    "rr": 2.0, "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
    "htf_filter": False, "breakeven_r": 0.0, "trailing_atr": 0.0,
}

MANAGEMENT_PROFILES = {
    "structural_2r": {
        "rr": 2.0, "atr_sl": 1.5, "atr_tp": 3.0, "max_hold": 40,
        "htf_filter": False, "breakeven_r": 0.0, "trailing_atr": 0.0,
    },
    "structural_3r": {
        "rr": 3.0, "atr_sl": 1.5, "atr_tp": 4.5, "max_hold": 50,
        "htf_filter": False, "breakeven_r": 0.0, "trailing_atr": 0.0,
    },
    "structural_5r": {
        "rr": 5.0, "atr_sl": 1.5, "atr_tp": 7.5, "max_hold": 70,
        "htf_filter": False, "breakeven_r": 0.0, "trailing_atr": 0.0,
    },
    "structural_3r_be1": {
        "rr": 3.0, "atr_sl": 1.5, "atr_tp": 4.5, "max_hold": 50,
        "htf_filter": False, "breakeven_r": 1.0, "trailing_atr": 0.0,
    },
    "legacy_ema200_structural_3r": {
        "rr": 3.0, "atr_sl": 1.5, "atr_tp": 4.5, "max_hold": 50,
        "htf_filter": True, "trend_period": 200, "trend_ma_type": "ema",
        "breakeven_r": 0.0, "trailing_atr": 0.0,
    },
}


def _run(candidate, management, bar_range, costs=COSTS):
    params = dict(management)
    rr = params.pop("rr")
    sltp = candidate.stateful.sltp(rr) if candidate.source_family else None
    return bt.run_backtest(
        symbol=SYMBOL, strategy=STRATEGY, timeframe=TIMEFRAME,
        start_equity=START_EQUITY, risk_pct=BASE_RISK_PCT,
        require_real_data=True, bar_range=bar_range, entry_mode="next_open",
        signal_overrides={STRATEGY: candidate.signal},
        sltp_overrides={STRATEGY: sltp} if sltp else None,
        **params, **costs,
    )


def _data_quality(candles):
    times = [datetime.fromisoformat(bar["time"]) for bar in candles]
    duplicates = len(times) - len(set(times))
    non_increasing = sum(1 for a, b in zip(times, times[1:]) if b <= a)
    invalid_ohlc = 0
    zero_range = 0
    for bar in candles:
        o, h, l, c = bar["open"], bar["high"], bar["low"], bar["close"]
        invalid_ohlc += int(h < max(o, c) or l > min(o, c) or h < l)
        zero_range += int(h == l)
    gaps = [(b - a).total_seconds() / 3600.0 for a, b in zip(times, times[1:])]
    return {
        "bars": len(candles), "first_bar": candles[0]["time"],
        "last_bar": candles[-1]["time"],
        "coverage_days": round((times[-1] - times[0]).total_seconds() / 86400.0, 1),
        "duplicate_timestamps": duplicates, "non_increasing_timestamps": non_increasing,
        "invalid_ohlc_rows": invalid_ohlc, "zero_range_rows": zero_range,
        "largest_calendar_gap_hours": round(max(gaps), 1) if gaps else None,
    }


def _windows(candles):
    result = {}
    for name, (start, end) in RANGES.items():
        i0, i1 = int(len(candles) * start), int(len(candles) * end)
        result[name] = {
            "bars": i1 - i0, "first_bar": candles[i0]["time"],
            "last_bar": candles[i1 - 1]["time"],
        }
    return result


def _site_funnel(candles, ind):
    counts = Counter()
    for i in range(22, len(candles) - 1):
        direction = bt.sig_malaysian_snr(candles, ind, i)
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
    candles, source = bt._fetch_real(SYMBOL, TIMEFRAME, require_real=True)
    ind = bt._prep(candles)
    signal_rows = []
    for name, candidate in SIGNAL_CANDIDATES.items():
        signal_rows.append({
            "name": name, "definition": candidate.definition,
            "metrics": common._metrics(_run(
                candidate, REFERENCE_MANAGEMENT, RANGES["train"])),
        })
    selected_signal = _select(signal_rows)

    artifact = {
        "schema_version": 1, "strategy": STRATEGY, "symbol": SYMBOL,
        "timeframe": TIMEFRAME, "start_equity_eur": START_EQUITY,
        "base_risk_pct": BASE_RISK_PCT,
        "dataset": {
            "source": source, "quality": _data_quality(candles),
            "windows": _windows(candles),
        },
        "diagnostic_answer": (
            "Low live frequency is primarily a contract/parity problem: the active "
            "D1 legacy path is not the close-open impulse/refinement method in the PDFs."),
        "verified_contract_gaps": [
            "legacy live path uses 12-H4-bar highest/lowest closes instead of adjacent close-open SNR",
            "legacy live path evaluates a D1 rejection instead of refining HTF setup to H1/M15",
            "legacy touch band rejects deep liquidity sweeps beyond 0.4 H4 ATR",
            "legacy profile adds a same-timeframe EMA200 gate absent from the source hierarchy",
            "legacy raw score is 68-77 while the Malaysian strategy floor is 80 before external bonuses",
            "NXR contains close-open zones and M15 reactions but is disabled by default",
            "site engine uses a third contract: 20-bar close extremes on the selected timeframe",
        ],
        "source_conflicts_kept_as_separate_variants": [
            "Alchemist treats untouched fresh levels as strongest; Rare SNR also documents valid wick touches 2-3 after an invalid body touch",
            "classic A/V close-open levels and momentum-candle GAP origins are related but not identical primitives",
            "direct wick rejection and breakout/pullback/engulfing confirmation are tested separately",
        ],
        "sources": SOURCES,
        "signal_train": signal_rows,
        "selected_signal_on_train_only": selected_signal,
        "site_proxy_funnel_full_h4_dataset": _site_funnel(candles, ind),
        "source_variant_funnels_full_h4_dataset": {
            name: candidate.stateful.census(candles, ind)
            for name, candidate in SIGNAL_CANDIDATES.items()
            if candidate.stateful is not None
        },
        "data_limitations": [
            "the frozen H4 snapshot covers only about 21 months and is regime-concentrated",
            "the frozen H1 snapshot contains only 2500 bars (about five months)",
            "no long frozen M15 snapshot exists, so the exact Daily/H4 -> H1/M15 refinement cannot be validated",
            "H4 OHLC cannot resolve intrabar stop/target ordering; the engine uses adverse-first",
            "Yahoo spot OHLC omits broker ticks, dynamic spread, swap, volume and executable slippage",
            "router score, portfolio competition, margin and account protections are outside this naked-edge proxy",
        ],
    }

    if selected_signal is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_SOURCE_VARIANT_EDGE_ON_H4_PROXY"
        return artifact

    candidate = SIGNAL_CANDIDATES[selected_signal]
    management_rows = []
    for name, management in MANAGEMENT_PROFILES.items():
        management_rows.append({
            "name": name, "params": management,
            "metrics": common._metrics(_run(
                candidate, management, RANGES["train"])),
        })
    selected_management = _select(management_rows)
    artifact["management_train"] = management_rows
    artifact["selected_management_on_train_only"] = selected_management
    if selected_management is None:
        artifact["verdict"] = "FAIL_TRAIN_NO_MANAGEMENT_EDGE_ON_H4_PROXY"
        return artifact

    management = MANAGEMENT_PROFILES[selected_management]
    validation = common._metrics(_run(
        candidate, management, RANGES["validation"]))
    failures = _validation_failures(validation)
    artifact["validation"] = validation
    artifact["validation_failures"] = failures
    if failures:
        artifact["verdict"] = (
            "PAUSE_INSUFFICIENT_VALIDATION_SAMPLE_M15_DATA_REQUIRED"
            if failures == ["insufficient_validation_sample"]
            else "FAIL_VALIDATION_EDGE_ON_H4_PROXY")
        return artifact

    artifact["test"] = common._metrics(_run(
        candidate, management, RANGES["test"]))
    artifact["stress"] = common._metrics(_run(
        candidate, management, RANGES["test"], costs=STRESS))
    artifact["test_failures"] = _test_failures(
        artifact["test"], artifact["stress"])
    artifact["verdict"] = (
        "FAIL_TEST_EDGE_ON_H4_PROXY" if artifact["test_failures"]
        else "PROXY_PASS_REQUIRES_LONG_M15_AND_MT5_PARITY")
    return artifact


def main():
    artifact = run_audit()
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    temp = OUT_PATH + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2, sort_keys=True)
    os.replace(temp, OUT_PATH)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
